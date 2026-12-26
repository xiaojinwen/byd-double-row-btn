# 比亚迪车控双排（9.19.0）

把比亚迪 App（`com.byd.aeri.caranywhere`）9.19.0 爱车页的车控按钮从**单排横向翻页**改为**多排直接显示**，并且每排的按钮数量可以在设置页里改成 **3 / 4 / 5 个**。

## 效果

- 双排显示，不再需要左右滑动车控行；
- 每排 3 / 4 / 5 个按钮，设置页随时切换，不用重刷模块；
- **占位布局**：每个按钮的槽位是固定的，关掉或移走其中一个，其余按钮不会顶上来、不会挤位；
- 5 个的时候按钮宽高自动缩到原厂的 80%（否则一行放不下），3 个和 4 个保持原厂宽高。
- **可选隐藏卡片**（v1.25）：爱车页的「智慧生态」「地图服务」两张卡片可以整块关掉——补丁打在 `WidgetRegistry` 上，卡片连 `State` 都不会被创建。

| 每排 | 按钮宽度 | 按钮高度 | 每页容量 |
| --- | --- | --- | --- |
| 3 个 | 原厂 | 原厂 74 | 6（双排） |
| 4 个 | 原厂 | 原厂 74 | 8（双排） |
| 5 个 | 原厂 × 0.8 | 74 × 0.8 = 59.2 | 10（双排） |

## 设置

装好模块后，在 KernelSU / APatch 的模块卡片里点「打开」进入设置页，选每排几个 + 排数 + 摆放方式，点「保存并生效」，然后重启 App（不用重启手机）。

没有 WebUI 的环境（Magisk）可以在终端里直接改：

```sh
# 看当前设置和补丁状态
sh /data/adb/modules/bydrow2_919/settings.sh status

# 改成每排 5 个
sh /data/adb/modules/bydrow2_919/settings.sh set per_row 5
sh /data/adb/modules/bydrow2_919/settings.sh apply
am force-stop com.byd.aeri.caranywhere

# 还原原版
sh /data/adb/modules/bydrow2_919/settings.sh reset
```

设置项：`per_row` = `3|4|5`，`rows` = `1|2|3`（默认 2 排），`layout` = `slot`（占位，默认）或 `flow`（顺排）。

隐藏爱车页那两张卡片（`1` = 隐藏，`0` = 显示，默认 `0`）：

```sh
sh /data/adb/modules/bydrow2_919/settings.sh set hide_ecology 1
sh /data/adb/modules/bydrow2_919/settings.sh set hide_map 1
sh /data/adb/modules/bydrow2_919/settings.sh apply
am force-stop com.byd.aeri.caranywhere
```

对应设置页里的「智慧生态」「地图服务」两个开关，各自可选「显示 / 隐藏」。

## 原理

爱车页由 Flutter 渲染，车控按钮逻辑在 `lib/arm64-v8a/libapp.so`（Dart AOT 机器码）中。补丁通过改写 ARM64 机器码实现。v1.3 把这些常量全部写死成 4，现在每个常量都由 `--per-row` 推导出来：

| 地址 | 函数 | 作用 | 表达式 |
| --- | --- | --- | --- |
| `0x1111164` | `_buildScreen` | 每排单元数 | `per_row` |
| `0x158652c` / `0x158654c` / `0x1586558` | `_calculateFirstScreenCount` | 每页容量（三个屏宽分支） | `per_row * rows` |
| `0x155b03c` | `_QuickControlCellState` 构造器 | `field_27` 每页容量初值 | `per_row * rows` |
| `0x1118888` | `_secondScreenHeight` | 第二屏行数除数 | `per_row` |
| `0x1118a08` | `_firstScreenHeight` | 首屏高度 | `rows*tile_h*scale + 16*scale + 13*scale + 8 + field_53*scale` |

