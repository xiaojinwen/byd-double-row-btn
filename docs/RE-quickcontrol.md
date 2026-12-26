# 车控按钮布局的逆向笔记

记录到 2026-12-26 为止对 `libapp.so`（BYD App 9.19.0，sha256 `71b1c118…`）的静态分析结果，
以及两个**尚未解决**的问题。工具见 `scripts/disasm.py`（需要 `pip install capstone`）。

## 已经改对的 7 个补丁点

| 地址 | 函数 | 作用 |
| --- | --- | --- |
| `0x1111164` | `_buildScreen` | `x4 = this.field_27`，即每排单元数 |
| `0x158652c` / `0x158654c` / `0x1586558` | `_calculateFirstScreenCount` | 三个屏宽分支的每页容量 |
| `0x155b03c` | `_QuickControlCellState` 构造 | `field_27` 初值 |
| `0x1118888` | `_secondScreenHeight` | 行数除数（读 `field_27`） |
| `0x1118a08` | `_firstScreenHeight` | 首屏高度，整函数重写（0x4c 字节） |

## 反汇编读出来的语义

### `_buildScreen`（0x111111c 起）

```
ldur d2, [x3, #0x7f]        ; d2 = scale
fmov d1, #16.0
add  x17, x27, #0x37, lsl#12
ldr  d0, [x17, #0xfe0]      ; d0 = 常量池里的基准值（见下方“重要发现”）
fmul d3, d2, d1             ; 16*scale
ldur x4, [x3, #0x27]        ; x4 = field_27   <- 我们改成 4/5
fmul d4, d2, d0             ; d4 = base*scale  -> 存到 [x29,#-0x60]
ldur w1, [x0, #0xb]         ; w1 = 某个宽度字段（32 位，smi）
sbfx x16, x1, #1, #0x1f     ; x16 = w1 >> 1
scvtf d2, x4                ; d2 = (float)field_27
fdiv d5, d0, d2             ; d5 = (w1/2) / field_27
fcvtps x1, d5               ; 向上取整
lsl  x1, x1, #1             ; *2
bl   0x9a92d0               ; 按这个长度分配列表
```

也就是说 **每排单元数确实参与了宽度方向的除法**，理论上 5 个应该变窄。
但实测没变窄，说明按钮自身的尺寸来自另外一段代码（见“未解决 1”）。

### `_secondScreenHeight`（0x111887c 起）

```
x0 = field_2f (数量)，<=0 时取 1
x2 = field_27 (每排几个)
d2 = (float)x0 / (float)x2 ; 向上取整 -> 行数 rows
d3 = rows * (base * scale)
if rows > 1: d3 += (rows-1) * (16 * scale)
```

### `_firstScreenHeight`（原厂 0x1118a08，19 条）

```
add x17,x27,#0x37,lsl#12 ; ldr d1,[x17,#0xfe0]
ldur d2,[x1,#0x7f]       ; scale
fmul d3,d2,d1            ; base*scale
tbnz w2,#4, ...          ; 原厂有个按位标志的条件分支
fmov d4,#8 / fmul / ...
fadd / ldur d6,[x1,#0x53]
ret
```

v1.3 和新脚本都是把整段覆盖成「排数 × 基准高度」，不再走 `tbnz` 分支。

## 关于 `74.0`：文件里搜不到，但池里确实是它

用字节搜索找 `<d` 形式的 74.0（`0000000000805240`）在整个文件里 **0 次命中**。
原因不是它不存在，而是它不在文件里以原始 8 字节存放——AOT 的对象池是加载期才铺出来的
（blutter 输出开头写着 `pool heap offset: 0x1900080`，池在堆空间里，不在文件偏移上）。

blutter 直接给出了答案：

```
[pp+0x37fe0] IMM: double(74) from 0x4052800000000000
```

所以**原厂单排尺寸就是 74.0**，旧 README 是对的；我之前"枚举 PP 让 PP+0x37FE0 落在 70~78
从而推出 77.317、并去改文件偏移 0x2AE9B0"的做法是错的——那个偏移根本不是池条目，
所以那一版 dense 补丁自然毫无反应。


`README` 里写的「74.0」是经验值（按屏幕实测反推），不是从常量池读出来的：
## 已解决（blutter 还原）：5 个时按钮缩小

**blutter 跑通后拿到的真相**（`temp/blutter_out/asm/icar/presentation/widgets/cells/quick_control_cell/qc_item_widget.dart`）：

