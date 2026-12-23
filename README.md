# 比亚迪车控双排（9.19.0）

把比亚迪 App（`com.byd.aeri.caranywhere`）9.19.0 爱车页的车控按钮从**单排横向翻页**改为**双排直接显示**（每行 4 个、每页 8 个）。

## 效果

- 第一排：车门解锁 / 车门上锁 / 一键熄火 / 关闭车窗
- 第二排：开后备箱 / 关后备箱 / 闪灯鸣笛 / 闪灯
- 其他控件布局不变，不再需要左右滑动车控行。

## 原理

爱车页由 Flutter 渲染，车控按钮逻辑在 `lib/arm64-v8a/libapp.so`（Dart AOT 机器码）中。补丁通过修改 ARM64 机器码实现：

| 地址 | 函数 | 修改 |
| --- | --- | --- |
| `0x1118a08` | `_QuickControlCellState._firstScreenHeight` | 高度改为两排：`2*74*scale + 16*scale + 13*scale + 8 + field_53*scale` |
| `0x158652c/0x158654c/0x1586558` | `_calculateFirstScreenCount` | 所有屏幕宽度分支的每页项数都设为 8 |
| `0x155b03c` | `_QuickControlCellState` 构造器 | `field_27` 初始值 4 → 8 |
| `0x1111164` | `_buildScreen` | 每行按钮数固定为 4 |
| `0x1118888` | `_secondScreenHeight` | 第二屏行数除数固定为 4 |

目标文件：BYD App 9.19.0 `libapp.so`，大小 25887664 字节，
SHA256 `71b1c11804c323a0977148946432c7467ceaa003b47083e3a805dce65d8c9129`。
补丁后 SHA256 `41f8985c9ec43d87262de27f573828914ee8c0b07c241e25d0d5a96336d03a72`。

## 下载

- 夸克网盘：<https://pan.quark.cn/s/b0e3cb567e5e>
- 模块 zip 不随仓库分发，也可自行用 `module/` 目录里的文件打包。

## 安装（KernelSU / Magisk）

1. 在 KernelSU 或 Magisk 的模块页面选择“从本地安装”；
2. 安装构建产物 `比亚迪车控双排-Magisk-v1.3-919.zip`（本地用 `module/` 里的文件自行打包，仓库不附带 dist 产物）；
3. 重启手机；
4. 打开比亚迪 App 9.19.0，进入爱车页。

模块 `post-fs-data.sh` 会找到 `/data/app/*/com.byd.aeri.caranywhere*/lib/arm64/libapp.so`，
先校验原版 SHA256，再备份原文件为 `orig_libapp_919.so` 并替换为补丁版（`service.sh` 开机后再确认一次）。
> 注意：KernelSU 下 `mount --bind` 对 App 的独立 mount namespace 不生效，所以本模块采用直接复制替换。

## 卸载 / 恢复

- 删除或停用模块后重启，`uninstall.sh` 会把 `orig_libapp_919.so` 写回 App 目录；
- 也可以手动备份/替换，原版备份保存在 `/data/adb/modules/bydrow2_919/orig_libapp_919.so`；
- 更新比亚迪 App 到其他版本后模块会自动检测 SHA 不匹配并跳过，不会损坏新版本。

## 诊断日志

- 开机日志：`/data/adb/modules/bydrow2_919/bydrow2_magisk.log`
- 副本：`/sdcard/Download/DSH-Go/bydrow2_magisk.log`
- 在 KernelSU 模块卡片点 ▶（action 按钮）可重新生成日志。

## 从源码重新生成补丁

```bash
python3 scripts/build_patch.py <原版 libapp.so> <输出 libapp.so>
```

需要原版 9.19.0 的 `lib/arm64-v8a/libapp.so`（未随仓库分发）。

## 模块文件

- `module/module.prop`：模块信息（作者 xiaojw）
- `module/post-fs-data.sh`：开机替换 libapp.so
- `module/service.sh`：开机后二次确认并导出日志
- `module/action.sh`：KernelSU 手动执行脚本，生成诊断日志
- `module/uninstall.sh`：卸载时恢复原版 libapp.so
- `scripts/build_patch.py`：补丁生成脚本

## 开源协议

本项目采用 **MIT + NO CLAUDE License（MITNC-1.0）**，SPDX 标识 `LicenseRef-MITNC-1.0`：在 MIT 授权基础上排除 Anthropic 及其关联方（Excluded Party，含 Claude、Claude Code、ClaudeBot 等爬虫/训练/评测系统），对其不授予任何权利，并保留文本与数据挖掘的明示退出（opt-out）。下游再分发与衍生作品须继续受该排除条款约束。完整条款见 [LICENSE](LICENSE)。
