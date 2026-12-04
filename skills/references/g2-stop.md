# 停止与暂停指令的语义

包内早就知道「轴停在 StandStill 才算停稳」，`g2-restart.md` 也讲过 Busy 期间
再给沿会怎样。但**没有任何一处讲清楚**：

- `MC_Stop` 与 `MC_Halt` 有什么区别？
- 停完之后轴处在什么状态，为什么有时候「停了就再也走不了」？
- 减速过程中能不能直接接一条新指令？
- 为什么「按了暂停，回零还在跑」？

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `g2_restart_check.py` | Busy 期间再给沿会怎样（指令重启） | 只讲重启，不讲停完处在什么状态 |
| `g2_probe_check.py` | 探针与 `MC_AbortTrigger` 的超驰 | 超驰只覆盖探针那一路 |
| `g2_group_blend_check.py` | 轴组指令的 `BufferMode` 与 `TransitionMode` | 管的是轴组，不是单轴的停止语义 |
| `motion_check.py` | 运动指令的写法与错误码 | 不判「停完能不能接着走」 |

改动前 `grep` 确认：`暂停指令`、`MC_PhasingRelative` 在包里**零命中**；
`超驰` 只在 `g2-probe.md` 里出现（探针那一路）；`可缓冲` 只在
`g2-group-blend.md` 里出现（轴组那一层）。

官方两页（西门子下载中心，2026-11-11）：

| 页 | 编号 | 内容 |
|---|---|---|
| S7-200 SMART G2 基本指令-MC_Stop | materialaggregation_5638 | 停止指令、Stopping 锁、扭矩模式不生效、超驰 |
| S7-200 SMART G2 基本指令-MC_Halt | materialaggregation_5637 | 暂停指令、StandStill、Jerk 与版本、缓冲与中止 |
| S7-200 SMART G2 运动控制常见问题 | materialaggregation_5487 | RT 组态的伺服不支持运动控制指令（`ST5` 的依据） |

> 本页的判据有可执行版本：`python scripts/g2_stop_check.py check 停止表.csv`（先跑 `map` / `demo` 看它判什么、样本表头长什么样）。
> 官方依据：本页条文对应的官方原文逐条摘录在 `scripts/g2_stop_check.py` 头部（含页号），本页不重复登记——要看原话就去那个文件里找 `「…」`。
> 参数、退出码与样本表头见 `references/tool-catalog.md`。

## 一、两条指令都能停，但停完不一样

两页的第一句几乎一样——「命令轴按照设置的减速度减速停止」。差别全在**停完
之后**：

| 项 | `MC_Stop` | `MC_Halt` |
|---|---|---|
| 官方叫法 | 停止指令 | 暂停指令 |
| 用途 | 「用于运动轴的停止」 | 「用于运动轴的**临时性**停止」 |
| 途中状态 | **Stopping**（锁定） | 断续运动状态 |
| 停稳状态 | `Done` 且 `Execute` 为 FALSE 才到 **StandStill** | 速度为零即 **StandStill** |
| 减速中能否被缓冲 | **不能**（可缓冲列表是空的） | **能**（五条指令） |
| 能中止谁 | 十条（含 `MC_Home`） | 十条（**不含** `MC_Home`） |

一句话记法：**要「停住并锁死」用 Stop，要「停下来还能接着走」用 Halt**。

## 二、MC_Stop：Stopping 是锁

> 「该指令适用于 IRT 轴、PTO 轴和虚轴，用于命令受控停止运动，并将轴切换到
> Stopping 状态。它会中断任何正在进行的运动 FB 执行。当轴处于 Stopping 状态
> 时，除 MC_ImmediateStop 外，其他任何运动功能块均无法对该轴进行运动操作。」

「停了就再也走不了」就是这句——**Stopping 期间谁都不许动这根轴**。解锁的办法
只有两个：把 `Execute` 落回 FALSE（`Done` 已置位后）让它进 StandStill，或者
上 `MC_ImmediateStop`。

> 「在 Execute 仍为 TRUE 或速度尚未归零期间，轴将保持在 Stopping 状态。当
> Done 已置为 TRUE 且 Execute 为 FALSE 时，轴将切换至 Standstill 状态。」

所以 `MC_Stop` 的 `Execute` 是**电平语义**，不是脉冲：给一个脉冲，`Done` 起来
后轴就回 StandStill 了，锁不住。`ST3` 抓这一条。

「速度为零」对 IRT 轴有个前提：

> 「一旦轴速度达到零（对于 IRT 轴，满足用户设定的停止判定条件即视为速度为零），
> Done 输出将立即置为 TRUE。」

