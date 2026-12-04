# G2 轴组过渡模式：BufferMode × TransitionMode

> 适用范围：S7-200 SMART G2，**固件 V3.3 起**（轴组是 V3.3 才有的功能）
> 官方依据：materialaggregation_5651 / 5652 / 5653（均 2026-10-28）
> 工具：`scripts/g2_group_blend_check.py`（`map` / `combo` / `demo` / `check`）

## 一、为什么单做这一篇

包内管 G2 运动的工具有三个，各管一层：

| 工具 | 管什么 |
|---|---|
| `g2_motion_combo_check.py` | 轴的类型、网络角色、报文号、五条「不支持」 |
| `g2_motion_res_check.py` | 轴数、物理可动轴、编码器轴、IRT 周期百分比 |
| `motion_check.py` | 脉冲轴与向导轴的点位、限位、回零 |

**这三个都不管「两条插补指令怎么接」**。而轴组真正难的地方恰好在这里：
直线与圆弧连着走，中间要不要停、要不要压过拐点、压的时候用多快的速度，
由 `BufferMode`、`TransitionMode`、`TransitionParam` 三个管脚共同决定。
官方给了一张 3 × 4 的矩阵，**其中四格写着「报错」**——填错了指令根本不执行，
而软件里不会有任何提示。

## 二、三个管脚各管什么

官方原话：

- **BufferMode**（5653）：「用于控制当多个运动指令先后下发时，它们之间如何衔接与过渡」
  —— FB1 正在跑，又触发了 FB2，是「打断当前指令立刻执行」还是「排队等 FB1 完成」；
- **TransitionMode**（5652）：「是直线、圆弧插补指令的一个输入引脚，用来指定前一个
  动作和本次动作的轨迹如何连接」；
- **TransitionParam**（5651）：「用于设置减速及折返过程所采用的轴组最大加/减速度
  百分比，从而间接影响过程持续时间」，**有效范围 1～100**，数值越大过渡过程越短。

一句话：**BufferMode 管「什么时候开始」，TransitionMode 管「在哪儿接上」，
TransitionParam 管「接得多猛」。**

## 三、BufferMode 的四个值（五种写法）

| 值 | 名称 | 官方说明 |
|---|---|---|
| 0 | Aborting | 「打断当前运动。新指令会立即打断当前正在执行的指令」 |
| 1 | Buffered | 「新指令进入缓冲区等待。当前指令 FB1 正常执行直到完成，随后无缝切换到指令 FB2」 |
| 2 | BlendingLow | 压过过渡点，取两者中较低的速度 |
| 5 | BlendingHigh | 压过过渡点，取两者中较高的速度 |
| 10 | BlendingHigh | 同上，另一个编号 |

**BlendingHigh 的编号官方两页不一致**：

- 5651 的矩阵列头写的是 **5**；
- 5653 的正文写的是 **10**。

本包两个都认，不替官方裁决；同一张表里两种写法混用会出一条 WARN（GB9），
不是错，只是不好读。

还有一条容易漏的脚注（5653）：「由于单轴最大速度的限制，在管脚上指定的目标速度
可能会被系统调整。因此，**BlendingLow 和 BlendingHigh 比较的是经过调整后的
FB1 和 FB2 的目标速度**」。所以「我填了 100，它却按 80 过渡」不一定是错。

## 四、TransitionMode 的三个值

| 值 | 名称 | 官方说明 |
|---|---|---|
| 0 | TMNone | 「前一段运动可以带着速度通过终点，并以该速度启动当前运动，无需降速到 0」 |
| 1 | TMStartVelocity | 「一种基于速度的轨迹叠加模式。与 TMNone 模式不同，TMStartVelocity 不会产生轴速度（数值或方向）的阶跃」 |
| 10 | TMResetAbort | 「复位打断模式，通过 TransitionParam 调整打断后前一运动的减速及折返时长」 |

注意 **TransitionMode = 10 与 BufferMode = 10（BlendingHigh）是两个不同管脚上的
同一个数字**，不冲突，但抄表时容易串行。

