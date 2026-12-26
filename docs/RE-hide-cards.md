# 隐藏爱车页「智慧生态」「地图服务」卡片

目标文件同其它补丁：BYD App 9.19.0 的 `lib/arm64-v8a/libapp.so`，大小 25887664 字节，
SHA256 `71b1c11804c323a0977148946432c7467ceaa003b47083e3a805dce65d8c9129`。
这份 `.so` 的文件偏移 == 虚拟地址（blutter 与本仓库 `scripts/disasm.py` 都按这个前提读），下面所有地址都是同一个数字。

需求：爱车页上那两张「智慧生态」和「地图服务」卡片不想看到。

结论先行：**不动它们的 `build()`，改 `WidgetRegistry` 里注册的那两个闭包**，让「构造函数」直接返回
对象池里现成的 `SizedBox` 单例（`Obj!SizedBox`，width/height 都是 null，即 `SizedBox.shrink()`）。
两个闭包一共 14 条指令，写成 2 条 + NOP 填充。

| 卡片 | className | 注册闭包地址 | 原厂长度 | 改后 |
| --- | --- | --- | --- | --- |
| 智慧生态 | `IcardWidgeSmartEcologyCell` | `0x10f82e4` | 6 条 / 0x18 字节 | `ldr` + `ret` + 4 × NOP |
| 地图服务 | `IcardWidgeMapServiceCell` | `0x10f82b8` | 8 条 / 0x20 字节 | `ldr` + `ret` + 6 × NOP |

## 定位过程

爱车页的卡片**不是硬编码的**。`package:icar/core/widget_registry.dart` 里的 `WidgetRegistry` 维护一张

```dart
Map<String, (this, Map<String, dynamic>) => Widget>   // 键 = className
```

服务端下发的容器配置（或本地兜底配置）里出现哪个 `className`，`WidgetRegistry::create`（`0xf19060`）
就去这张表里取对应的匿名闭包并调用它。所以「哪张卡出现」这件事的开关点只有一个：**表里那个闭包被调用了**。

blutter 把闭包表还原出来之后，两个键都在：

- `IcardWidgeSmartEcologyCell` → 闭包 `0x10f82e4`，6 条指令，做的就是 `SmartEcologyCell()`：allocate + 返回；
- `IcardWidgeMapServiceCell` → 闭包 `0x10f82b8`，8 条指令，做的就是 `MapServiceIcarWidget(config)`：
  allocate + 把 `config` 存进 `field_b` + 返回。

两张卡片的闭包挨在一起：地图服务占 `0x10f82b8`~`0x10f82d7`，智慧生态从 `0x10f82e4` 起，中间只隔 0xc 字节
对齐填充。这正是 Dart AOT 把同一张表里的闭包顺序铺开的典型形态 —— 也是「这两个地址认对了」的一个旁证。

### 原厂指令字（智慧生态，`0x10f82e4`，6 条）

| 地址 | 指令字 | 反汇编 | 作用 |
| --- | --- | --- | --- |
| `0x10f82e4` | `A9BF79FD` | `stp x29, x30, [sp, #-0x10]!` | 建栈帧 |
| `0x10f82e8` | `AA0F03FD` | `mov x29, sp` | — |
| `0x10f82ec` | `94000004` | `bl` → `SmartEcologyCell()` | allocate + 构造 |
| `0x10f82f0` | `AA1D03EF` | `mov sp, x29` | 收栈帧 |
| `0x10f82f4` | `A8C179FD` | `ldp x29, x30, [sp], #0x10` | — |
| `0x10f82f8` | `D65F03C0` | `ret` | 返回新对象 |

### 原厂指令字（地图服务，`0x10f82b8`，8 条）

| 地址 | 指令字 | 反汇编 | 作用 |
| --- | --- | --- | --- |
| `0x10f82b8` | `A9BF79FD` | `stp x29, x30, [sp, #-0x10]!` | 建栈帧 |
| `0x10f82bc` | `AA0F03FD` | `mov x29, sp` | — |
| `0x10f82c0` | `94000006` | `bl` → `MapServiceIcarWidget(config)` | allocate + 构造 |
| `0x10f82c4` | `F9400BA1` | `ldr x1, [sp, #0x10]` | 取调用方传进来的 config |
| `0x10f82c8` | `B800B001` | `str w1, [x0], #0xb` | 把 config 写进 `field_b` |
| `0x10f82cc` | `AA1D03EF` | `mov sp, x29` | 收栈帧 |
| `0x10f82d0` | `A8C179FD` | `ldp x29, x30, [sp], #0x10` | — |
| `0x10f82d4` | `D65F03C0` | `ret` | 返回新对象 |

注意第二个闭包多出来的两条（`F9400BA1` / `B800B001`）就是它比第一个长 0x8 字节的全部原因：
它要接一个 `config` 参数并落进字段，而智慧生态那个闭包没有参数。

## 补法

