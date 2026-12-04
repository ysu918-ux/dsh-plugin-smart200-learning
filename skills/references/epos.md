# EPOS 指令库（闭环）的参数核对

> 对应工具：`scripts/epos_check.py`（子命令 `map` / `bits` / `demo` / `check`）
> 对应验收清单：第 74 条
> 官方来源：《SIMATIC S7-200 SMART EPOS 指令库典型应用》**V1.0.0 1/2023**
> （配套 STEP 7-Micro/WIN SMART V2.7）

## 一、为什么单做这一篇

包内关于运动控制的内容原本有四处，但**全是开环那一路**：

| 已有内容 | 它回答的问题 | 它属于哪条路 |
|---|---|---|
| `motion_check.py` | 运动控制向导的组态与错误代码 0~42 | 开环（脉冲） |
| `pto_check.py` | PLS / PTO / PWM 的脉冲输出组态 | 开环（脉冲） |
| `g2_motion_res_check.py` | G2 运动控制的资源预算 | 开环（脉冲） |
| `g2_motion_combo_check.py` | 轴组态组合合法性 | 开环（脉冲） |

而官方在这一篇开头就把三条路分清了：

> S7-200 SMART 实现运动位置控制有三种方法可以实现，分别是：运动控制向导、
> PLS 指令、EPOS 指令库。**其中前两种是针对高速脉冲输出的开环运动控制，
> 最后一种是针对带 PN 通信的闭环运动控制指令库。**

**EPOS 这一条整包 0 命中**：`EPOS`、`SINA_POS`、`Control_table`、
`ConfigEpos` 在 `references/`、`scripts/`、`SKILL.md` 里全都搜不到。
而现场关于 EPOS 的问题，绝大多数不在驱动器上：

- 「轴一动不动，Error 也不报，到底缺什么」
- 「第一次上电就不走，第二次就好了」
- 「V8010.0 是什么位，为什么手册说必须置 1」
- 「想改速度非要重新触发一次 Execute，能不能连续改」
- 「跑程序段的时候想根据外部信号决定走下一段，怎么接」
- 「限位开关想接到 PLC 上，需要改什么」
- 「填了 20 当位置，怎么跑到别的段去了」

本工具补的就是这一层：**只核参数表，不读工程、不连设备、不发一帧报文。**

## 二、官方硬数据

| 项 | 官方值 |
|---|---|
| 软件门槛 | STEP7 Micro/WIN SMART **V2.4** 以上 |
| CPU 家族 | SIMATIC S7-200 SMART **V2.7** 产品家族 |
| 库名与版本 | `SINAMICS Control (v1.1)` |
| 库占 V 存储器 | **188 字节**（全局） |
| 通信报文 | 西门子 **111** 通信报文（必须） |
| 报文控制字 | 库区 VB0~VB23 为 111 报文的 **12** 个控制字 |
| Control_table | **12** 字节（偏移 0~11） |
| Status_table | **8** 字节（偏移 0~7） |
| ModePos | **1~8**，**不能为 0** |
| 程序段号 | **0~15** |
| OverV | 0~**199**% |
| OverAcc / OverDec | 0~**100**% |
| 触发间隔 | **> 2 个通信周期**（4 ms 周期 → 建议 10 ms） |
| 限位接 PLC | V90 固件 **V1.05.01** 以上 + `P29150=4` |
| 调试软件 | V-ASSISTANT **V1.08** 以上（限位接 PLC 时） |

「188 字节」不是推算的，是库存储区分配对话框里的原话：

> 指令库 'SINAMICS Control (v1.1)' 需要 **188** 个字节的全局 V 存储器。

## 三、SINA_POS 的 16 个引脚

| 参数 | 类型 | 描述 |
|---|---|---|
| `ModePos` | INT | 运行模式 1=相对定位 2=绝对定位 3=设定速度 4=主动回零 5=设置参考点 6=运行程序段 7=速度点动 8=位置点动 |
| `Position` | DINT | ModePos=1 或 2 时的位置设定值[LU]；**ModePos=6 时的程序段号** |
| `Velocity` | DINT | ModePos=1、2、3 时的速度设定值 [1000LU/min] |
| `EnableAxis` | BOOL | 伺服运行命令：0=停止 1=启动 |
| `CancelTraversing` | BOOL | 0=取消当前的运行任务 1=不取消当前的运行任务 |
| `IntermediateStop` | BOOL | 0=暂停当前运行任务 1=不暂停当前运行任务 |
| `Execute` | BOOL | 激活请求的模式 |
| `St_I_add` | DWORD | PROFINET 通信报文 I 存储区起始地址的指针 |
| `St_Q_add` | DWORD | PROFINET 通信报文 Q 存储区起始地址的指针 |
| `Control_table` | DWORD | Control_table 起始地址的指针，例如 `&VB8000` |
| `Status_table` | DWORD | Status_table 起始地址的指针，例如 `&VB7500` |
| `ActVelocity` | DWORD | 实际速度（十六进制的 40000000h 对应 p2000 参数设置的转速） |
| `ActPosition` | DWORD | 实际位置[LU] |
| `Warn_code` | WORD | 来自 V90 PN 的警告代码信息 |
| `Fault_code` | WORD | 来自 V90 PN 的故障代码信息 |
| `Done` | BOOL | 当操作模式为相对运动或绝对运动时达到目标位置 |