- `tile_h` = 74（3/4 个）/ 59.2（5 个，即 74×4/5）；
- 首屏高度函数整函数重写，长度固定 0x4c 字节（19 条指令）。v1.3 从常量池取 74.0 再乘 2，5 个按钮要的是 118.4，常量池里没有，于是直接用 `MOVZ/MOVK` 把 double 位模式装进寄存器再 `FMOV`——所以 3/4/5 三档都只占 19 条指令，不需要挪函数。
- 「占位」的落点在列数：`slot` 模式下 3 个按钮仍然按原厂 4 列排，槽位宽度不变，少一个只留空不挤位；`flow` 模式按实际数量均分，按钮会被拉宽。列数常量在反编译里对应另一个点位，用 `--cross-axis-site` 绑定（见下）。

目标文件：BYD App 9.19.0 `libapp.so`，大小 25887664 字节，
SHA256 `71b1c11804c323a0977148946432c7467ceaa003b47083e3a805dce65d8c9129`。

### 隐藏两张卡片（v1.25）

「智慧生态」和「地图服务」这两张卡片不是硬编码的：`package:icar/core/widget_registry.dart` 里的
`WidgetRegistry` 维护 `Map<String, (...) => Widget>`，配置里出现哪个 `className`，`WidgetRegistry::create`
（`0xf19060`）就去表里取对应闭包调用。所以补的不是各自的 `build()`，而是表里那两个闭包：

| 地址 | className | 原厂长度 | 改后 |
| --- | --- | --- | --- |
| `0x10f82e4` | `IcardWidgeSmartEcologyCell` | 6 条 / 0x18 字节 | `ldr x0,[x27,#0x4ef0]` + `ret` + 4×NOP |
| `0x10f82b8` | `IcardWidgeMapServiceCell` | 8 条 / 0x20 字节 | `ldr x0,[x27,#0x4ef0]` + `ret` + 6×NOP |

也就是让「构造函数」直接返回对象池里的 `Obj!SizedBox` 单例（宽高都是 null，等于 `SizedBox.shrink()`）。
这不是新语义：原厂 `_SmartEcologyCellState::build` 在 `smartEcologyVisibleProvider` 为 `false` 时走的就是
`0x1142f90: ldr x0,[x27,#0x4ef0]` 之后 `ret`。从 registry 这一层切的好处是连 `State` 都不创建——
地图服务的 `PlatformView` 和智慧生态的接口请求一起省掉。

完整过程（定位、原厂指令字表、为什么不动 `build()`、布局影响、还原、验证到哪一步）见
[docs/RE-hide-cards.md](docs/RE-hide-cards.md)。

## 模块里为什么没有 libapp.so

一次布局补丁只改 25 条指令（100 字节），开了隐藏再另加 6 / 8 条。如果按档位各带一份 25MB 的 `libapp_patched.so`，3 档 × 2 种布局就是 150MB，模块包根本装不下。所以模块里放的是**逐字 profile**（每个不到 1KB 的 `地址:指令字` 文本），开机时用 `dd` 按字写回：

```
module/profiles/per-row5-slot-2r.txt     # 每排 5 个 + 占位 + 双排
module/profiles/per-row4-slot-2r.txt     # 每排 4 个 + 占位 + 双排（v1.3 行为）
...
```

`post-fs-data.sh` 的流程：找到 App 的 `libapp.so` → 校验原版 SHA256 → 备份原版 → 用选中的 profile 写出一份补丁版（缓存在 `module/cache/`）→ 覆盖回 App 目录。切档位只重建一次缓存，之后开机直接 cp。

如果打的是完整版（`--with-so`），模块里会多一个 `libapp_patched.so`，`config.conf` 里记着它的档位（`SO_PER_ROW/SO_LAYOUT/SO_ROWS`）：档位与当前设置一致就直接复制这份文件，反之回退到 profile 按字写盘。两条路径的产物经实测**逐字节相同**。

## 已经在真实文件上验证过

拿 BYD App 9.19.0 的官方 APK（370 MB，内含 `lib/arm64-v8a/libapp.so`）和 v1.3 的模块产物做了端到端比对：

