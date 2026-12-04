# V3.3 新增了什么（G2 固件 V3.3 的增量清单）

> 适用范围：S7-200 SMART **G2，固件 V3.3**。V3.2 及以下没有这些项。
> 官方依据：S5619（V3.3 新特性）、S5620（SR24 技术参数）、S5663（轴组）。
> 这一页只回答「V3.3 比 V3.2 多了什么」；怎么配、够不够，归各自的页。

## 一、先回答最常被问的三句

1. **V3.3 不是所有 G2 都能升**：只有固件 V3.3 的 ST32 / SR24 支持这些新功能。
2. **升上去降不回来**：固件 V3.3 的 CPU **不能降级**到 V3.2 或任何更早版本。
   这句话必须在升级前讲清——它不是「出问题再刷回去」的那种升级。
3. **新 CPU 是 SR24，继电器输出**：板载 16 点数字量输入 / 8 点继电器输出。继电器在
   **电阻负载**下最大开关频率 1 Hz，所以**不能做 PTO/PWM、不能当高速脉冲输出**，
   PTO 轴为 0。要带伺服或步进就选 ST32——这两块的账不一样。

## 二、新硬件：1 个 CPU + 2 块信号板 + 7 个扩展模块

| 类型 | 型号 | 订货号 | 点数 / 功能 | 细节页 |
|---|---|---|---|---|
| CPU | **SR24**（AC/DC/继电器） | `6ES7288-1SR24-0AA0` | 16 DI / 8 继电器 DO | `references/g2-sr24.md` |
| 信号板 | SB AE01 | `6ES7288-5AE01-0AA1` | 1 点模拟量输入 | `references/g2-io-capacity.md` |
| 信号板 | SB BA01 | `6ES7288-5BA01-0AA1` | 电池板 | `references/g2-io-capacity.md` |
| 扩展 | EM DE08 | `6ES7288-2DE08-0AA1` | 8 点数字量输入 | `references/g2-io-capacity.md` |
| 扩展 | EM DT08 | `6ES7288-2DT08-0AA1` | 8 点晶体管型数字量输出 | `references/g2-io-capacity.md` |
| 扩展 | EM DR08 | `6ES7288-2DR08-0AA1` | 8 点继电器型数字量输出 | `references/g2-io-capacity.md` |
| 扩展 | EM DT16 | `6ES7288-2DT16-0AA1` | 8 点数字量输入 / 8 点晶体管型输出 | `references/g2-io-capacity.md` |
| 扩展 | EM AM03 | `6ES7288-3AM03-0AA1` | 2 点模拟量输入 / 1 点模拟量输出 | `references/g2-io-capacity.md` |
| 扩展 | EM AQ02 | `6ES7288-3AQ02-0AA1` | 2 点模拟量输出 | `references/g2-io-capacity.md` |

**同名模块的功耗不要照 V2 抄**：`DE08`/`DT08`/`DR08` 这几个名字在 V2 线里就有，但 G2 的
是另一个订货号。按名字取会把 V2 的电流安到 G2 头上——判据见 `references/power-budget.md`
（G2 型号只认带 `_V33` 后缀的条目）。

## 三、新功能：两条

V3.3 相对 V3.2 真正「从没有到有」的功能只有两条（矩阵里 `no → yes` 的只有这两格）：

### 3.1 I/O 变量表原生导入

V3.2 只有**变量表 / UDT / FB 的导入导出**，没有 I/O 变量表这一条。V3.3 才有。

这条最容易被顺手说错：拿 V3.3 的点表工作流去讲 V3.2，用户会在软件里找不到入口。
按代问的判据是 `version_check.py query --feature io_variable_table_import`，
点表本身怎么排归 `references/symbol-table.md`。

### 3.2 轴组（IRT 轴组）

V3.3 起支持 IRT 轴组，这是 V3.2 完全没有的一档功能：

- **只支持笛卡尔坐标系**，插补是 2D/3D 直线与 2D/3D 圆弧；新增
  `MC_MoveCircularAbsolute` / `MC_MoveCircularRelative`。
- IRT / 虚轴轴组**支持辅助轴**；PTO 轴组**不支持**辅助轴。
- 轴组规则（S5663）：最多 2 个轴组；同一个轴可以在不同轴组里重复使用；轴组内仅线性轴、
  各单位必须一致（辅助轴可以不一致）；PTO 与 IRT **不能**配进同一个轴组；单组最多 3 轴。