```
0x10f82e4:  F9677B60    ; ldr x0, [x27, #0x4ef0]   ← [pp+0x4ef0] = Obj!SizedBox（width/height 均 null）
0x10f82e8:  D65F03C0    ; ret
0x10f82ec.. ; D503201F × 剩余字数（NOP）
```

`ldr` 的编码对得上：`imm12 = 0x4ef0 >> 3 = 0x9DE`，拼进 `size=11 / 111001 / opc=01 / Rn=11011(x27) / Rt=00000`
正好是 `F9677B60`。`0x4ef0` 是 8 的整数倍，符合「无偏移 LDR 的立即数按访问宽度缩放」这条规则。

两条 profile 的完整字表：

| 地址 | `hide-ecology.txt`（6 字） | 地址 | `hide-map.txt`（8 字） |
| --- | --- | --- | --- |
| `0x10f82e4` | `f9677b60` | `0x10f82b8` | `f9677b60` |
| `0x10f82e8` | `d65f03c0` | `0x10f82bc` | `d65f03c0` |
| `0x10f82ec` | `d503201f` | `0x10f82c0` | `d503201f` |
| `0x10f82f0` | `d503201f` | `0x10f82c4` | `d503201f` |
| `0x10f82f4` | `d503201f` | `0x10f82c8` | `d503201f` |
| `0x10f82f8` | `d503201f` | `0x10f82cc` | `d503201f` |
| | | `0x10f82d0` | `d503201f` |
| | | `0x10f82d4` | `d503201f` |

两个闭包各写一次「`ldr x0,[x27,#0x4ef0]` + `ret`」，后面全部填 NOP —— 不是先 `ret` 再留垃圾指令，
而是**整个函数体只留两条有效指令**，避免任何执行流（比如 Dart 的 stack-walker、profile 采样）读到半截原厂代码。

## 为什么这么补

### 返回池里那个 `SizedBox` 不是新语义，是官方本来就有的「不可见」状态

`_SmartEcologyCellState::build`（`0x1142d1c`）在 `smartEcologyVisibleProvider` 为 `false` 时走的就是：

```
0x1142f90:  ldr x0, [x27, #0x4ef0]   ; 取 Obj!SizedBox 单例
0x1142f94:  ret                       ; 直接把它当 build 结果返回
```

也就是说「这一格渲染成 `SizedBox.shrink()`」是原厂自己就支持的分支。我们做的事只是让这条分支
**在外层就生效**——连 `State` 都不创建，而不是跑到 `build` 里再发现不可见。语义上和官方的隐藏态完全一致，
不存在「我们造了一种 App 没见过的 widget 返回值」这种风险。

### 为什么不改各自的 `build()`

- **地图服务根本没有可见性开关**。`_MapServiceCellState::build`（`0x110d540`）里翻不到任何
  `xxxVisibleProvider` 之类的判断，没有现成的「不可见」分支可以借。
- **中途 return 会留下半初始化的 State**。这个 `build` 开头就在写 state 字段（`field_1f` / `field_1b` …），
  如果在写字段之前 `ret`，`didUpdateWidget` 之后读到的是未初始化字段，属于 UB 级别的隐患——
  最坏情况不是「卡片没隐藏」，而是整页 build 抛异常。
- **从 registry 闭包入手连 `State` 都不会创建**：`SmartEcologyCell` / `MapServiceIcarWidget` 这两个
  `StatefulWidget` 连构造都没发生，`createState` / `initState` / `build` 一概不执行。顺带的好处是
  地图服务的 `PlatformView`（原生地图视图，最贵的那块）不会挂载，智慧生态那些接口请求也不会发出去 ——
  等于在「隐藏」之外还白拿了一份启动/页面的开销削减。
- 闭包只有 6/8 条指令、长度固定，改完不需要挪函数、不需要找代码洞（cave），比动 `build` 那种大函数安全得多。

> 顺带记一笔：`0x1142f8c` 那个位置（`build` 里判断可见性的入口）也可以单独打，但那是**只对智慧生态有效**的局部做法：
> 地图服务没有对应分支，硬改它就等于给地图服务新写一段可见性逻辑。所以最终选了 registry 闭包这个「两张卡片共用一个套路」的做法。

## 布局影响

- 爱车页的卡片列表是 SliverList（`IcarContentView`），每张卡片是列表项；列表项高度为 0 就自然不占位，
  后面的卡片会正常上移，不会留空行、不会留占位缝。
- 地图服务是 L009 区域在 `Column` 里的一个子节点。`Column` 的子节点高度 0 同样不占垂直空间，
  不会出现「卡片没了但空了一块」。
- 也就是说这两处都不需要额外改布局常量（不像车控按钮那条需求要动 `field_27` 和高度算式）。

## 还原

`revert-919.txt` 里补上这 14 条原厂指令字（两个闭包各 6 / 8 条，见上面的原厂字表），
卸载模块、切开关、或从别的版本迁回来时按字写回即可。还原后产物 SHA256 应当精确回到
`71b1c118…d8c9129` —— 和布局补丁一样，**还原不依赖任何备份文件**。