| 检查项 | 结果 |
| --- | --- |
| APK 内 `libapp.so` 的 SHA256 | `71b1c118…d8c9129`，与脚本锁定的原版指纹一致 |
| v1.3 模块里的 `libapp_patched.so` | `41f8985c…d3a72`，与仓库记录的产物 SHA 一致 |
| 新脚本 `--per-row 4` 的产物 vs v1.3 产物 | 只有 23 字节不同，且**全部落在 `_firstScreenHeight` 内部**（同一算术的指令重排）；其余 6 个补丁点逐字节相同 |
| 完整版模块（内置 .so）复制替换 | 产物 `1b1ee09c…`，符合预期 |
| 轻量版模块 profile 写盘 | 产物 `1b1ee09c…`，与完整版**完全一致** |
| 轻量版切到每排 5 个 | 产物 `433e7a76…`，与 `build_patch.py` 独立生成的一致 |

复现：`bash scripts/verify_real.sh <原版 libapp.so>`（需要官方 APK 里的那份 `.so`，仓库不附带）。

## 下载

- 夸克网盘：<https://pan.quark.cn/s/b0e3cb567e5e>
- 也可以自己打包：`python3 scripts/package_module.py`（默认输出 `dist/比亚迪车控双排-v1.5-919.zip`）

模块有两种打包形态，功能完全一样，只是体积和生效方式不同：

| 形态 | 体积 | 做法 | 适合 |
| --- | --- | --- | --- |
| 轻量版（默认） | ~15 KB | 包里只有逐字 profile，开机读 App 自己的 `libapp.so` 写 25 条指令 | 想切成 3/4/5 随便换、不想每次都重下 10MB |
| 完整版 | ~10 MB | 包里直接带打过补丁的 `libapp_patched.so`，开机直接复制替换（v1.3 的做法） | 不想要开机写盘、网络流量无所谓 |

```bash
# 轻量版
python3 scripts/package_module.py

# 完整版（内置指定档位的 .so）
python3 scripts/package_module.py --with-so libapp_row4.so --so-per-row 4
```

完整版里也带着全部 6 个 profile，所以设置页改档位照样能用；档位和内置 `.so` 一致时走复制，不一致时自动回退成按字写盘。

## 两条路线：模块 / 改版 APK

同样一套补丁，落地方式有两种，代价完全不同：

| | 模块原地替换（默认） | 改版 APK（重打包） |
| --- | --- | --- |
| 要不要 root | 要（Magisk / KernelSU / APatch） | 不要 |
| APK 签名 | **保持官方签名不变** | 必须换成你的签名 |
| 系统检测 | 不触发任何签名比对 | 包管理器/应用市场显示“签名不一致/二次打包” |
| 安装 | 刷模块，重启 | 必须先卸载原 App → **本地数据、登录态丢失** |
| App 自动更新 | 更新后模块开机自动重打 | 应用内升级会失败（签名不符），得手动更新 |
| 卸载恢复 | 删模块重启即可 | 重装官方 APK |

**只要改了 APK 的任何一个字节，签名就必须重做**——这是密码学校验，不是启发式查杀，绕不过去。
所以「改版 APK 之后还能像原版一样不被系统标记」这条路在技术上不存在；能做的只是把**启发式**那部分（被当成病毒/木马）压下去。

### 改版 APK：怎么打包

```bash
# 直接从原版 APK 抽 libapp.so、打补丁、塞回去（自动处理 .so 页对齐）
python3 scripts/repack_apk.py BYD-9.19.0.apk --per-row 5 -o BYD-row5.apk

# 已经有一份补丁好的 libapp.so
python3 scripts/repack_apk.py BYD-9.19.0.apk --patched-so libapp_patched.so -o BYD-row5.apk

# 有 build-tools 的话可以顺带签名
python3 scripts/repack_apk.py BYD.apk --per-row 4 -o out.apk \
    --apksigner "$ANDROID_HOME/build-tools/35.0.0/apksigner" \
    --ks my.jks --ks-pass pass:123456 --ks-key-alias byd
```

取原包：