## 五、3 × 4 的组合矩阵

官方 5651 原表（行是 TransitionMode、列是 BufferMode）：

| TransitionMode | Aborting (0) | Buffered (1) | BlendingLow (2) | BlendingHigh (5 / 10) |
|---|---|---|---|---|
| TMNone (0) | 减速停止后重新规划 | 缓存，前序完成后执行 | 低/高速度压过过渡点 | 低/高速度压过过渡点 |
| TMStartVelocity (1) | **报错** | 缓存 | 速度叠加 | 速度叠加 |
| TMResetAbort (10) | 折返叠加打断 | 缓存 | **报错** | **报错** |

三条读法：

1. **Buffered 对三种 TransitionMode 都合法**——它是「排队」，与「怎么接」无关，
   所以是最安全的一列；
2. **TMStartVelocity 不能配 Aborting**——速度叠加要求前一段还在跑，
   Aborting 把它当场打断，没有可叠加的对象；
3. **TMResetAbort 不能配 Blending**——折返要求先减速、再反向退回被打断的位置，
   Blending 要求不停车直接压过去，两者对同一段轨迹的要求相反。

后两条的**原因**是本包的解释（官方只写「报错」两个字，不给原因也不给错误码）。

## 六、TransitionParam 什么时候有用

| 配合的模式 | 作用 | 范围 |
|---|---|---|
| TMResetAbort (10) | 减速与折返所用的轴组最大加/减速度百分比 | **1~100**（官方明写） |
| TMStartVelocity (1) | 「当第一段速度满足 TransitionParam 指定条件时」开始叠加 | 官方**没写范围** |
| TMNone (0) | 没有作用对象 | 填了也白填（GB6，WARN） |

所以工具只判 TMResetAbort 下的 1~100；TMStartVelocity 下不判范围（落边界），
TMNone 下给一条 WARN。

## 七、哪四条指令才有这两个管脚

官方 5653 的表格（「是否可以指定为缓冲模式」/「是否可后接缓冲命令」/
「激活下一个缓冲指令的相关信号」）：

| 指令 | 可否指定缓冲 | 可否后接缓冲命令 | 激活下一条的信号 |
|---|---|---|---|
| MC_GroupEnable | NO | NO | — |
| MC_GroupDisable | NO | NO | — |
| MC_GroupReset | NO | NO | — |
| MC_GroupStop | NO | NO | — |
| MC_MoveLinearAbsolute | YES | YES | Done |
| MC_MoveLinearRelative | YES | YES | Done |
| MC_MoveCircularAbsolute | YES | YES | Done |
| MC_MoveCircularRelative | YES | YES | Done |

于是两条可判的规则：

- **四条 Group\* 指令填 BufferMode 就是错的**（GB2）；
- **四条 Group\* 指令填 TransitionMode 也是错的**（GB3），因为官方列的
  TransitionMode 支持指令只有那四条插补指令；
- **GroupStop 后面紧跟一条 Buffered 也是错的**（GB8），因为它的
  「是否可后接缓冲命令」是 NO——「急停之后还想接着排队走」这个写法不成立。

## 八、缓冲深度是 8

官方 5653 一句：「S7-200 SMART G2 CPU 每个轴组最多可缓冲 8 条指令。」

超过 8 条会怎样，**官方没写**。本包按「配不下」算（GB7），并在文案里明说
「超出的怎么办官方没写」——不编「会被丢掉」这种后果。

工具按 `(轴组, 批次)` 分组统计 Buffered 条数。**批次列是给用户的**：
如果那 9 条不是同一时刻下发、而是等上一条 Done 之后再触发，就不受这个上限约束，
把它们分到不同批次即可。

## 九、版本门槛：V3.3

轴组（笛卡尔坐标系 + 直线/圆弧插补）在官方兼容矩阵里是 **G2 V3.3** 才有的功能，
V3.2 及以下没有这一项。