```
_QCItemWidgetState::build (0x1141108)
  0x114114c  bl AppSizing::factorOf        ; d0 = 缩放系数
  0x1141154  stur d0, [fp, #-0x90]         ; 存成 scale
  ...
  0x1141dd8  add x17, PP, #0x37, lsl #12
  0x1141ddc  ldr d2, [x17, #0xfe0]         ; [pp+0x37fe0] IMM: double(74)
  0x1141de0  fmul d3, d1, d2               ; d3 = scale × 74
  0x1141de8  AllocateBoxDecorationStub
  ...
  0x1141e58  r4 = const [... "height", 0x2, "width", 0x1 ...]
  0x1141e60  Container(width: d3, height: d3, decoration: ..., child: ...)
```

**结论**：按钮就是**边长 = AppSizing.factorOf() × 74.0 的正方形**（一个 `Container` 同时把
同一个 double 传给 width 和 height）。所以之前改 `_buildScreen` 的网格行高、改 `_secondScreenHeight`
都没用——那些是外层容器的尺寸，按钮自己的方块是这里画的。

**池里的常量是 74.0**：`[pp+0x37fe0] IMM: double(74) from 0x4052800000000000`。
（之前我用"枚举 PP 使 PP+0x37FE0 落在 70~78"反推出 77.317 并去改 0x2AE9B0，那是巧合——
那个偏移根本不是池条目，所以改了没任何反应。）

**正确补法**：不动常量本身（74 被别的代码共用），只把**我们这几条指令**改指向池里另一个
现成的更小 double：

```
原厂  add x17, PP, #0x37, lsl #12  +  ldr dN, [x17, #0xfe0]   ; pp+0x37FE0 = 74.0
改后  add x17, PP, #0x88, lsl #12  +  ldr dN, [x17, #0x430]   ; pp+0x88430 = 55.686
```

55.686 / 74 = 0.7524。三处引用同一个常量的代码都改：

| 地址 | 位置 |
| --- | --- |
| `0x111112c/0x1111130` | `_buildScreen` 首屏尺寸 |
| `0x11188cc/0x11188d0` | `_secondScreenHeight` |
| `0x1141dd8/0x1141ddc` | `qc_item_widget` 的按钮方块 |

改的是"指向"，不是常量值，所以没有副作用；还原 profile 里把这 6 条指令写回原厂即可。
## 未解决 2：编辑弹窗的位置（占位）

用户的原始需求其实是**编辑弹窗**里的摆放位置，不是爱车页那个网格：

> 编辑弹窗那里，不随图标移动而后续全部受影响

好消息：二进制里保留了完整源码路径和符号名，弹窗文件就在里面：

```
0x00120bce  package:icar/presentation/widgets/cells/quick_control_cell/qc_edit_sheet.dart
0x000c6042  package:icar/presentation/widgets/cells/quick_control_cell/qc_screen_widget.dart
0x00152a57  _QuickControlCellState@2704456788.
0x000ab651  nativeQuickControlOrder
0x000c1205  filterNativeQuickControlOrder
```

`qc_edit_sheet.dart` 就是编辑弹窗，`nativeQuickControlOrder` / `filterNativeQuickControlOrder`
看起来正是「顺序」相关的数据流。**但名字到代码地址的映射还没建立**，所以还不能下补丁。

## 下一步（按性价比排序）

### 环境搭建进度（2026-12-26）

目标：跑 blutter 把 Dart 结构还原出来，一次性解决「按钮高度来源 / 编辑弹窗占位 / 卡片移除 / tab 懒加载」。

| 项 | 状态 |
| --- | --- |
| WSL 运行时（MSIX 3.0.5.0） | ✅ 已安装 |
| 虚拟化（固件 + Hypervisor） | ✅ 已开启 |
| Ubuntu 根文件系统 | ✅ 已下到 `E:\WSL\rootfs.tar.gz`（28.6MB，ubuntu-base 24.04.5） |
| 发行版导入 | ⏳ 报 `HCS_E_SERVICE_NOT_AVAILABLE`，**需要重启一次**才能起虚拟机服务 |
| WSL1 兜底 | ❌ 该 WSL 版本报 `WSL_E_WSL1_NOT_SUPPORTED` |

重启后要跑的两步：