```bash
adb shell pm path com.byd.aeri.caranywhere     # 看是 base.apk 还是有 split
adb pull /data/app/.../base.apk BYD-9.19.0.apk
```

几个必须知道的点：

- **不能 `zip -u` 直接替换**。Android 6+ 的 App 普遍把 `.so` 以未压缩方式（STORED）放进 APK，要求数据按页对齐（Android 15 起 16KB 页）。用普通 zip 工具替换会破坏对齐，装上去一开就崩。`repack_apk.py` 自己写 zip 帧，逐条按原压缩方式重写并把 `.so` 对齐到 16384 字节。
- **split APK**：如果 `libapp.so` 在 `split_config.arm64_v8a.apk` 里（脚本会列出实际含 `libapp.so` 的条目），要把 base 和所有 split 用**同一个 keystore** 重签，再用 `adb install-multi-package base.apk split_*.apk` 安装。
- **先卸载再装**：签名变了，`adb install -r` 会报 `INSTALL_FAILED_UPDATE_INCOMPATIBLE`。
- 部分车控类 App 会自己校验 `PackageInfo.signatures`，重打包后可能能启动但车控功能报错。用 `adb logcat | grep -iE "sign|tamper|integrity"` 确认；真遇到就得再补一处签名校验的逆向工作。

### 关于「不报毒」

分两类，得分开说：

**一、签名/完整性比对类（改 APK 必然命中，无法规避）**

- 包管理器对已安装应用做签名比对 → “签名不一致”；
- 应用市场 / 手机管家云端比对官方签名 → “二次打包/风险应用”；
- Play 保护机制 → “未通过认证的应用”。

这三类都是拿你的签名和官方签名做密码学比对，**只有官方私钥能通过**。任何“重打包后不报警”的说法都不成立。

**二、启发式/特征查杀类（可以压低）**

这类才是“报毒”。本项目为什么本来就很难被当成病毒：

- 模块包里**没有任何 ELF / .so / dex**，只有文本 profile（每个不到 1KB）和 shell 脚本；
- 没有下载器（`curl`/`wget` 拉远端载荷）、没有 base64 解码后执行、没有 `su -c` 反弹连接、没有自启动持久化到 `/data/local/tmp`；
- 补丁是在开机时对**用户自己选定的一个目标文件**写 25 条指令，目标是固定路径、固定 SHA256，对不上就跳过——这是“工具”的行为特征，不是“感染”的行为特征。

如果分享/网盘仍被拦，可以再压：

- 打包时用 `--name` 起个中性文件名，别带“破解/外挂/修改/免激活”这类词（网盘和部分杀软是按文件名+扩展名做启发式的）；
- 模块包里不要混进截图、教程 PDF、`libapp_patched.so` 这类大二进制——体积和“携带可执行载荷”都是加分项；
- 不要改 `module.prop` 的 `id` 与目录名不一致（有些管理器会把它当异常模块）。

**结论**：要“不报毒”，就别改 APK，用模块（本仓库默认路线，签名完全不动）；要“不带 root 直接装”，就接受签名告警，并把启发式那部分压干净。

## 安装（KernelSU / Magisk / APatch）

1. 在模块管理里选择「从本地安装」，选打包出来的 zip；
2. 重启手机；
3. 打开比亚迪 App 9.19.0，进入爱车页。

模块 `post-fs-data.sh` 会找到 `/data/app/*/com.byd.aeri.caranywhere*/lib/arm64/libapp.so`，
先校验原版 SHA256，再备份为 `orig_libapp_919.so` 并写入选中的 profile（`service.sh` 开机后再确认一次）。

> KernelSU 下 `mount --bind` 对 App 的独立 mount namespace 不生效，所以本模块采用直接复制替换。

## 卸载 / 恢复

- **卸载模块**（在管理器里删除）：`uninstall.sh` 会把原版 `libapp.so` 写回 App 目录，重启后就是原版。轻量版和完整版走的是同一条还原逻辑。
- **停用模块 ≠ 卸载**：停用只是不再执行开机脚本，App 目录里那份补丁版 `libapp.so` 还在。要恢复就手动跑
  `sh /data/adb/modules/bydrow2_919/settings.sh reset`，或者直接卸载模块后重启。