那个「停止判定条件」在组态里，本包不推算。

还有一条只在 `MC_Stop` 页上：

> 「对于扭矩控制模式（MC_TorqueControl Mode 1），MC_STOP 不生效」

**不生效、不报错**——扭矩模式下按停止没反应，先怀疑这一条（`ST4`）。

## 三、MC_Halt：临时性停止

> 「无论轴在连续运动状态、断续运动状态还是同步运动状态，执行 MC_Halt 都会将
> 轴转换为断续运动状态，直到轴速度为零，轴状态转换为保持静止（StandStill）
> 状态。」

两个要点：

1. **它先把轴变成「断续运动」**——所以同步运动（齿轮/凸轮）被 Halt 之后，同步
   关系也一并断了，不会自己接回去；
2. **停稳就是 StandStill**，没有 Stopping 那一段锁，所以停完可以直接再走。

参数只有两个：

| 参数 | 含义 |
|---|---|
| 减速度 | 「减速度值」 |
| 加加速度 | 「> 0.0：S 形速度曲线；= 0：梯形速度曲线」 |

## 四、三张超驰表，而且不对称

这是这一版最有用的部分。官方给了三张表，它们**不是镜像**：

**`MC_Stop` 能被谁中止**：

> 「可以中止 MC_Stop 指令的运动控制指令：MC_Power、MC_ImmediateStop」

只有两条。注意 `MC_Power` 在里面——所以「使能一断轴就松了」是有官方依据的，
不是错觉。

**新的 `MC_Stop` 能中止谁**（十条）：

```
MC_Home、MC_Halt、MC_MoveAbsolute、MC_MoveRelative、MC_MoveVelocity、
MC_MoveJog、MC_CamIn、MC_GearIn、MC_CamOut、MC_GearOut
```

**新的 `MC_Halt` 能中止谁**（十条）：

```
MC_Halt、MC_MoveAbsolute、MC_MoveRelative、MC_MoveVelocity、MC_MoveJog、
MC_CamIn、MC_GearIn、MC_GearOut、MC_CamOut、MC_PhasingRelative
```

两张表放一起看，差别只有两处，但都很要命：

| | `MC_Stop` | `MC_Halt` |
|---|---|---|
| `MC_Home` | **在** | **不在** |
| `MC_PhasingRelative` | 不在 | **在** |

所以「按了暂停，回零还在跑」不是故障——**`MC_Halt` 停不了 `MC_Home`**，
要停回零得用 `MC_Stop`（`ST7`）。反过来，`MC_Halt` 能中止
`MC_PhasingRelative`（相位偏移），`MC_Stop` 的列表里没有它。

**`MC_Halt` 减速过程中能被谁缓冲**（五条）：

```
MC_MoveAbsolute、MC_MoveRelative、MC_MoveVelocity、MC_CamIn、MC_GearIn
```

「缓冲」和「中止」是两件事：缓冲是**接上继续**，中止是**换掉**。所以
「减速中来了新目标」这一档只有 Halt 走得通，`MC_Stop` 的可缓冲列表是空的
（`ST2`）。

## 五、两个「白填」

### 1. Jerk 与固件

> 「参数『Jerk』在固件版本 V3.0.1 及之前的版本中无效。」

填了 `Jerk > 0` 想要 S 形曲线，在 V3.0.1 及之前的机器上出来是**梯形**，
不报错、不提示。`ST8` 抓这个，判据是「`Jerk > 0` 且固件 ≤ V3.0.1」。

注意官方这句话**只写在 `MC_Halt` 那页**。`MC_Stop` 那页通篇没提 `Jerk` 与
版本的对应关系，所以「`MC_Stop` 填了 `Jerk` 且固件很老」这一档本包**落盲区**，
不外推。

### 2. 扭矩模式下 Stop 不生效

见第二节。这条也在 `MC_Stop` 那页，不在 `MC_Halt` 那页——所以本包只判
「扭矩模式 + `MC_Stop`」，`MC_Halt` 在扭矩模式下能不能停**官方没写、不判**。

## 六、适用面：哪条指令对哪个轴

> 「该指令适用于 IRT 轴、PTO 轴和虚轴」（`MC_Stop` 页）

三种轴。两种填进去就错：

- **轴组**不是单轴，停轴组用 `MC_GroupStop`，归 `g2_group_blend_check.py`；
- **RT 组态的伺服**：官方 FAQ 写得很直接——「如果伺服组态在 RT 网络则不支持
  使用运动控制指令，可以参考 V90 通过 epos 方式控制」。这不是换条指令能解决的，
  是组态路线错了。