- 还原是逐字的：`revert-919.txt` 是「原厂字节的唯一真相」，布局 profile 与 hide profile 写的每一个地址
  都必须在 revert 表里有一条对应原厂字，否则就是漏还原（离线自检按这条规则交叉比对）。
- hide 两个 profile 与 18 个布局 profile 的地址**完全不重叠**（布局改的是 `0x111xxxx` / `0x1586xxx` /
  `0x155b03c` / `0x1141xxx` 一带，hide 改的是 `0x10f82b8`~`0x10f82f8`），所以「先写布局、再追加 hide」
  这种两段写盘不会互相覆盖。

## 模块落地

- 两个独立 profile，只含本功能的字，便于单独开/关：
  ```
  module/profiles/hide-ecology.txt   # 6 条，0x10f82e4 起
  module/profiles/hide-map.txt       # 8 条，0x10f82b8 起
  ```
  开机时 `post-fs-data.sh` → `settings.sh apply`：先按当前布局 profile 写盘，再按 `HIDE_ECO` / `HIDE_MAP`
  追加对应的 hide profile（两段写的是不相交的地址，顺序无关，但固定成这个顺序便于日志阅读）。
- 设置项：`HIDE_ECO` / `HIDE_MAP`，取值 `0|1`，默认 `0`，落在 `module/config.conf`。
- 终端：
  ```sh
  sh /data/adb/modules/bydrow2_919/settings.sh set hide_ecology 1
  sh /data/adb/modules/bydrow2_919/settings.sh set hide_map 1
  sh /data/adb/modules/bydrow2_919/settings.sh apply
  am force-stop com.byd.aeri.caranywhere
  ```
- 设置页（WebUI）多两个开关：「智慧生态」「地图服务」各「显示 / 隐藏」。
- 缓存/快路径：`module/cache/` 里的缓存文件名与 `applied.state` 都带上 hide 开关状态和 profile 指纹，
  所以**只切 hide 开关**（布局一个字没变）也会让快路径失效、真的重打一遍。这条是必须的：
  否则「档位没变 → `fast skip`」会把新增的 hide 字直接跳过，表现为「点了开关没反应」。

## 验证到哪一步

| 检查 | 状态 |
| --- | --- |
| 静态反汇编（blutter 出 `widget_registry.dart` 闭包表 + `disasm.py` 逐条读原厂 14 条指令） | ✅ 完成 |
| 指令编码校验（`F9677B60` 手动回算 = `ldr x0,[x27,#0x4ef0]`；`D65F03C0` = `ret`；`D503201F` = `nop`） | ✅ 完成 |
| 与 `0x1142f90` 官方「不可见」分支比对（同一个池偏移 `0x4ef0`） | ✅ 完成 |
| 离线自检（profile 写入 / 还原 / 与 Python 生成结果逐字节比对） | ✅ 完成 |
| **真机界面验证（卡片是否真的消失、页面是否有空行、有无异常日志）** | ❌ **未做** —— 本次没连上设备，没有界面截图 |

所以严格说：机器码这一层是「读懂了 + 编码对得上 + 离线自检通过」，
产品效果那一步（卡片确实不见了）**还没在设备上肉眼确认过**。真机验证时按这个顺序看：

1. `settings.sh status` 里 `HIDE_ECO/HIDE_MAP` 与「已写好」标记是否一致；
2. 重启 App 后爱车页那两张卡是否消失、下方卡片是否正常上移；
3. `adb logcat | grep -iE "flutter|Exception|assert"` 有没有 build 期异常（若出现，优先怀疑闭包返回值被
   上层当作 `IcardWidgeXxxCell` 具体类型使用——静态读数里没有这种用法，但只有真机能证伪）；
4. 关掉开关再 apply，确认两张卡片回来、sha256 回到原版。

## 已知边界

- 这次只处理**爱车页的这两张卡片**。按钮「编辑」弹窗（`qc_edit_sheet.dart`）里的条目来自另一条数据流，
  没跟着改；如果编辑态下还能看到这两个类名，要另做定位（那是「移除」而不是「隐藏」，语义也不同）。
- 卡片对应的服务端配置没有被改写：配置里仍然会有这两个 `className`，只是本地 registry 返回空 widget。
  好处是纯客户端、不动接口；代价是 **App 升级到别的 `libapp.so` 版本后补丁自动跳过**（SHA256 / 逐点指令字都对不上），
  要按新版本重新定位这两个闭包。
- 万一真机上发现「地图服务」那块仍然留了一条空白（说明 L009 区域本身有固定高度，不是只在
  `Column` 里跟着子节点走），下一步不用动这里：`_convertToNestedStructure` 里 L009 节点的创建
  在 `0x10ecee0`（`cmp w0, NULL` + `b.eq 0x10ecf74` 跳过），把那条 `b.eq` 改成无条件分支
  （`0x14000000 | ((0x10ecf74-0x10ecee4)>>2)`）就等于「服务端没下发这个区域」，节点根本进不了树。
  本次没打这一手：它是多余改动，等真机结果再决定。