- 还原首选**就地写回 25 个原厂指令字**（`profiles/revert-919.txt`），写完用 SHA256 校验，等于原版才算成功 —— 所以**不依赖任何备份文件**。实测把每排 3/4/5 三个真实产物还原，sha256 都精确回到 `71b1c118…`。`orig_libapp_919.so` 只作为兜底。
- **卸载不会误伤新版本**：还原前会核对 App 里那份 `.so` 的 SHA256 是不是本模块写进去的（`applied.sha` 记录 + 已知补丁版白名单）。App 已经升级成别的版本时直接跳过、不动手 —— 拿旧备份覆盖新版本会当场崩溃。
- 更新比亚迪 App 到其他版本后模块会自动检测 SHA 不匹配并跳过，不会损坏新版本。

> 从 v1.3 升级：模块会用 `revert-919.txt` 把 v1.3 打过的补丁就地还原成原版，再按当前档位重打 —— 原函数体的原始字节是内置的，所以即使 v1.3 没留下备份也能迁过来。

## 每次开机都会做什么

不是每次开机都重新打补丁。稳态下只有两次 `stat`：

| 时机 | 动作 |
| --- | --- |
| 第一次装 / 换档位 | 真正写文件：构建 25MB 缓存 + 写 25 条指令 + 复制到 App 目录 |
| 之后每次开机 | 比对 `档位 + 大小 + mtime`（`applied.state`），一致就跳过，**不读文件、不算哈希、不复制** |
| 档位变了 | 大小/mtime 可能没变，但档位对不上 → 掉回 SHA256 校验 → 重新打补丁 |
| 只切了隐藏开关 | 布局逐字没变，但缓存文件名与 `applied.state` 里记着 hide 开关 + profile 指纹 → 快路径失效，重打一遍 |

日志里看到 `fast skip: unchanged since last apply` 就是走了快路径。

## 诊断日志

- 开机日志：`/data/adb/modules/bydrow2_919/bydrow2_magisk.log`
- 副本：`/sdcard/Download/DSH-Go/bydrow2_magisk.log`
- 在模块卡片点 ▶（action 按钮）会重新打印设置、补丁状态和日志。

## 从源码重新生成补丁

```bash
# 打出一份完整的补丁版 libapp.so（默认每排 4 个，等价 v1.3）
python3 scripts/build_patch.py <原版 libapp.so> <输出 libapp.so>

# 每排 5 个，占位布局
python3 scripts/build_patch.py in.so out.so --per-row 5

# 只看计划不写文件
python3 scripts/build_patch.py in.so out.so --per-row 3 --dry-run

# 重新生成模块用的 profile（不需要原版 .so）
python3 scripts/gen_profiles.py
```

`build_patch.py` 的其它开关：

| 开关 | 说明 |
| --- | --- |
| `--per-row 3\|4\|5` | 每排按钮数（默认 4） |
| `--rows 1\|2\|3` | 排数（默认 2） |
| `--layout slot\|flow` | 占位 / 顺排（默认 slot） |
| `--row-length` `--page-count` `--second-divisor` `--tile-height` `--cross-axis` | 逐项覆盖自动推导值 |
| `--cross-axis-site 0x地址` | 绑定「列数」补丁点，让 3 个按钮也保持原厂槽位宽度（需自行逆向确认地址） |
| `--extra-site 0x地址=0x指令字` | 追加任意补丁点，可重复 |
| `--profile-out 路径` | 顺便导出 profile |
| `--relaxed` | 跳过整文件 SHA256 校验（仍逐点校验原厂指令字） |

需要原版 9.19.0 的 `lib/arm64-v8a/libapp.so`（未随仓库分发）。

## 自检

两边都可以离线跑，不需要真机和原版 .so：