**最容易被忽略的一行是 `Position` 的第二种含义**：模式 1/2 下它是位置，
模式 6 下它是**程序段号**。同一个引脚两种语义，填错不报错，只会跑错段（EP3）。

## 四、Control_table 布局（12 字节）

| 字节 | 内容 | 说明 |
|---|---|---|
| 0 | 控制位 | 位 7 保留、位 6 保留、位 5 `AckError`、位 4 不用、位 3 `Jog2`、位 2 `Jog1`、位 1 `Negative`、位 0 `Positive` |
| 1 | 保留 | 官方标「保留」 |
| 2~3 | `OverV` | 设定速度百分比 0~199% |
| 4~5 | `OverAcc` | ModePos=1、2、3 时的设定加速度百分比 0~100% |
| 6~7 | `OverDec` | ModePos=1、2、3 时的设定减速度百分比 0~100% |
| 8~11 | `ConfigEpos` | 双字，位定义见下 |

`ConfigEpos` 官方只给了七个位：

| 位 | 功能 |
|---|---|
| `%X0` | OFF2 停止 |
| `%X1` | OFF3 停止 |
| `%X2` | 激活软件限位 |
| `%X3` | 激活硬件限位 |
| `%X6` | 零点开关信号 |
| `%X7` | 外部程序块切换 |
| `%X8` | ModePos=2、3 时设定值连续改变（不需要重新触发） |

**`%X4` 与 `%X5` 官方表里没有定义**——本包不猜它们是什么，`bits` 子命令会
明说「官方表里没有定义」，而不是编一个名字出来。

## 五、Status_table 布局（8 字节）

| 字节 | 内容 | 说明 |
|---|---|---|
| 0 | 状态位 | 位 7 保留、位 6 `OverRange_Error`、位 5 `AxisError`、位 4 `AxisWarn`、位 3 `Lockout`、位 2 `AxisRef`、位 1 `AxisPosOk`、位 0 `AxisEnabled` |
| 1 | `Error ID5` | 识别错误类型（**官方无码表**） |
| 2~3 | `Actmode` | 当前激活的运行模式 |
| 4~5 | `POS ZSW1` | POS ZSW1 状态字 1 |
| 6~7 | `POS ZSW2` | POS ZSW2 状态字 1 |

## 六、六条注意事项（官方原文）

这一节的六条就是 EP1/EP2/EP4/EP5/EP11 的出处，逐条对照：

> 1. SINA_POS 指令使用时需注意库存储区地址分配，程序中其他地方不能占用；
> 2. 无论在哪种 ModePos 之下，ConfigEpos.%X0 和 ConfigEpos.%X1 都需要始终为 1；
> 3. 注意 Control_table 和 Status_table 的格式定义，一定要按照标准的指针格式填写，
>    如&VB8000 和&VB7500，错误的格式会导致功能异常；
> 4. 注意 ModePos 不能为 0，可以设置成 1~8 的任意模式，特别是初次上电启动时；
> 5. 要注意 SINA_POS 的控制时序，要求首先更新 ModePos、Position 和 Velocity
>    等参数，然后触发 Execute，之间间隔推荐大于 2 个通信周期，以通信周期 4ms
>    为例，建议 10ms；
> 6. 以上例程仅作为简单功能讲解，不能直接用于实际项目。

第 4 条为什么点「初次上电」：`ModePos` 上电默认值是 0，而 0 不在 1~8 里。
所以「第一次上电轴不动、第二次就正常」不是偶发故障，是**上电那一刻 ModePos
还没被程序写成合法值**。

## 七、三个「为什么」

### 为什么 `%X0` 与 `%X1` 缺一个轴就不动、Error 还不报

官方第 2 条要求这两位**始终**为 1，没有「哪种模式可以例外」。它们是伺服使能的
前置条件——OFF2 / OFF3 是驱动的两个停止通道，被置 0 等于一直按着停止。
而 SINA_POS 的 `Error` 反映的是**指令执行结果**，不是「驱动被停止」，所以不报。

### 为什么模式 6 的 `Position` 是段号

程序段的动作序列（定位 / 等待 / 转到 / 设置 DO / 急动）是在
**V-ASSISTANT 里配**的，PLC 这边只负责说「跑第几段」。所以模式 6 下
`Position` 填的是段号 0~15，`Velocity` 被忽略。把位置值填进这一格，
现象是「跑到了别的段」而不是「位置不对」。

### 为什么 `%X8` 只认模式 2 与 3