两条都归 `ST5`。

## 七、ST 系列 10 条

| 码 | 严重度 | 判什么 |
|---|---|---|
| ST0 | ERROR | 认不出与填错（指令、固件版本、轴类型、数字、状态、结论） |
| ST1 | ERROR | 指令名认得出但不是停止指令（拿运动指令当停止用） |
| ST2 | ERROR | 用 `MC_Stop` 却期望减速中能接新指令（Stop 不可缓冲） |
| ST3 | ERROR | 把 `MC_Stop` 当脉冲用（不复位 `Execute` 就想再启动 / 一个脉冲想锁住） |
| ST4 | ERROR | 扭矩模式（Mode 1）下用 `MC_Stop` 期望停住（不生效） |
| ST5 | ERROR | 轴类型不适用（RT 组态的伺服 / 轴组不是单轴） |
| ST6 | WARN | 减速度没填或不大于 0 |
| ST7 | WARN | 要中止的对象不在该指令的可中止列表里 |
| ST8 | WARN | `Jerk > 0` 但固件是 V3.0.1 及之前（无效，出来是梯形） |
| ST9 | WARN | 期望的停止后状态与官方不符（Stopping 是过渡态 / 停止不改使能） |

## 八、判定先后

```
ST0 → ST1 → ST5 → ST4 → ST3 → ST2 → ST9 → ST7 → ST8 → ST6
```

不是码号顺序，理由三条：

1. **`ST5` 与 `ST4` 必须排在 `ST3`、`ST2` 之前**——轴类型不对或扭矩模式下
   `MC_Stop` 根本不生效，这时候再谈「电平语义」「能不能缓冲」都是错的前提；
2. **`ST3` 排在 `ST2` 之前**——「停了就再也走不了」比「减速中接不上新指令」
   更要紧，前者是锁死，后者只是接不上；
3. **`ST7` 排在 `ST8` 之前**——中止对象选错是功能性错误，Jerk 白填只是效果
   打折。

一行只报第一处。

## 九、本包不判什么

- **减速度与 Jerk 的推荐值**。官方这两页只给含义，不给数值；
- **单位**。两页都没写单位，本包只判正负与零，不做换算；
- **「停止判定条件」该设多少**。IRT 轴那个判定条件是组态里配的，本包只接受
  填进来的结果；
- **轴实际停没停稳、停了几毫秒**。离线看不到，要在线看 `Done` 与轴状态；
- **`MC_ImmediateStop`**。它只在两条指令的超驰列表里出现过名字，**没有独立
  页面**，本包不判它的参数与状态；
- **`MC_GroupStop`**。归 `g2_group_blend_check.py`；
- **指令重启**（Busy 期间再给沿）。归 `g2_restart_check.py`；
- **探针的 `MC_AbortTrigger`**。归 `g2_probe_check.py`；
- **`MC_Stop` 的 Jerk 与固件版本的关系**。官方 `MC_Stop` 页没写，落盲区。

## 十、口径（本包的，不是官方的）

- 每条判据的依据分三档：**official**（官方原文）、**inferred**（本包从官方
  原文推的判据）、**tool**（本包自己的表结构约定）：

  | 码 | 依据 |
  |---|---|
  | ST0 | tool（列与取值约定） |
  | ST1 | tool（只判两条指令这个范围约定） |
  | ST2 | official（Stop 的可缓冲列表是空的，Halt 有五条） |
  | ST3 | official（「Execute 仍为 TRUE……才保持 Stopping」+ Stopping 期间不许动） |
  | ST4 | official（「MC_STOP 不生效」） |
  | ST5 | official（适用三种轴 + RT 组态不支持运动控制指令） |
  | ST6 | inferred（官方只说「按照设置的减速度减速停止」，没说 0 会怎样） |
  | ST7 | official（两张可中止列表原文） |
  | ST8 | official（「V3.0.1 及之前的版本中无效」） |
  | ST9 | official（停稳是 StandStill；Disabled 只能由 `MC_Power` 得到） |

- **「期望减速中可接新指令」「期望停止后直接再启动」留空 = 没这个期望**，
  不判也不落盲区；只有填「是」才进判据。这两列问的是意图，不是配置值；
- `ST6` 用「不大于 0」而不是「小于 0」：填 0 等于没设减速；
- `ST8` 的判据是「≤ V3.0.1」，官方原话是「V3.0.1 及之前」；
- 退出码 `0` 干净 / `1` 有 ERROR 或 WARN / `2` 没查出问题但有盲区
  （**不是通过**）/ `3` 输入错。