```bash
python3 scripts/selftest.py      # 编码器回归 + 3/4/5 × slot/flow 全组合 + v1.3 回归
bash    scripts/test_shell.sh    # 模块 shell 脚本：语法 + 打补丁 + 还原 + 与 Python 逐字节比对
python3 scripts/test_repack.py   # APK 重打包：页对齐、压缩方式保持、其它条目不变
bash    scripts/verify_real.sh <原版 libapp.so>   # 拿真实 .so 验证模块产物（需自备文件）
node    scripts/test_webui.js    # 设置页：三种 ksu.exec 形状 + 无接口 + 点击链路
python3 scripts/emu_verify.py    # 用 Unicorn 真实执行补丁后的机器码，验证尺寸算术
```

`emu_verify.py` 需要 `pip install unicorn`。它把 `.so` 按原地址映射进 ARM64 CPU 模拟器，
喂一个假的 state 对象，从 `_buildScreen` 入口执行到算完 cell 主尺寸，再把栈上那个 double 读出来：

```
产物                         field_27  算出 cell 主尺寸
原厂（未打补丁）                4        77.3170
每排 4 个                     4        77.3170
每排 5 个（未开 dense）         5        77.3170   ← 和每排 4 完全一样
每排 5 个 + dense              5        57.9877   ← = 77.317 × 0.75
```

这是「真实执行」级的证据：`per_row` 对 cell 尺寸没有影响，`dense` 才是乘 0.75 的那个。

`selftest.py` 会用合成镜像（大小、锚点指令字与原版一致）验证每个档位落地的指令字，并断言 `per_row=4 + slot` 完全复现 v1.3 的 5 处锚点；`test_shell.sh` 断言 shell 的 `dd` 写盘结果与 Python 版 sha256 一致。

## 模块文件

- `module/module.prop`：模块信息（v1.25，作者 xiaojw）
- `module/config.conf`：当前设置（`PER_ROW` / `ROWS` / `LAYOUT` / `HIDE_ECO` / `HIDE_MAP`）
- `module/settings.sh`：设置读写 + 打补丁 + 还原的唯一入口（设置页和终端共用）
- `module/profiles/`：逐字补丁 profile（3/4/5 × 占位/顺排）
- `module/profiles/hide-ecology.txt`：隐藏「智慧生态」卡片（6 条字，`0x10f82e4` 起）
- `module/profiles/hide-map.txt`：隐藏「地图服务」卡片（8 条字，`0x10f82b8` 起）
- `module/post-fs-data.sh`：开机最早阶段按设置打补丁
- `module/service.sh`：开机后二次确认并导出日志
- `module/action.sh`：KernelSU 手动执行脚本
- `module/uninstall.sh`：卸载时恢复原版
- `module/webroot/index.html`：设置页（KernelSU / APatch WebUI）
- `scripts/bydpatch/`：ARM64 编码器、补丁点表、profile 读写
- `scripts/build_patch.py`：补丁生成
- `scripts/disasm.py`：libapp.so 反汇编/常量检索（需要 `pip install capstone`）
- `docs/RE-quickcontrol.md`：逆向笔记（已解出的布局语义 + 未解决项）
- `docs/RE-hide-cards.md`：隐藏「智慧生态 / 地图服务」两卡片的逆向笔记
- `scripts/gen_profiles.py`：生成模块 profile
- `scripts/apply_profile.py`：profile 应用的参考实现
- `scripts/repack_apk.py`：把补丁塞回原版 APK（改版 APK 路线，含页对齐）
- `scripts/package_module.py`：打包模块 zip

## 开源协议

本项目采用 **MIT + NO CLAUDE License（MITNC-1.0）**，SPDX 标识 `LicenseRef-MITNC-1.0`：在 MIT 授权基础上排除 Anthropic 及其关联方（Excluded Party，含 Claude、Claude Code、ClaudeBot 等爬虫/训练/评测系统），对其不授予任何权利，并保留文本与数据挖掘的明示退出（opt-out）。下游再分发与衍生作品须继续受该排除条款约束。完整条款见 [LICENSE](LICENSE)。