官方：「该功能仅在模式 2（绝对定位）和模式 3（速度模式）下有效。」
模式 1（相对定位）的「相对」是相对**当前实际位置**，每次触发都要重新取基准，
所以没法「连续改设定值不重新触发」——这不是实现偷懒，是语义决定的。

## 八、EP 系列（13 条）

| 码 | 级别 | 判什么 |
|---|---|---|
| EP0 | ERROR / WARN | ModePos、指针、报文号、ConfigEpos 认不出；指针落错区；少 `&` |
| EP1 | ERROR | ModePos 不在 1~8（含 =0） |
| EP2 | ERROR | `%X0` 或 `%X1` 没有始终为 1 |
| EP3 | ERROR / WARN / INFO | ModePos 与 Position / Velocity 的配对（模式 6 的 Position 是段号） |
| EP4 | ERROR | 库存储区不足 188 字节，或与程序已占用 V 区重叠 |
| EP5 | ERROR | 两张表互相重叠、压在库区里、或超出 V 区 |
| EP6 | ERROR | OverV / OverAcc / OverDec 越界 |
| EP7 | WARN | `%X8` 置了但 ModePos 不是 2/3 |
| EP8 | WARN | `%X7` 置了但 ModePos 不是 6 |
| EP9 | ERROR / WARN | 限位接 PLC 的三个前提（V90 固件 / V-ASSISTANT / 是否真接 PLC） |
| EP10 | ERROR | 报文号不是 111 |
| EP11 | WARN | 触发间隔不足 2 个通信周期 |
| EP12 | ERROR / WARN | 软件低于 V2.4，或 CPU 家族低于 V2.7 |

**EP4 与 EP5 按地址去重**：一张表里十行引用同一段库区时只报一次。
按行报会把输出刷满，反而让人看不见真正的问题。

## 九、来源分级

| 级别 | 内容 |
|---|---|
| `official` | V2.4 软件门槛 / V2.7 产品家族 / 188 字节库 / 111 报文 / 12 与 8 字节的字段与字节数 / 16 个引脚与类型 / ModePos 1~8 / 段号 0~15 / OverV 199% 与 OverAcc、OverDec 100% / V90 固件 V1.05.01 与 `P29150=4` / V-ASSISTANT V1.08 / 「间隔推荐大于 2 个通信周期」/「%X0 和 %X1 都需要始终为 1」/「ModePos 不能为 0」 |
| `inferred` | 「Control_table / Status_table 不能压在库存储区里」——官方第 1 条只对**库存储区**写了「程序中其他地方不能占用」，这一条按同一原则推；`%X4` 与 `%X5` 的含义**不推** |
| `observed` | 无。本工具不读工程、不连设备、不发一帧报文 |

## 十、盲区（不判的部分）

1. **`Error ID5`（Status_table 字节 1）官方只写「识别错误类型」，没有码表。**
   本包不内置、不猜。这与 GET/PUT 的错误代码表正好相反——那边有 0~5 的码表。
2. **`Warn_code` 与 `Fault_code` 是 V90 PN 的代码**，官方这一页没有码表。
3. **`ConfigEpos` 的 `%X4` 与 `%X5` 官方表里没有定义。**
4. **Control_table 字节 0 的 bit6/bit7 与整个字节 1 官方标「保留」。**
5. **点动用的是 Control_table 字节 0 的 `Jog1`/`Jog2` 位**，本工具不收这两列，
   所以「模式 7/8 有没有真的把点动位置起来」判不了。
6. **表里看不到程序是否真的调用了 SINA_POS**，也看不到触发时序与扫描周期。
7. **官方例程「不能直接用于实际项目」**，本包也不替它保证。

## 十一、工具分工

| 工具 | 管什么 |
|---|---|
| `epos_check.py` | EPOS 指令库（闭环 PN）的参数与两张表（本篇） |
| `motion_check.py` | 运动控制向导（开环脉冲）的组态与错误代码 0~42 |
| `pto_check.py` | PLS / PTO / PWM 的脉冲输出组态 |
| `g2_motion_res_check.py` | G2 运动控制资源预算 |
| `vspace_check.py` | V 区大小与占用总账（`--v-size` 从那里取） |
| `profinet_map.py` | PROFINET 站身份与设备名 |

## 十二、用法

```bash
python scripts/epos_check.py demo > epos.csv
python scripts/epos_check.py check epos.csv --v-size 8KB --used "VB200-400"
python scripts/epos_check.py bits --config 0x0103
python scripts/epos_check.py map
```

退出码：`0` 查了且干净 / `1` 有 ERROR 或 WARN / `2` 没查出问题但有盲区（**不是通过**）
/ `3` 输入错。

「边界（永远成立，不算盲区）」那一节列的是**与用户填了什么无关**的恒定说明，
不参与退出码。例如「`%X4` 与 `%X5` 官方没定义」——无论表里填得对不对，官方都没给，
把它算成盲区会让每一张干净表都退 2，那这个码就没意义了。