```powershell
wsl --import Ubuntu-Dev E:\WSL\Ubuntu E:\WSL\rootfs.tar.gz --version 2
wsl -d Ubuntu-Dev -u root -- bash /mnt/e/project/byd-double-row-btn/scripts/wsl_blutter.sh
```

1. **用 blutter 把快照还原成带名字的伪代码**。
   它能把 `libapp.so` + `libflutter.so` 还原出类/方法结构和调用关系，
   上面「名字 → 地址」的问题一次性解决，然后：
   - 在 `_QuickControlCellState` / cell 的 build 里找按钮宽高算式，加 4/5 系数；
   - 在 `qc_edit_sheet.dart` 对应方法里把「按 index 紧凑排列」改成「按槽位摆放」。
   仓库里没有 blutter，需要联网拉取并本地编译。
2. 没有 blutter 时的土办法：用 `scripts/disasm.py func <地址>` 逐个看那 6 个未定位的
   `base*scale` 使用者，找出哪个把结果写进了「尺寸」字段——大概率是
   `0x1141dd8` 或 `0x113dfe0` 这一带。
3. 编辑弹窗：从 `qc_edit_sheet` 的字符串引用入手，找加载这些常量的函数
   （Dart 的字符串常量在池子里，引用它的代码通常就在同一条调用链上）。

## 已排除的做法

- 直接改常量池里的「74.0」：文件里根本没有这个 double，改不了。
- 只改 `field_27`：已经证明不够（宽度除法虽用到了，但按钮尺寸另有来源）。
- 猜一个 `--extra-site` 盲打：会崩 UI，不做。

## 启动耗时：首页 / Tab 结构侦察

用 `scripts/scan_symbols.py` 在快照里搜到的相关符号：

```
[HomeShellDelegate] vehicle pre-seeded:
[HomeShellDelegate] no cached vehicle, refresh requested
[HomeShellDelegate] onContainerReady failed:
[HomeShellDelegate] vehicle preInit failed:
[HomeShellDelegate] bridgeTabBarVisibility failed:
_buildPageView@1571223488
_buildPageViewContent@1842061276
IndexedStack / _RawIndexedStack / RenderIndexedStack
PageView.builder / _buildPageView
AutomaticKeepAliveClientMixin（多处）
_parseAndCacheQuickControlWidgets@2704456788
```

能看出的结构：`HomeShell` 里有一个 TabBar + PageView（`_buildPageView`），
启动阶段还会做车辆预置（`vehicle pre-seeded` / `preInit`）。

**尚未定位**：`_buildPageView` 到底是不是懒构建、首个 tab 是否被预建。
名字到地址没映射之前无法下补丁。

### 另一个更要紧的点：双排补丁本身会增加首屏构建量

- 原厂：每页 4 个 → 首屏建 4 个 cell
- 本补丁双排：每页 8 个 → 首屏建 8 个 cell
- 每排 5 个 + 双排：10 个 cell

`_calculateFirstScreenCount` 被改成 `per_row * rows`，这些 cell 都要构建。
如果“启动变慢”是装了这个模块之后才有的，这大概率就是直接原因，
而不是 App 自己的 tab 预加载。

**A/B 验证方法**：设置页把排数改成「1 排」（等价原厂单排的构建量），重启 App 对比。
注意：1 排/3 排以前会静默回退到 2 排的 profile（已修），现在 18 个档位 profile 都齐。

### 二进制布局（2026-12-26 实测）

```
.rodata   addr=0x00000340  size=9,983,088    ← 快照数据/字符串/常量池
.text     addr=0x00990000  size=15,807,072   ← 机器码（_buildScreen 等都在这里）
.dynsym   addr=0x00000270  size=144          ← 只有 6 个条目，没有可用符号
```

- **没有 `.symtab`**，所以「名字 → 地址」没法靠符号表解决。
- 试过用「池偏移 0x37FE0 + 枚举 PP」的办法反查常量池里的基准值：只命中一个 `0x2769d0 → 77.32`，
  不是 74，说明 x27 不是 .rodata 里一个固定的 8 字节对齐偏移，这条路不通。
- `.text` 里 `0x99000c` 起有 52 字节零填充（`.text` 开头），但它后面紧跟真实代码，
  之前的 `0x9a6930` 洞穴已验证不可用（夹着 `0x00efc920` 数据）。

### 工具链现状