所以「V3.2 上配 BufferMode」不是「配错了」，而是**这个管脚不存在**（GB1）。
这一条排在所有规则之前判——版本不对，后面讨论组合没有意义。

## 十、GB 系列 10 条

| 码 | 级别 | 判什么 |
|---|---|---|
| GB0 | ERROR | 行认不出（指令、BufferMode、TransitionMode 或数值认不出） |
| GB1 | ERROR | 固件不到 V3.3，没有轴组 |
| GB2 | ERROR | 这条指令不支持 BufferMode |
| GB3 | ERROR | TransitionMode 只对四条插补指令有效 |
| GB4 | ERROR | BufferMode 与 TransitionMode 的组合官方写「报错」 |
| GB5 | ERROR | TransitionParam 超出 1~100 |
| GB6 | WARN | TMNone 下 TransitionParam 不起作用 |
| GB7 | ERROR | 同一批下发的缓冲指令超过 8 条 |
| GB8 | ERROR | 上一条是 GroupStop，后面不能接缓冲命令 |
| GB9 | WARN | BlendingHigh 在同一张表里混用了 5 与 10 |

判定顺序（一行只报第一处堵点）：版本墙 → 指令不支持 BufferMode →
非插补指令填了 TransitionMode → 组合不合法 → TransitionParam 范围 →
TMNone 白填。跨行规则（GB7 / GB8 / GB9）在逐行判完之后单独跑一轮。

## 十一、官方两处不一致，本包不裁决

1. **BlendingHigh 的编号**：5651 列头写 5、5653 正文写 10；
2. **BlendingLow 与 BlendingHigh 到底有没有区别**：
   5651 的脚注写「BufferMode 参数配置为 BlendingHigh 或 BlendingLow 时，
   系统行为没有区别」，而 5653 说一个取较低速度、一个取较高速度；
   并且 5653 的 BlendingHigh 那一格前半句也写着「采用两个指令中较低的运行速度」，
   与后半句「以两者中较高的速度过渡」自相矛盾。

所以本包**只判「组合成不成立」，不判这两个值的实际速度行为**。要判也行，
但得先拿到一份能自圆其说的官方原文——现在这两页做不到。

## 十二、本包不判什么

- 轨迹算得对不对：插补点位、速度、加减速度、拐角误差，一概不算；
- 缓冲队列的推进：靠前一条指令的 `Done`，是运行时行为，静态表里看不出来；
- 轴组本身的合法性：IRT 轴不得进轴组、单组最多 3 轴、最多 2 组，
  归 `g2_motion_combo_check.py` 与 `g2_motion_res_check.py`；
- 轴的类型与网络角色、报文号：归 `g2_motion_combo_check.py`；
- 脉冲轴与向导轴的点位：归 `motion_check.py`；
- 错误码：官方只写「报错」，本包也不编。

## 十三、来源分级与工具分工

| 内容 | 来源 | 级别 |
|---|---|---|
| 三个管脚的定义、TransitionParam 1~100、数值越大过渡越短 | 5651 / 5652 | official |
| 3 × 4 矩阵与四格「报错」 | 5651 | official |
| BufferMode 四个值、8 条缓冲上限、八条指令的 YES/NO 表 | 5653 | official |
| BlendingLow/High 比较的是「调整后」的目标速度 | 5653 脚注 | official |
| 轴组 V3.3 起 | 兼容矩阵 5149 + `references/version-matrix.md` | official |
| 「TMStartVelocity 为什么不能配 Aborting」等两条原因 | 本包解释 | inferred |
| BlendingHigh 两个编号都认 | 本包口径（两页冲突，不裁决） | inferred |
| 超过 8 条「按配不下算」 | 本包口径（官方没写后果） | inferred |

分工：本工具只管「管脚组合」，与
`g2_motion_combo_check.py`（轴类型与五条不支持）、
`g2_motion_res_check.py`（资源预算）、
`motion_check.py`（脉冲轴点位）四者互不重叠。