所以「V3.2 上配 BufferMode」不是配错了，而是**这个管脚不存在**。按代问的判据是
`version_check.py query --feature irt_axis_group`。过渡模式与批次规则见
`references/g2-group-blend.md`，插补几何见 `references/g2-sync-gear-cam.md`，
资源与根数见 `references/g2-motion-res.md`。

## 四、SR24 的技术参数（S5620 逐字）

| 项 | SR24 |
|---|---|
| 保持存储区 | 最大 **40 KB** |
| 数据存储区（V） | **100 KB** |
| 程序存储区 | **120 KB**（用户定义区域 896 KB） |
| 板载 I/O | 16 DI / 8 继电器 DO（干触点 5–30 V DC 或 5–250 V AC，每点额定 2 A） |
| 扩展能力 | 扩展模块最多 16 个，信号板最多 2 个 |
| 高速计数 | HSC **8 个**，单相与 A/B 相均为 **200 kHz**；脉冲捕捉输入 16 个；循环中断 10 个（1 ms 分辨率） |
| PID | **16 路** |
| 供电 | 5 V DC 最大 **1680 mA**；传感器电源（24 V DC）最大 300 mA |
| 过程映像 | 584 位输入 / 584 位输出；M 512 位（M0.0–M63.7）；计数器 512 个 |
| 通信 | 2 个 PROFINET 口 + 1 个 RS485 + 2 个可选 RS232/RS485；作 IO 控制器最多连 10 台 IO 设备（IRT 设备最多 8 台），作 I-device 连 1 个控制器 |

**ST32 的 V3.3 参数沿用 V3.2 页**——S5620 末尾明写了这一句。所以「ST32 升到 V3.3 之后
存储区变没变」的答案是：按 V3.2 页的数字看，官方没有再给一张新表。ST32 的 5 V 供电本包
仍标**未核实**，不拿 SR24 的 1680 mA 或 V2 的 1400 mA 顶替。

## 五、边界

- 只登记「V3.3 比 V3.2 多了什么」，**不判某个项目该不该升级**——那要看程序用到什么、
  能不能接受不可降级、现场备件是不是 V3.3。
- 不给 S5619 / S5620 没写的数字：ST32 的 5 V 供电、ST32 的 V3.3 存储区都不在这里编。
- 继电器 1 Hz 是**电阻负载**下的数字；感性负载更低，本包不给推算值，只说「别当高速输出用」。
- 升级流程、降级风险的处置步骤归 `references/firmware-update.md`，本页只讲「升了就没有回头路」。
- 新模块的点数额度与「插满还能不能再加」归 `references/g2-io-capacity.md`；
  电流合计归 `references/power-budget.md`。

## 六、这份清单自己算得出来

本页不是手写清单，它和 `version_check.py diff` 说的是同一件事：

```bash
# ST32 这条线：V3.2 → V3.3
python scripts/version_check.py diff --from g2_v32 --to g2_v33_st32

# SR24 这条线（PTO 5 轴 → 0 轴；SR24 是真新增型号，会单独列在「新增型号」下）
python scripts/version_check.py diff --from g2_v32 --to g2_v33_sr24

# ST32 ↔ SR24 是换型号，不是升代
python scripts/version_check.py diff --from g2_v33_st32 --to g2_v33_sr24
```

两条命令的差别本身就是一句要紧的话：**同一代的两条档案不一样**。V3.3 有 ST32 与 SR24
两条，所以写 `--to V3.3` 会被拒绝并列出两个候选——这不是工具不友好，是「ST32 和 SR24
不许合并」那条规矩在起作用。

`diff` 里有一类要看清：**`unknown→yes` 记作「由未核实变支持」，不是「新增」**。前者
可能只是这一代终于读到了逐字数字，后者才是官方新增功能。两件事混着说，就是在替官方
编历史。

同一条规矩也管着抬头：`--from g2_v33_st32 --to g2_v33_sr24` 是**同一代的两条档案**，
所以写的是「档案差异」而不是「代际差异」，并说明那些「待确认 → 已核实」只是另一条
档案读到了逐字数字，不是换型号带来的能力。同理，「新增型号」只收**型号真的多了**的
订货号；V2 的 -0AA0 与 -0AA1 是同一批型号的两种固件尾号，列在「同型号换尾号」下面——
说成新增型号，就等于说 -0AA0 时代没有 ST20。