| 方案 | 状态 |
| --- | --- |
| blutter（能出带类名的伪代码） | ❌ 本机是 Windows，blutter 要 Linux/macOS |
| WSL | ❌ `wsl --status` 报「未安装用于 Linux 的 Windows 子系统」 |
| capstone 手读汇编 | ✅ 可用，`scripts/disasm.py` |
| 符号表 | ❌ 只有 `.dynsym` 6 项 |
| darter / doldrums（Rust 版快照解析） | ❌ 无 `cargo` / `rustc`，且没有官方预编译 Windows 包 |
| 自行编译 blutter | ❌ 无 `cmake`、无 MSVC / MinGW，无 Docker |

结论：**三件未完成的事（编辑弹窗占位、首个 tab 懒加载）都卡在同一处** ——
没有「函数名 → 代码地址」的映射。装好 WSL 后跑一次 blutter 就能一次性解决。

### 待办清单（都缺同一个能力）

| 需求 | 类型 | 缺什么 |
| --- | --- | --- |
| 每排 5 个时按钮缩小 | 常量/算术语义 | ✅ 已完成（`--dense-cells`；3 处 74 一起缩，真机 153×153，见文末） |
| 编辑弹窗按槽位摆放 | 业务逻辑 | 弹窗 widget 的 build 方法地址 |
| 启动不预加载首个 tab | 生命周期 | shell 的 tab 构建代码地址 |
| 移除「智慧生态 / 地图服务」卡片 | 布局结构 | ✅ 已完成（改 `WidgetRegistry` 注册的闭包，见 [RE-hide-cards.md](RE-hide-cards.md)） |

剩下两项都要「名字 → 地址」，没有例外。

**先要判断的一件事**：这两张卡片如果是服务端下发（BFF 配置里的 home module 列表），
那么改客户端代码是无效的，必须改接口或做响应改写。判断方法：断网/飞行模式下打开
爱车页，看这两块还在不在 —— 还在就是本地硬编码，消失就是服务端配置。

> 2026-12-26 更新：这两张卡片是**配置里的 `className` 驱动本地 `WidgetRegistry` 建 widget**，
> 所以改客户端有效、不用做接口响应改写。做法与地址见 [RE-hide-cards.md](RE-hide-cards.md)。

### 真机实测结果（2026-12-26 19:10）

把 dense_v2.so（sha 54e59e30…）推到设备、重启 App 后截图测量：

| | 宽 | 高 |
| --- | --- | --- |
| 原厂 74.0 | 199px (75.8dp) | 180px (68.6dp) |
| dense 55.686 | **151px (57.5dp)** | **129px (49.1dp)** |
| 比值 | 0.759 | 0.717 |

设备上读回的 6 条指令也完全对得上：

`
0x1141dd8 = 91422371   add x17, x27, #0x88, lsl#12
0x1141ddc = fd421a22   ldr d2, [x17, #0x430]
0x111112c = 91422371   0x1111130 = fd421a20
0x11188cc = 91422371   0x11188d0 = fd421a20
`

（高度比值 0.717 略低于 0.752，是因为卡片内图标/文字的占位没跟着缩，量出来的白底被内容撑出一点余量。）
### 修正（2026-12-26 19:21）：qc_item_widget 里其实有 **3 处**读 74

第一次只改了 `x1141dd8` 那一处，结果**宽度变了、高度没变**。用 blutter 全树搜 pp+0x37fe0 才看清：

`
qr_cell.dart      0x111112c  _buildScreen 首屏尺寸
qc_cell.dart      0x11188cc  _secondScreenHeight
qc_cell.dart      0x1118a08  _firstScreenHeight（我们整段重写，不走池）
qc_edit_sheet.dart 0x113b5a0 / 0x113b68c / 0x113dfe0   （编辑弹窗，暂未动）
qc_item_widget.dart 0x1141dd8  Container#1 的 width/height
qc_item_widget.dart 0x1141ef4  圆角半径 Radius(74×scale)
qc_item_widget.dart 0x1141f50  Container#2 的 height/width  ← 界面上的高度来自这里
`

三处必须一起缩，否则卡片会变成"宽度缩了、高度没变"的怪形状（半径不缩还会变圆形）。

三处都改之后真机实测（连通的白色卡片包围盒）：

| | 宽 | 高 |
| --- | --- | --- |
| 原厂 74.0 | 199px | 203px |
| dense 全部 3 处 | **153px** | **153px** |
| 比值 | 0.769 | 0.754 |

卡片变成 153×153 的正方形，宽高同步缩小 ✓