## 事实源

29 条断言全部来自官方页，逐条可查（`scripts/claims.jsonl`，`claims.py` 可自检）。
下表的 `claim_id` 是事实源里的键，改数字要改那一处。

| claim_id | 一句话 | 来源 |
|---|---|---|
| `hw.cpu_sr24` | V3.3 新增 CPU SR24（AC/DC/继电器），`6ES7288-1SR24-0AA0`；只有固件 V3.3 的 ST32/SR24 支持新功能 | S5619 |
| `fw.v33_no_downgrade` | 固件 V3.3 的 CPU 不能降级到 V3.2 及任何更早版本 | S5619 |
| `hw.sb_ae01` | 新增信号板 SB AE01（1 点模拟量输入） | S5619 |
| `hw.sb_ba01` | 新增信号板 SB BA01（电池板） | S5619 |
| `hw.em_dt08` | 新增 EM DT08（8 点晶体管型数字量输出） | S5619 |
| `hw.em_de08` | 新增 EM DE08（8 点数字量输入） | S5619 |
| `hw.em_am03` | 新增 EM AM03（2 点模拟量输入 / 1 点模拟量输出） | S5619 |
| `hw.em_aq02` | 新增 EM AQ02（2 点模拟量输出） | S5619 |
| `hw.em_dt16` | 新增 EM DT16（8 点数字量输入 / 8 点晶体管型输出） | S5619 |
| `hw.em_dr08` | 新增 EM DR08（8 点继电器型数字量输出） | S5619 |
| `hw.relay_no_highspeed` | 继电器输出不得用于 PTO/PWM 或高速脉冲输出；电阻负载最大开关频率 1 Hz | S5620 |
| `motion.irt_axis_group` | IRT 轴组自 V3.3 起支持：笛卡尔坐标系、2D/3D 直线与圆弧插补、新增两条圆弧指令 | S5619 |
| `motion.axis_group_max_groups` | 最多创建 2 个轴组；同一个轴可在不同轴组中重复使用 | S5663 |
| `motion.axis_group_linear_only` | 轴组内仅支持线性轴、单位一致；辅助轴单位可不一致 | S5663 |
| `motion.axis_group_mixed_forbidden` | PTO 与 IRT 不能同组；PTO 与虚轴都可以被选进轴组 | S5663 |
| `motion.axis_group_pto_no_aux` | PTO 轴组不支持辅助轴；IRT/虚轴轴组的辅助轴只支持 IRT 或虚轴 | S5663 |
| `motion.axis_group_dims` | 轴组分 2D 与 3D；单组最多控制 3 个轴 | S5663 / S4074 |
| `spec.sr24.retain_area_kb` | SR24 保持存储区最大 40 KB | S5620 |
| `spec.sr24.v_data_kb` | SR24 数据存储区（V）100 KB | S5620 |
| `spec.sr24.program_kb` | SR24 程序存储区 120 KB，用户定义区域 896 KB | S5620 |
| `spec.sr24.onboard_io` | SR24 板载 16 DI / 8 继电器 DO | S5620 |
| `spec.sr24.expansion` | SR24 扩展模块最多 16 个、信号板最多 2 个 | S5620 |
| `spec.sr24.hsc` | SR24 HSC 8 个（200 kHz）；脉冲捕捉 16 个；循环中断 10 个 | S5620 |
| `spec.sr24.pid_loops` | SR24 PID 回路 16 路 | S5620 |
| `spec.sr24.supply` | SR24 供电 5 V DC 最大 1680 mA；24 V 传感器电源 300 mA | S5620 |
| `spec.sr24.process_image` | SR24 过程映像 584 位输入 / 584 位输出；M 512 位；计数器 512 个 | S5620 |
| `spec.sr24.comm` | SR24 通信：支持 PROFINET，作 IO 控制器最多 10 台（IRT 8 台）；端口数 2 PN + 1 RS485 + 2 可选——**端口数本轮摘录未逐字覆盖**，见该条 note | S5620 |
| `spec.sr24.pto_axes` | SR24 不能做 PTO/PWM：板载是继电器，PTO 轴为 0 | S5620 |
| `spec.st32_v33_ref_v32` | ST32 的 V3.3 技术参数沿用 V3.2 页 | S5620 |
