# 系统符号（SM 区）速查表

**这张表是离线从工程文件里抽出来的，不是抄手册。** 每份 `.smart` / `.smartV3` 都内置一份完整的
系统符号表，带地址、名称、类型和中文说明；把三份合并（去重）就得到这张 448 行的全表。

## 目录

- 来源与校验（2026-11-27，本机 149 个工程）
- 怎么用
- 边界（务必先说清）
- 全表（448 条，按地址排序）

---

## 来源与校验（2026-11-27，本机 149 个工程）

| 版本 | 系统符号条数 | 证据 |
|---|---|---|
| V2（`SH3\0`，如 V2.8） | **279** | 147 个工程里**逐条一致**（147/147 同一份内置表，无一处差异） |
| V3 G1（如 ST40 / V03.00.01） | **389** | 本机唯一 G1 工程 |
| V3 G2（如 ST32 / V03.02.00） | **448** | 本机唯一 G2 工程 |

三者是**包含关系**，不是三个平行版本：

```
V2（279）  ⊂  V3 G1（389）  ⊂  V3 G2（448）
         +110            +59
```

实测"只在旧版、不在新版"的条目数**都是 0**——也就是说新版只增不减。
这解释了常见困惑：**手册里有的 SM 位，旧 CPU 可能根本不认**。

其他校验结果：全部 41850 行（149 工程 × 各自条数）**无空名称、无空说明、无同址两名**；
地址上限都是 `SMW98`，但新版在中间插了很多位（`SM2000.x`、`SM361.x`、`SMB2030+` 等）。

## 怎么用

```bash
# 查某个工程自己的系统符号表（按名字/说明/地址搜）
python scripts/sys_symbols.py show "工程.smart" --grep 时钟
python scripts/sys_symbols.py show "工程.smart" --grep HSC0
python scripts/sys_symbols.py show "工程.smart" --area SM --grep 中断

# 比两个工程（通常是旧 CPU 工程 vs 新 CPU 工程），看新版本多了哪些位
python scripts/sys_symbols.py diff 旧工程.smart 新工程.smartV3
```

本表的 `引入` 列写的是**这条最早出现在哪个版本**：`V2（V2.8）` 表示老 CPU 就有；
`V3 G1（V3.0）` 表示 V3.0 起才有；`V3 G2（V3.2）` 表示只有 G2 才有。

## 边界（务必先说清）

- 名称与说明取自**软件内置的系统符号表**，**没有逐条与官方系统手册正文核对**。
  涉及安全、硬件接线、容量上限的结论，仍以对应订货号的官方手册为准。
- 说明文字以 **V2 那份为基准**；V3 对其中 **56 条**做过措辞与标点更新（如句末 `.` → `。`），
  要看差异用 `sys_symbols.py diff`，本表不重复列两版文字。
- 不同 CPU 型号 / 固件可能自带不同的系统符号表（本机 V3 两例就差了 59 条）。
  报"某地址能不能用"时，先确认对方是哪个订货号与固件。
- 这是**符号表**，不是寄存器手册：它告诉你"SM0.4 是 60 秒时钟脉冲"，不告诉你该位的
  电气特性、刷新时机与副作用。

---

## 全表（448 条，按地址排序）

| 地址 | 名称 | 类型 | 说明 | 引入 |
|---|---|---|---|---|
| SM0.0 | Always_On | BOOL | 始终接通 | V2（V2.8） |
| SM0.1 | First_Scan_On | BOOL | 仅在第一个扫描周期时接通 | V2（V2.8） |
| SM0.2 | Retentive_Lost | BOOL | 在保持性数据丢失时开启一个周期 | V2（V2.8） |
| SM0.3 | RUN_Power_Up | BOOL | 从上电进入 RUN 模式时，接通一个扫描周期 | V2（V2.8） |
| SM0.4 | Clock_60s | BOOL | 针对 1 分钟的周期时间，时钟脉冲接通 30 s，断开 30 s. | V2（V2.8） |
| SM0.5 | Clock_1s | BOOL | 针对 1 s 的周期时间，时钟脉冲接通 0.5 s，断开 0.5 s. | V2（V2.8） |
| SM0.6 | Clock_Scan | BOOL | 扫描周期时钟，一个周期接通，下一个周期断开 | V2（V2.8） |
| SM0.7 | RTC_Lost | BOOL | 如果系统时间在上电时丢失，则该位将接通一个扫描周期 | V2（V2.8） |
| SM1.0 | Result_0 | BOOL | 特定指令的运算结果 = 0 时，置位为 1 | V2（V2.8） |
| SM1.1 | Overflow_Illegal | BOOL | 特定指令执行结果溢出或数值非法时，置位为 1 | V2（V2.8） |
| SM1.2 | Neg_Result | BOOL | 当数学运算产生负数结果时，置位为 1 | V2（V2.8） |
| SM1.3 | Divide_By_0 | BOOL | 尝试除以零时，置位为 1 | V2（V2.8） |
| SM1.4 | Table_Overflow | BOOL | 当填表指令尝试过度填充表格时，置位为 1 | V2（V2.8） |
| SM1.5 | Table_Empty | BOOL | 在 LIFO 或 FIFO 指令尝试从空表读取时，置位为1 | V2（V2.8） |
| SM1.6 | Not_BCD | BOOL | 尝试将非 BCD 数值转换为二进制数值时，置位为 1 | V2（V2.8） |
| SM1.7 | Not_Hex | BOOL | 当 ASCII 数值无法被转换为有效十六进制数值时，置位为 1 | V2（V2.8） |
| SMB2 | Receive_Char | BYTE | 包含在自由端口通信过程中从端口 0 或端口 1 接收的各字符 | V2（V2.8） |
| SM3.0 | Parity_Err | BOOL | 当端口 0 或端口 1 接收到的字符中有奇偶校验错误时，针对端口 0 或端口 1 进行置位 | V2（V2.8） |
| SM4.0 | Comm_Int_Ovr | BOOL | 如果通信中断队列溢出（仅限中断例程），则置位为 1 | V2（V2.8） |
| SM4.1 | Input_Int_Ovr | BOOL | 如果输入中断队列溢出（仅限中断例程），则置位为 1 | V2（V2.8） |
| SM4.2 | Timed_Int_Ovr | BOOL | 如果定时中断队列溢出（仅限中断例程），则置位为 1 | V2（V2.8） |
| SM4.3 | RUN_Err | BOOL | 当检测到运行编程错误时置位为 1 | V2（V2.8） |
| SM4.4 | Int_Enable | BOOL | 指示全局中断启用状态：1 = 已启用中断 | V2（V2.8） |
| SM4.5 | Xmit0_Idle | BOOL | 当发送器空闲时置位为 1（端口 0） | V2（V2.8） |
| SM4.6 | Xmit1_Idle | BOOL | 当发送器空闲时置位为 1（端口 1） | V2（V2.8） |
| SM4.7 | Force_On | BOOL | 值被强制时置位为 1:1 = 强制值，0 = 未强制值 | V2（V2.8） |
| SM5.0 | IO_Err | BOOL | 存在任何 I/O 错误时置位为 1 | V2（V2.8） |
| SM5.1 | Too_Many_D_IO | BOOL | 如果过多的数字量 I/O 点连接到 I/O 总线，置位为 1 | V2（V2.8） |
| SM5.2 | Too_Many_A_IO | BOOL | 如果过多的模拟量 I/O 点连接到 I/O 总线，置位为 1 | V2（V2.8） |
| SMB6 | CPU_ID | BYTE | 识别 CPU 型号 | V2（V2.8） |
| SMB7 | CPU_IO | BYTE | 识别 I/O 类型 | V2（V2.8） |
| SMB8 | EM0_ID | BYTE | 模块 0 ID 寄存器 | V2（V2.8） |
| SMB9 | EM0_Err | BYTE | 模块 0 错误寄存器 | V2（V2.8） |
| SMB10 | EM1_ID | BYTE | 模块 1 ID 寄存器 | V2（V2.8） |
| SMB11 | EM1_Err | BYTE | 模块 1 错误寄存器 | V2（V2.8） |
| SMB12 | EM2_ID | BYTE | 模块 2 ID 寄存器 | V2（V2.8） |
| SMB13 | EM2_Err | BYTE | 模块 2 错误寄存器 | V2（V2.8） |
| SMB14 | EM3_ID | BYTE | 模块 3 ID 寄存器 | V2（V2.8） |
| SMB15 | EM3_Err | BYTE | 模块 3 错误寄存器 | V2（V2.8） |
| SMB16 | EM4_ID | BYTE | 模块 4 ID 寄存器 | V2（V2.8） |
| SMB17 | EM4_Err | BYTE | 模块 4 错误寄存器 | V2（V2.8） |
| SMB18 | EM5_ID | BYTE | 模块 5 ID 寄存器 | V2（V2.8） |
| SMB19 | EM5_Err | BYTE | 模块 5 错误寄存器 | V2（V2.8） |
| SM20.0 | Xmit2_Idle | BOOL | 当发送器空闲时置位为 1（端口 2） | V3 G2（V3.2） |
| SMW22 | Last_Scan | WORD | 最后一次扫描循环的扫描时间 | V2（V2.8） |
| SMW24 | Minimum_Scan | WORD | 自从进入 RUN 模式起记录的最小扫描时间 | V2（V2.8） |
| SMW26 | Maximum_Scan | WORD | 自从进入 RUN 模式起记录的最大扫描时间 | V2（V2.8） |
| SMB28 | SB_ID | BYTE | 信号板 ID | V2（V2.8） |
| SMB29 | SB_Err | BYTE | 信号板错误 | V2（V2.8） |
| SM30.0 | P0_Config_0 | BOOL | 为端口 0 选择自由口或系统协议 | V2（V2.8） |
| SMB30 | P0_Config | BYTE | 组态端口 0 通信：奇偶校验、每个字符的数据位数、波特率和协议 | V2（V2.8） |
| SM31.0 | P2_Config_0 | BOOL | 为端口 2 选择自由口或系统协议 | V3 G1（V3.0） |
| SMB31 | P2_Config | BYTE | 组态端口 2 通信：奇偶校验、每个字符的数据位数、波特率和协议 | V3 G1（V3.0） |
| SMB32 | SB1_ID | BYTE | 信号板 1 ID | V3 G1（V3.0） |
| SMB33 | SB1_Err | BYTE | 信号板 1 错误 | V3 G1（V3.0） |
| SMB34 | Time_0_Intrvl | BYTE | 指定中断 0 的时间间隔（从 1 到 255，以 1 毫秒递增）。 | V2（V2.8） |
| SMB35 | Time_1_Intrvl | BYTE | 指定中断 1 的时间间隔（从 1 到 255，以 1 毫秒递增）。 | V2（V2.8） |
| SMB36 | HSC0_Status | BYTE | HSC0 计数器状态 | V2（V2.8） |
| SM36.5 | HSC0_Status_5 | BOOL | HSC0 当前计数方向状态：1 = 加计数 | V2（V2.8） |
| SM36.6 | HSC0_Status_6 | BOOL | HSC0 当前值等于预设值状态：1 = 等于 | V2（V2.8） |
| SM36.7 | HSC0_Status_7 | BOOL | HSC0 当前值大于预设值状态：1 = 大于 | V2（V2.8） |
| SM37.0 | HSC0_Reset_Level | BOOL | HSC0 计数器复位的有效电平控制：0 = 高电平有效；1 = 低电平有效 | V2（V2.8） |
| SMB37 | HSC0_Ctrl | BYTE | 组态和控制 HSC0 | V2（V2.8） |
| SM37.2 | HSC0_Rate | BOOL | HSC0 计数速率选择器：0 = 4x（4 倍速）；1 = 1x | V2（V2.8） |
| SM37.3 | HSC0_Dir | BOOL | HSC0 计数方向控制：0 = 减计数；1 = 加计数 | V2（V2.8） |
| SM37.4 | HSC0_Dir_Update | BOOL | HSC0 更新计数方向：0 = 不更新；1 = 更新方向 | V2（V2.8） |
| SM37.5 | HSC0_PV_Update | BOOL | HSC0 更新预设值：0 = 不更新；1 = 更新预设值 | V2（V2.8） |
| SM37.6 | HSC0_CV_Update | BOOL | HSC0 更新当前值：0 = 不更新；1 = 更新当前值 | V2（V2.8） |
| SM37.7 | HSC0_Enable | BOOL | HSC0 启用：0 = 禁用；1 = 启用 | V2（V2.8） |
| SMD38 | HSC0_CV | DWORD | HSC0 新当前值 | V2（V2.8） |
| SMD42 | HSC0_PV | DWORD | HSC0 新预设值 | V2（V2.8） |
| SMB46 | HSC1_Status | BYTE | HSC1 计数器状态 | V2（V2.8） |
| SM46.5 | HSC1_Status_5 | BOOL | HSC1 当前计数方向状态：1 = 加计数 | V2（V2.8） |
| SM46.6 | HSC1_Status_6 | BOOL | HSC1 当前值等于预设值状态：1 = 等于 | V2（V2.8） |
| SM46.7 | HSC1_Status_7 | BOOL | HSC1 当前值大于预设值状态：1 = 大于 | V2（V2.8） |
| SM47.0 | HSC1_Reset_Level | BOOL | HSC1 计数器复位的有效电平控制：0 = 高电平有效；1 = 低电平有效 | V3 G2（V3.2） |
| SMB47 | HSC1_Ctrl | BYTE | 组态和控制 HSC1 | V2（V2.8） |
| SM47.2 | HSC1_Rate | BOOL | HSC1 计数速率选择器：0 = 4x（4 倍速）；1 = 1x | V3 G2（V3.2） |
| SM47.3 | HSC1_Dir | BOOL | HSC1 计数方向控制：0 = 减计数；1 = 加计数 | V2（V2.8） |
| SM47.4 | HSC1_Dir_Update | BOOL | HSC1 更新计数方向：0 = 不更新；1 = 更新方向 | V2（V2.8） |
| SM47.5 | HSC1_PV_Update | BOOL | HSC1 更新预设值：0 = 不更新；1 = 更新预设值 | V2（V2.8） |
| SM47.6 | HSC1_CV_Update | BOOL | HSC1 更新当前值：0 = 不更新；1 = 更新当前值 | V2（V2.8） |
| SM47.7 | HSC1_Enable | BOOL | HSC1 使能：0 = 禁用；1 = 启用 | V2（V2.8） |
| SMD48 | HSC1_CV | DWORD | HSC1 新当前值 | V2（V2.8） |
| SMD52 | HSC1_PV | DWORD | HSC1 新预设值 | V2（V2.8） |
| SMB56 | HSC2_Status | BYTE | HSC2 计数器状态 | V2（V2.8） |
| SM56.5 | HSC2_Status_5 | BOOL | HSC2 当前计数方向状态：1 = 加计数 | V2（V2.8） |
| SM56.6 | HSC2_Status_6 | BOOL | HSC2 当前值等于预设值状态：1 = 等于 | V2（V2.8） |
| SM56.7 | HSC2_Status_7 | BOOL | HSC2 当前值大于预设值状态：1 = 大于 | V2（V2.8） |
| SM57.0 | HSC2_Reset_Level | BOOL | HSC2 计数器复位的有效电平控制：0 = 高电平有效；1 = 低电平有效 | V2（V2.8） |
| SMB57 | HSC2_Ctrl | BYTE | 组态和控制 HSC2 | V2（V2.8） |
| SM57.2 | HSC2_Rate | BOOL | HSC2 计数速率选择器：0 = 4x（4 倍速）：1 = 1x | V2（V2.8） |
| SM57.3 | HSC2_Dir | BOOL | HSC2 计数方向控制：0 = 减计数：1 = 加计数 | V2（V2.8） |
| SM57.4 | HSC2_Dir_Update | BOOL | HSC2 更新计数方向：0 = 不更新；1 = 更新方向 | V2（V2.8） |
| SM57.5 | HSC2_PV_Update | BOOL | HSC2 更新预设值：1 = 将新预设值写入 HSC2 预设值 | V2（V2.8） |
| SM57.6 | HSC2_CV_Update | BOOL | HSC2 更新当前值：0 = 不更新；1 = 更新当前值 | V2（V2.8） |
| SM57.7 | HSC2_Enable | BOOL | HSC2 使能：0 = 禁用；1 = 启用 | V2（V2.8） |
| SMD58 | HSC2_CV | DWORD | HSC2 新当前值 | V2（V2.8） |
| SMD62 | HSC2_PV | DWORD | HSC2 新预设值 | V2（V2.8） |
| SMB66 | PTO0_Status | BYTE | PTO0 状态 | V2（V2.8） |
| SM66.4 | PLS0_Abort_AE | BOOL | 由于添加错误终止 PTO0 包络：0 = 未终止；1 = 终止 | V2（V2.8） |
| SM66.5 | PLS0_Disable_UC | BOOL | PTO0 用户在 PTO 包络运行过程中手动将其禁用 ：0 = 未禁用；1 = 手动禁用 | V2（V2.8） |
| SM66.6 | PLS0_Ovr | BOOL | PTO0 管道上溢/下溢，管道为满时装载管道或传送空管道时：0 = 无溢出，1 = 管道上溢/下溢 | V2（V2.8） |
| SM66.7 | PLS0_Idle | BOOL | PTO0 空闲：0 = PTO 正在执行；1 = PTO 空闲 | V2（V2.8） |
| SM67.0 | PLS0_Cycle_Update | BOOL | PTO0/PWM0 更新周期或频率值：0 = 不更新；1 = 写入新周期/频率 | V2（V2.8） |
| SMB67 | PLS0_Ctrl | BYTE | 监视和控制 Q0.0 的 PTO0（脉冲串输出）和 PWM0（脉冲宽度调制） | V2（V2.8） |
| SM67.1 | PWM0_PW_Update | BOOL | PWM0 更新脉冲宽度值：0 = 不更新；1 = 写入新脉冲宽度 | V2（V2.8） |
| SM67.2 | PTO0_PC_Update | BOOL | PTO0 更新脉冲计数值：0 = 不更新；1 = 写入新脉冲计数 | V2（V2.8） |
| SM67.3 | PWM0_TimeBase | BOOL | PWM0 时基：0 = 1μs/刻度，1 = 1ms/刻度 | V2（V2.8） |
| SM67.5 | PTO0_Operation | BOOL | PTO0 选择单段/多段操作： 0 = 单段操作；1 = 多段操作 | V2（V2.8） |
| SM67.6 | PLS0_Select | BOOL | PTO0/PWM0 模式选择：0 = PWM；1 = PTO。 | V2（V2.8） |
| SM67.7 | PLS0_Enable | BOOL | PTO0/PWM0 使能：0 = 禁用；1 = 启用。 | V2（V2.8） |
| SMW68 | PLS0_Cycle | WORD | PWM0 周期值（2 到 65,535 个单位时基）；PTO0 频率值（1 到 65,535 Hz） | V2（V2.8） |
| SMW70 | PWM0_PW | WORD | PWM0 脉冲宽度值（0 到 65,535 个单位时基） | V2（V2.8） |
| SMD72 | PTO0_PC | DWORD | PTO0 脉冲计数值（1 到 2^32 - 1） | V2（V2.8） |
| SMB76 | PTO1_Status | BYTE | PTO1 状态 | V2（V2.8） |
| SM76.4 | PLS1_Abort_AE | BOOL | 由于添加错误终止 PTO1 包络：0 = 未终止；1 = 终止 | V2（V2.8） |
| SM76.5 | PLS1_Disable_UC | BOOL | PTO1 用户在 PTO 包络运行过程中手动将其禁用 ：0 = 未禁用；1 = 手动禁用 | V2（V2.8） |
| SM76.6 | PLS1_Ovr | BOOL | PTO1 管道上溢/下溢，管道为满时装载管道或传送空管道时：0 = 无溢出，1 = 管道上溢/下溢 | V2（V2.8） |
| SM76.7 | PLS1_Idle | BOOL | PTO1 空闲：0 = PTO 正在执行；1 = PTO 空闲。 | V2（V2.8） |
| SM77.0 | PLS1_Cycle_Update | BOOL | PTO1/PWM1 更新周期或频率值：0 = 不更新；1 = 写入新周期/频率 | V2（V2.8） |
| SMB77 | PLS1_Ctrl | BYTE | 监视和控制 Q0.1 的 PTO1（脉冲串输出）和 PWM1（脉冲宽度调制） | V2（V2.8） |
| SM77.1 | PWM1_PW_Update | BOOL | PWM1 更新脉冲宽度值：0 = 不更新；1 = 写入新脉冲宽度 | V2（V2.8） |
| SM77.2 | PTO1_PC_Update | BOOL | PTO1 更新脉冲计数值：0 = 不更新；1 = 写入新脉冲计数 | V2（V2.8） |
| SM77.3 | PWM1_TimeBase | BOOL | PWM1 时基：0 = 1μs/刻度，1 = 1ms/刻度 | V2（V2.8） |
| SM77.5 | PTO1_Operation | BOOL | PTO1 选择单段/多段操作： 0 = 单段操作；1 = 多段操作 | V2（V2.8） |
| SM77.6 | PLS1_Select | BOOL | PTO1/PWM1 模式选择：0 = PWM；1 = PTO。 | V2（V2.8） |
| SM77.7 | PLS1_Enable | BOOL | PTO1/PWM1 使能：0 = 禁用；1 = 启用。 | V2（V2.8） |
| SMW78 | PLS1_Cycle | WORD | PWM1 周期值（2 到 65,535 个单位时基）；PTO1 频率值（1 到 65,535 Hz） | V2（V2.8） |
| SMW80 | PWM1_PW | WORD | PWM1 脉冲宽度值（0 到 65,535 个单位时基） | V2（V2.8） |
| SMD82 | PTO1_PC | DWORD | PTO1 脉冲计数值（1 到 2^32 - 1） | V2（V2.8） |
| SM86.0 | P0_Stat_Rcv_0 | BOOL | 1 = 接收消息终止：奇偶校验错误 | V2（V2.8） |
| SMB86 | P0_Stat_Rcv | BYTE | 端口 0 接收消息状态 | V2（V2.8） |
| SM86.1 | P0_Stat_Rcv_1 | BOOL | 1 = 接收消息终止：达到最大字符计数 | V2（V2.8） |
| SM86.2 | P0_Stat_Rcv_2 | BOOL | 1 = 接收消息终止：定时器时间到 | V2（V2.8） |
| SM86.5 | P0_Stat_Rcv_5 | BOOL | 1 = 接收信息终止：收到结束字符 | V2（V2.8） |
| SM86.6 | P0_Stat_Rcv_6 | BOOL | 1 = 接收消息终止：输入参数错误或者缺少开始或结束条件 | V2（V2.8） |
| SM86.7 | P0_Stat_Rcv_7 | BOOL | 1 = 接收信息终止：用户禁用命令 | V2（V2.8） |
| SMB87 | P0_Ctrl_Rcv | BYTE | 接收消息控制 | V2（V2.8） |
| SM87.1 | P0_Ctrl_Rcv_1 | BOOL | 0 = 忽略断开条件；1 = 将断开条件用作消息检测的开始 | V2（V2.8） |
| SM87.2 | P0_Ctrl_Rcv_2 | BOOL | 0 = 忽略 SMW92，1 = 如果超出 SMW92 中的时间段，则终止接收 | V2（V2.8） |
| SM87.3 | P0_Ctrl_Rcv_3 | BOOL | 0 = 定时器是字符间定时器，1 = 定时器是消息定时器 | V2（V2.8） |
| SM87.4 | P0_Ctrl_Rcv_4 | BOOL | 0 = 忽略 SMW90，1 = 使用 SMW90 的值检测空闲条件 | V2（V2.8） |
| SM87.5 | P0_Ctrl_Rcv_5 | BOOL | 0 = 忽略 SMB89，1 = 使用 SMB89 的值检测消息结束 | V2（V2.8） |
| SM87.6 | P0_Ctrl_Rcv_6 | BOOL | 0 = 忽略 SMB88，1 = 使用 SMB88 的值检测消息开始 | V2（V2.8） |
| SM87.7 | P0_Ctrl_Rcv_7 | BOOL | 0 = 禁用接收消息功能，1 = 启用接收消息功能 | V2（V2.8） |
| SMB88 | P0_Start_Char | BYTE | 消息开始字符 | V2（V2.8） |
| SMB89 | P0_End_Char | BYTE | 消息结束字符 | V2（V2.8） |
| SMW90 | P0_Idle_Time | WORD | 空闲线时间段，以毫秒为单位指定 | V2（V2.8） |
| SMW92 | P0_Timeout | WORD | 字符间/消息定时器超时值，以毫秒为单位指定 | V2（V2.8） |
| SMB94 | P0_Max_Char | BYTE | 要接收的最大字符数（1 到 255 字节） | V2（V2.8） |
| SMW98 | EM_Parity_Err | WORD | 每次检测到扩展 I/O 总线发生奇偶校验错误时，该字的值将加 1。上电和用户写入零时，该字将清零。 | V2（V2.8） |
| SMW100 | CPU_Alarm | WORD | CPU | V2（V2.8） |
| SMW102 | SB_Alarm | WORD | 信号板 | V2（V2.8） |
| SMW104 | EM0_Alarm | WORD | 扩展模块总线插槽 0 | V2（V2.8） |
| SMW106 | EM1_Alarm | WORD | 扩展模块总线插槽 1 | V2（V2.8） |
| SMW108 | EM2_Alarm | WORD | 扩展模块总线插槽 2 | V2（V2.8） |
| SMW110 | EM3_Alarm | WORD | 扩展模块总线插槽 3 | V2（V2.8） |
| SMW112 | EM4_Alarm | WORD | 扩展模块总线插槽 4 | V2（V2.8） |
| SMW114 | EM5_Alarm | WORD | 扩展模块总线插槽 5 | V2（V2.8） |
| SMW116 | EM6_Alarm | WORD | 扩展模块总线插槽 6 WORD | V3 G1（V3.0） |
| SMW118 | EM7_Alarm | WORD | 扩展模块总线插槽 7 WORD | V3 G1（V3.0） |
| SMW120 | SB1_Alarm | WORD | 信号板 1 WORD | V3 G1（V3.0） |
| SM130.0 | P1_Config_0 | BOOL | 为端口 1 选择自由口或系统协议 | V2（V2.8） |
| SMB130 | P1_Config | BYTE | 组态端口 1 通信：奇偶校验、每个字符的数据位数、波特率和协议 | V2（V2.8） |
| SMB131 | EM6_ID | BYTE | 模块 6 ID 寄存器 | V3 G1（V3.0） |
| SMB132 | EM6_Err | BYTE | 模块 6 错误寄存器 | V3 G1（V3.0） |
| SMB133 | EM7_ID | BYTE | 模块 7 ID 寄存器 | V3 G1（V3.0） |
| SMB134 | EM7_Err | BYTE | 模块 7 错误寄存器 | V3 G1（V3.0） |
| SMB136 | HSC3_Status | BYTE | HSC3 计数器状态 | V2（V2.8） |
| SM136.5 | HSC3_Status_5 | BOOL | HSC3 当前计数方向状态：1 = 加计数 | V2（V2.8） |
| SM136.6 | HSC3_Status_6 | BOOL | HSC3 当前值等于预设值状态：1 = 等于 | V2（V2.8） |
| SM136.7 | HSC3_Status_7 | BOOL | HSC3 当前值大于预设值状态：1 = 大于 | V2（V2.8） |
| SM137.0 | HSC3_Reset_Level | BOOL | HSC3 计数器复位的有效电平控制：0 = 高电平有效；1 = 低电平有效 | V3 G2（V3.2） |
| SMB137 | HSC3_Ctrl | BYTE | 组态和控制 HSC3 | V2（V2.8） |
| SM137.2 | HSC3_Rate | BOOL | HSC3 计数速率选择器：0 = 4x（4 倍速）：1 = 1x | V3 G2（V3.2） |
| SM137.3 | HSC3_Dir | BOOL | HSC3 计数方向控制：0 = 减计数；1 = 加计数 | V2（V2.8） |
| SM137.4 | HSC3_Dir_Update | BOOL | HSC3 更新计数方向：0 = 不更新；1 = 更新方向 | V2（V2.8） |
| SM137.5 | HSC3_PV_Update | BOOL | HSC3 更新预设值：0 = 不更新；1 = 更新预设值 | V2（V2.8） |
| SM137.6 | HSC3_CV_Update | BOOL | HSC3 更新当前值：0 = 不更新；1 = 更新当前值 | V2（V2.8） |
| SM137.7 | HSC3_Enable | BOOL | HSC3 使能：0 = 禁用；1 = 启用 | V2（V2.8） |
| SMD138 | HSC3_CV | DWORD | HSC3 新当前值 | V2（V2.8） |
| SMD142 | HSC3_PV | DWORD | HSC3 新预设值 | V2（V2.8） |
| SMB146 | HSC4_Status | BYTE | HSC4 计数器状态 | V2（V2.8） |
| SM146.5 | HSC4_Status_5 | BOOL | HSC4 当前计数方向状态：1 = 加计数 | V2（V2.8） |
| SM146.6 | HSC4_Status_6 | BOOL | HSC4 当前值等于预设值状态：1 = 等于 | V2（V2.8） |
| SM146.7 | HSC4_Status_7 | BOOL | HSC4 当前值大于预设值状态：1 = 大于 | V2（V2.8） |
| SM147.0 | HSC4_Reset_Level | BOOL | HSC4 计数器复位的有效电平控制：0 = 高电平有效；1 = 低电平有效 | V2（V2.8） |
| SMB147 | HSC4_Ctrl | BYTE | 组态和控制 HSC4 | V2（V2.8） |
| SM147.2 | HSC4_Rate | BOOL | HSC4 计数速率选择器：0 = 4x（4 倍速）：1 = 1x | V2（V2.8） |
| SM147.3 | HSC4_Dir | BOOL | HSC4 计数方向控制：0 = 减计数；1 = 加计数 | V2（V2.8） |
| SM147.4 | HSC4_Dir_Update | BOOL | HSC4 更新计数方向：0 = 不更新；1 = 更新方向 | V2（V2.8） |
| SM147.5 | HSC4_PV_Update | BOOL | HSC4 更新预设值：0 = 不更新；1 = 更新预设值 | V2（V2.8） |
| SM147.6 | HSC4_CV_Update | BOOL | HSC4 更新当前值：0 = 不更新；1 = 更新当前值 | V2（V2.8） |
| SM147.7 | HSC4_Enable | BOOL | HSC4 使能：0 = 禁用；1 = 启用 | V2（V2.8） |
| SMD148 | HSC4_CV | DWORD | HSC4 新当前值 | V2（V2.8） |
| SMD152 | HSC4_PV | DWORD | HSC4 新预设值 | V2（V2.8） |
| SMB156 | HSC5_Status | BYTE | HSC5 计数器状态 | V2（V2.8） |
| SM156.5 | HSC5_Status_5 | BOOL | HSC5 当前计数方向状态：1 = 加计数 | V2（V2.8） |
| SM156.6 | HSC5_Status_6 | BOOL | HSC5 当前值等于预设值状态：1 = 等于 | V2（V2.8） |
| SM156.7 | HSC5_Status_7 | BOOL | HSC5 当前值大于预设值状态：1 = 大于 | V2（V2.8） |
| SM157.0 | HSC5_Reset_Level | BOOL | HSC5 计数器复位的有效电平控制：0 = 高电平有效；1 = 低电平有效 | V2（V2.8） |
| SMB157 | HSC5_Ctrl | BYTE | 组态和控制 HSC5 | V2（V2.8） |
| SM157.2 | HSC5_Rate | BOOL | HSC5 计数速率选择器：0 = 4x（4 倍速）：1 = 1x | V2（V2.8） |
| SM157.3 | HSC5_Dir | BOOL | HSC5 计数方向控制：0 = 减计数；1 = 加计数 | V2（V2.8） |
| SM157.4 | HSC5_Dir_Update | BOOL | HSC5 更新计数方向：0 = 不更新；1 = 更新方向 | V2（V2.8） |
| SM157.5 | HSC5_PV_Update | BOOL | HSC5 更新预设值：0 = 不更新；1 = 更新预设值 | V2（V2.8） |
| SM157.6 | HSC5_CV_Update | BOOL | HSC5 更新当前值：0 = 不更新；1 = 更新当前值 | V2（V2.8） |
| SM157.7 | HSC5_Enable | BOOL | HSC5 使能：0 = 禁用；1 = 启用 | V2（V2.8） |
| SMD158 | HSC5_CV | DWORD | HSC5 新当前值 | V2（V2.8） |
| SMD162 | HSC5_PV | DWORD | HSC5 新预设值 | V2（V2.8） |
| SMB166 | PTO0_Seg_Num | BYTE | 当前执行的 PTO0 包络的段数 | V2（V2.8） |
| SMW168 | PTO0_Profile_Offset | WORD | PTO0 包络表的起始位置（从 V0 开始字节偏移） | V2（V2.8） |
| SMB176 | PTO1_Seg_Num | BYTE | 当前执行的 PTO1 包络的段数 | V2（V2.8） |
| SMW178 | PTO1_Profile_Offset | WORD | PTO1 包络表的起始位置（从 V0 开始字节偏移） | V2（V2.8） |
| SM186.0 | P1_Stat_Rcv_0 | BOOL | 1 = 接收消息终止：奇偶校验错误 | V2（V2.8） |
| SMB186 | P1_Stat_Rcv | BYTE | 端口 1 接收消息状态 | V2（V2.8） |
| SM186.1 | P1_Stat_Rcv_1 | BOOL | 1 = 接收消息终止：达到最大字符计数 | V2（V2.8） |
| SM186.2 | P1_Stat_Rcv_2 | BOOL | 1 = 接收消息终止：定时器时间到 | V2（V2.8） |
| SM186.5 | P1_Stat_Rcv_5 | BOOL | 1 = 接收消息终止：收到结束字符 | V2（V2.8） |
| SM186.6 | P1_Stat_Rcv_6 | BOOL | 1 = 接收消息终止：输入参数错误或者缺少开始或结束条件 | V2（V2.8） |
| SM186.7 | P1_Stat_Rcv_7 | BOOL | 1 = 接收消息终止：用户禁用命令 | V2（V2.8） |
| SMB187 | P1_Ctrl_Rcv | BYTE | 接收消息控制 | V2（V2.8） |
| SM187.1 | P1_Ctrl_Rcv_1 | BOOL | 0 = 忽略断开条件；1 = 将断开条件用作消息检测的开始 | V2（V2.8） |
| SM187.2 | P1_Ctrl_Rcv_2 | BOOL | 0 = 忽略 SMW192，1 = 如果超出 SMW92 中的时间段，则终止接收 | V2（V2.8） |
| SM187.3 | P1_Ctrl_Rcv_3 | BOOL | 0 = 定时器是字符间定时器，1 = 定时器是消息定时器 | V2（V2.8） |
| SM187.4 | P1_Ctrl_Rcv_4 | BOOL | 0 = 忽略 SMW190，1 = 使用 SMW190 的值检测空闲条件 | V2（V2.8） |
| SM187.5 | P1_Ctrl_Rcv_5 | BOOL | 0 = 忽略 SMB189，1 = 使用 SMB189 的值检测消息结束 | V2（V2.8） |
| SM187.6 | P1_Ctrl_Rcv_6 | BOOL | 0 = 忽略 SMB188，1 = 使用 SMB188 的值检测消息开始 | V2（V2.8） |
| SM187.7 | P1_Ctrl_Rcv_7 | BOOL | 0 = 禁用接收消息功能，1 = 启用接收消息功能 | V2（V2.8） |
| SMB188 | P1_Start_Char | BYTE | 消息开始字符 | V2（V2.8） |
| SMB189 | P1_End_Char | BYTE | 消息结束字符 | V2（V2.8） |
| SMW190 | P1_Idle_Time | WORD | 空闲线时间段，以毫秒为单位指定 | V2（V2.8） |
| SMW192 | P1_Timeout | WORD | 字符间/消息定时器超时值，以毫秒为单位指定 | V2（V2.8） |
| SMB194 | P1_Max_Char | BYTE | 要接收的最大字符数（1 到 255 字节） | V2（V2.8） |
| SMB195 | HSC0_TYPE | BYTE | HSC0 类型: 0=计数 1=频率 | V2（V2.8） |
| SMB196 | HSC0_FREQ_PERIOD | BYTE | HSC0 频率测量周期: 0=1s 1=100ms 2=10ms | V2（V2.8） |
| SMB197 | HSC1_TYPE | BYTE | HSC1 类型: 0=计数 1=频率 | V2（V2.8） |
| SMB198 | HSC1_FREQ_PERIOD | BYTE | HSC1 频率测量周期: 0=1s 1=100ms 2=10ms | V2（V2.8） |
| SMB199 | HSC2_TYPE | BYTE | HSC2 类型: 0=计数 1=频率 | V2（V2.8） |
| SMB200 | HSC2_FREQ_PERIOD | BYTE | HSC2 频率测量周期: 0=1s 1=100ms 2=10ms | V2（V2.8） |
| SMB201 | HSC3_TYPE | BYTE | HSC3 类型: 0=计数 1=频率 | V2（V2.8） |
| SMB202 | HSC3_FREQ_PERIOD | BYTE | HSC3 频率测量周期: 0=1s 1=100ms 2=10ms | V2（V2.8） |
| SMB203 | HSC4_TYPE | BYTE | HSC4 类型: 0=计数 1=频率 | V2（V2.8） |
| SMB204 | HSC4_FREQ_PERIOD | BYTE | HSC4 频率测量周期: 0=1s 1=100ms 2=10ms | V2（V2.8） |
| SMB205 | HSC5_TYPE | BYTE | HSC5 类型: 0=计数 1=频率 | V2（V2.8） |
| SMB206 | HSC5_FREQ_PERIOD | BYTE | HSC5 频率测量周期: 0=1s 1=100ms 2=10ms | V2（V2.8） |
| SMB207 | HSC6_TYPE | BYTE | HSC6 类型: 0=计数 1=频率 | V3 G1（V3.0） |
| SMB208 | HSC6_FREQ_PERIOD | BYTE | HSC6 频率测量周期: 0=1s 1=100ms 2=10ms | V3 G1（V3.0） |
| SMB209 | HSC7_TYPE | BYTE | HSC7 类型: 0=计数 1=频率 | V3 G1（V3.0） |
| SMB210 | HSC7_FREQ_PERIOD | BYTE | HSC7 频率测量周期: 0=1s 1=100ms 2=10ms | V3 G1（V3.0） |
| SMB360 | HSC6_Status | BYTE | HSC6 计数器状态 | V3 G1（V3.0） |
| SM360.5 | HSC6_Status_5 | BOOL | HSC6 当前计数方向状态：1 = 加计数 | V3 G1（V3.0） |
| SM360.6 | HSC6_Status_6 | BOOL | HSC6 计数器溢出状态：1 = 溢出 | V3 G1（V3.0） |
| SM360.7 | HSC6_Status_7 | BOOL | HSC6 计数器溢出状态：1 = 溢出 | V3 G1（V3.0） |
| SM361.0 | HSC6_Reset_Level | BOOL | HSC6 计数器复位的有效电平控制：0 = 高电平有效；1 = 低电平有效 | V3 G2（V3.2） |
| SMB361 | HSC6_Ctrl | BYTE | 组态和控制 HSC6 | V3 G1（V3.0） |
| SM361.2 | HSC6_Rate | BOOL | HSC6 计数速率选择器：0 = 4x（4 倍速）：1 = 1x | V3 G2（V3.2） |
| SM361.3 | HSC6_Dir | BOOL | HSC6 计数方向控制：0 = 减计数；1 = 加计数 | V3 G1（V3.0） |
| SM361.4 | HSC6_Dir_Update | BOOL | HSC6 更新计数方向：0 = 不更新；1 = 更新方向 | V3 G1（V3.0） |
| SM361.5 | HSC6_PV_Update | BOOL | HSC6 更新预设值：0 = 不更新；1 = 更新预设值 | V3 G1（V3.0） |
| SM361.6 | HSC6_CV_Update | BOOL | HSC6 更新当前值：0 = 不更新；1 = 更新当前值 | V3 G1（V3.0） |
| SM361.7 | HSC6_Enable | BOOL | HSC6 使能：0 = 禁用；1 = 启用 | V3 G1（V3.0） |
| SMD362 | HSC6_CV | DINT | HSC6 新当前值 DINT | V3 G1（V3.0） |
| SMD366 | HSC6_PV | DINT | HSC6 新预设值 DINT | V3 G1（V3.0） |
| SMB370 | HSC7_Status | BYTE | HSC7 计数器状态 | V3 G1（V3.0） |
| SM370.5 | HSC7_Status_5 | BOOL | HSC7 当前计数方向状态：1 = 加计数 | V3 G1（V3.0） |
| SM370.6 | HSC7_Status_6 | BOOL | HSC7 计数器溢出状态：1 = 溢出 | V3 G1（V3.0） |
| SM370.7 | HSC7_Status_7 | BOOL | HSC7 计数器溢出状态：1 = 溢出 | V3 G1（V3.0） |
| SM371.0 | HSC7_Reset_Level | BOOL | HSC7 计数器复位的有效电平控制：0 = 高电平有效；1 = 低电平有效 | V3 G2（V3.2） |
| SMB371 | HSC7_Ctrl | BYTE | 组态和控制 HSC7 | V3 G1（V3.0） |
| SM371.2 | HSC7_Rate | BOOL | HSC7 计数速率选择器：0 = 4x（4 倍速）：1 = 1x | V3 G2（V3.2） |
| SM371.3 | HSC7_Dir | BOOL | HSC7 计数方向控制：0 = 减计数；1 = 加计数 | V3 G1（V3.0） |
| SM371.4 | HSC7_Dir_Update | BOOL | HSC7 更新计数方向：0 = 不更新；1 = 更新方向 | V3 G1（V3.0） |
| SM371.5 | HSC7_PV_Update | BOOL | HSC7 更新预设值：0 = 不更新；1 = 更新预设值 | V3 G1（V3.0） |
| SM371.6 | HSC7_CV_Update | BOOL | HSC7 更新当前值：0 = 不更新；1 = 更新当前值 | V3 G1（V3.0） |
| SM371.7 | HSC7_Enable | BOOL | HSC7 使能：0 = 禁用；1 = 启用 | V3 G1（V3.0） |
| SMD372 | HSC7_CV | DINT | HSC7 新当前值 DINT | V3 G1（V3.0） |
| SMD376 | HSC7_PV | DINT | HSC7 新预设值 DINT | V3 G1（V3.0） |
| SM380.0 | HSC0_Enable_Mapping | BOOL | HSC0 是否启用映射: 0=否; 1=是 | V3 G1（V3.0） |
| SMB380 | HSC_Enable_Mapping | BYTE | HSC 是否启用映射 | V3 G1（V3.0） |
| SM380.1 | HSC1_Enable_Mapping | BOOL | HSC1 是否启用映射: 0=否; 1=是 | V3 G1（V3.0） |
| SM380.2 | HSC2_Enable_Mapping | BOOL | HSC2 是否启用映射: 0=否; 1=是 | V3 G1（V3.0） |
| SM380.3 | HSC3_Enable_Mapping | BOOL | HSC3 是否启用映射: 0=否; 1=是 | V3 G1（V3.0） |
| SM380.4 | HSC4_Enable_Mapping | BOOL | HSC4 是否启用映射: 0=否; 1=是 | V3 G1（V3.0） |
| SM380.5 | HSC5_Enable_Mapping | BOOL | HSC5 是否启用映射: 0=否; 1=是 | V3 G1（V3.0） |
| SM380.6 | HSC6_Enable_Mapping | BOOL | HSC6 是否启用映射: 0=否; 1=是 | V3 G1（V3.0） |
| SM380.7 | HSC7_Enable_Mapping | BOOL | HSC7 是否启用映射: 0=否; 1=是 | V3 G1（V3.0） |
| SMB381 | HSC0_PHASE_A_PIN | BYTE | HSC0 A相输入地址 | V3 G1（V3.0） |
| SMB382 | HSC0_PHASE_B_PIN | BYTE | HSC0 B相输入地址 | V3 G1（V3.0） |
| SMB383 | HSC0_PHASE_RESET_PIN | BYTE | HSC0 Reset输入地址 | V3 G1（V3.0） |
| SMB384 | HSC1_PHASE_A_PIN | BYTE | HSC1 A相输入地址 | V3 G1（V3.0） |
| SMB385 | HSC1_PHASE_B_PIN | BYTE | HSC1 B相输入地址 | V3 G1（V3.0） |
| SMB386 | HSC1_PHASE_RESET_PIN | BYTE | HSC1 Reset输入地址 | V3 G1（V3.0） |
| SMB387 | HSC2_PHASE_A_PIN | BYTE | HSC2 A相输入地址 | V3 G1（V3.0） |
| SMB388 | HSC2_PHASE_B_PIN | BYTE | HSC2 B相输入地址 | V3 G1（V3.0） |
| SMB389 | HSC2_PHASE_RESET_PIN | BYTE | HSC2 Reset输入地址 | V3 G1（V3.0） |
| SMB390 | HSC3_PHASE_A_PIN | BYTE | HSC3 A相输入地址 | V3 G1（V3.0） |
| SMB391 | HSC3_PHASE_B_PIN | BYTE | HSC3 B相输入地址 | V3 G1（V3.0） |
| SMB392 | HSC3_PHASE_RESET_PIN | BYTE | HSC3 Reset输入地址 | V3 G1（V3.0） |
| SMB393 | HSC4_PHASE_A_PIN | BYTE | HSC4 A相输入地址 | V3 G1（V3.0） |
| SMB394 | HSC4_PHASE_B_PIN | BYTE | HSC4 B相输入地址 | V3 G1（V3.0） |
| SMB395 | HSC4_PHASE_RESET_PIN | BYTE | HSC4 Reset输入地址 | V3 G1（V3.0） |
| SMB396 | HSC5_PHASE_A_PIN | BYTE | HSC5 A相输入地址 | V3 G1（V3.0） |
| SMB397 | HSC5_PHASE_B_PIN | BYTE | HSC5 B相输入地址 | V3 G1（V3.0） |
| SMB398 | HSC5_PHASE_RESET_PIN | BYTE | HSC5 Reset输入地址 | V3 G1（V3.0） |
| SMB399 | HSC6_PHASE_A_PIN | BYTE | HSC6 A相输入地址 | V3 G1（V3.0） |
| SMB400 | HSC6_PHASE_B_PIN | BYTE | HSC6 B相输入地址 | V3 G1（V3.0） |
| SMB401 | HSC6_PHASE_RESET_PIN | BYTE | HSC6 Reset输入地址 | V3 G1（V3.0） |
| SMB402 | HSC7_PHASE_A_PIN | BYTE | HSC7 A相输入地址 | V3 G1（V3.0） |
| SMB403 | HSC7_PHASE_B_PIN | BYTE | HSC7 B相输入地址 | V3 G1（V3.0） |
| SMB404 | HSC7_PHASE_RESET_PIN | BYTE | HSC7 Reset输入地址 | V3 G1（V3.0） |
| SM405.0 | P2_Stat_Rcv_0 | BOOL | 1 = 接收消息终止：奇偶校验错误 | V3 G1（V3.0） |
| SMB405 | P2_Stat_Rcv | BYTE | 端口 2 接收消息状态 | V3 G1（V3.0） |
| SM405.1 | P2_Stat_Rcv_1 | BOOL | 1 = 接收消息终止：达到最大字符计数 | V3 G1（V3.0） |
| SM405.2 | P2_Stat_Rcv_2 | BOOL | 1 = 接收消息终止：定时器时间到 | V3 G1（V3.0） |
| SM405.5 | P2_Stat_Rcv_5 | BOOL | 1 = 接收信息终止：收到结束字符 | V3 G1（V3.0） |
| SM405.6 | P2_Stat_Rcv_6 | BOOL | 1 = 接收消息终止：输入参数错误或者缺少开始或结束条件 | V3 G1（V3.0） |
| SM405.7 | P2_Stat_Rcv_7 | BOOL | 1 = 接收信息终止：用户禁用命令 | V3 G1（V3.0） |
| SMB406 | P2_Ctrl_Rcv | BYTE | 接收消息控制 | V3 G1（V3.0） |
| SM406.1 | P2_Ctrl_Rcv_1 | BOOL | 0 = 忽略断开条件；1 = 将断开条件用作消息检测的开始 | V3 G1（V3.0） |
| SM406.2 | P2_Ctrl_Rcv_2 | BOOL | 0 = 忽略 SMW411，1 = 如果超出 SMW411 中的时间段，则终止接收 | V3 G1（V3.0） |
| SM406.3 | P2_Ctrl_Rcv_3 | BOOL | 0 = 定时器是字符间定时器，1 = 定时器是消息定时器 | V3 G1（V3.0） |
| SM406.4 | P2_Ctrl_Rcv_4 | BOOL | 0 = 忽略 SMW409，1 = 使用 SMW409 的值检测空闲条件 | V3 G1（V3.0） |
| SM406.5 | P2_Ctrl_Rcv_5 | BOOL | 0 = 忽略 SMB408，1 = 使用 SMB408 的值检测消息结束 | V3 G1（V3.0） |
| SM406.6 | P2_Ctrl_Rcv_6 | BOOL | 0 = 忽略 SMB407，1 = 使用 SMB407 的值检测消息开始 | V3 G1（V3.0） |
| SM406.7 | P2_Ctrl_Rcv_7 | BOOL | 0 = 禁用接收消息功能，1 = 启用接收消息功能 | V3 G1（V3.0） |
| SMB407 | P2_Start_Char | BYTE | 消息开始字符 | V3 G1（V3.0） |
| SMB408 | P2_End_Char | BYTE | 消息结束字符 | V3 G1（V3.0） |
| SMW409 | P2_Idle_Time | WORD | 空闲线时间段，以毫秒为单位指定 WORD | V3 G1（V3.0） |
| SMW411 | P2_Timeout | WORD | 字符间/消息定时器超时值，以毫秒为单位指定 WORD | V3 G1（V3.0） |
| SMB413 | P2_Max_Char | BYTE | 要接收的最大字符数（1 到 255 字节） | V3 G1（V3.0） |
| SMW450 | OB2_Last_Scan | WORD | OB2最后一次扫描循环的扫描时间(单位us) | V3 G2（V3.2） |
| SMW452 | OB2_Minimum_Scan | WORD | OB2自从进入 RUN 模式起记录的最小扫描时间(单位us) | V3 G2（V3.2） |
| SMW454 | OB2_Maximum_Scan | WORD | OB2自从进入 RUN 模式起记录的最大扫描时间(单位us) | V3 G2（V3.2） |
| SMW456 | OB2_Exceed_Cnt | WORD | OB2自从进入 RUN 模式起记录的超出周期次数 | V3 G2（V3.2） |
| SMW458 | OB2_Avg_Scan | WORD | OB2自从进入 RUN 模式起记录的平均扫描时间(单位us) | V3 G2（V3.2） |
| SMW460 | OB2_Cycle_Scan | WORD | OB2运行周期(单位us) | V3 G2（V3.2） |
| SMW462 | Motion_Last_Scan | WORD | Motion最后一次扫描循环的扫描时间(单位us) | V3 G2（V3.2） |
| SMW464 | Motion_Minimum_Scan | WORD | Motion自从进入 RUN 模式起记录的最小扫描时间(单位us) | V3 G2（V3.2） |
| SMW466 | Motion_Maximum_Scan | WORD | Motion自从进入 RUN 模式起记录的最大扫描时间(单位us) | V3 G2（V3.2） |
| SMW468 | Motion_Exceed_Cnt | WORD | Motion自从进入 RUN 模式起记录的超出周期次数 | V3 G2（V3.2） |
| SMW470 | Motion_Avg_Scan | WORD | Motion自从进入 RUN 模式起记录的平均扫描时间(单位us) | V3 G2（V3.2） |
| SMW472 | Motion_Cycle_Scan | WORD | Motion运行周期(单位us) | V3 G2（V3.2） |
| SMB474 | OB2_Exist | BYTE | OB2是否存在 | V3 G2（V3.2） |
| SMB475 | Motion_Exist | BYTE | Motion是否存在 | V3 G2（V3.2） |
| SMB480 | DL0_InitResult | BYTE | 数据日志 0 的初始化结果代码 | V2（V2.8） |
| SMB481 | DL1_InitResult | BYTE | 数据日志 1 的初始化结果代码 | V2（V2.8） |
| SMB482 | DL2_InitResult | BYTE | 数据日志 2 的初始化结果代码 | V2（V2.8） |
| SMB483 | DL3_InitResult | BYTE | 数据日志 3 的初始化结果代码 | V2（V2.8） |
| SMW500 | DL0_Maximum | WORD | 为数据日志 0 组态的最大记录数 | V2（V2.8） |
| SMW502 | DL0_Current | WORD | 数据日志 0 存在的当前记录数 | V2（V2.8） |
| SMW504 | DL1_Maximum | WORD | 为数据日志 1 组态的最大记录数 | V2（V2.8） |
| SMW506 | DL1_Current | WORD | 数据日志 1 存在的当前记录数 | V2（V2.8） |
| SMW508 | DL2_Maximum | WORD | 为数据日志 3 组态的最大记录数 | V2（V2.8） |
| SMW510 | DL2_Current | WORD | 数据日志 3 存在的当前记录数 | V2（V2.8） |
| SMW512 | DL3_Maximum | WORD | 为数据日志 3 组态的最大记录数 | V2（V2.8） |
| SMW514 | DL3_Current | WORD | 数据日志 3 存在的当前记录数 | V2（V2.8） |
| SMD520 | MAIN_Last_Scan_Us | DWORD | MAIN最后一次扫描循环的扫描时间(单位us) | V3 G2（V3.2） |
| SMD524 | MAIN_Minimum_Scan_Us | DWORD | MAIN自从进入 RUN 模式起记录的最小扫描时间(单位us) | V3 G2（V3.2） |
| SMD528 | MAIN_Maximum_Scan_Us | DWORD | MAIN自从进入 RUN 模式起记录的最大扫描时间(单位us) | V3 G2（V3.2） |
| SMD532 | MAIN_Avg_Scan_Us | DWORD | MAIN自从进入 RUN 模式起记录的平均扫描时间(单位us) | V3 G2（V3.2） |
| SMB566 | PTO2_Status | BYTE | PTO2 状态 | V2（V2.8） |
| SM566.4 | PLS2_Abort_AE | BOOL | 由于添加错误终止 PTO2 包络：0 = 未终止；1 = 终止 | V2（V2.8） |
| SM566.5 | PLS2_Disable_UC | BOOL | PTO2 用户在 PTO 包络运行过程中手动将其禁用 ：0 = 未禁用；1 = 手动禁用 | V2（V2.8） |
| SM566.6 | PLS2_Ovr | BOOL | PTO2 管道上溢/下溢，管道为满时装载管道或传送空管道时：0 = 无溢出，1 = 管道上溢/下溢 | V2（V2.8） |
| SM566.7 | PLS2_Idle | BOOL | PTO2 空闲：0 = PTO 正在执行；1 = PTO 空闲 | V2（V2.8） |
| SM567.0 | PLS2_Cycle_Update | BOOL | PTO2/PWM2 更新周期或频率值：0 = 不更新；1 = 写入新周期/频率 | V2（V2.8） |
| SMB567 | PLS2_Ctrl | BYTE | 监视和控制 Q0.3 的 PTO2（脉冲串输出）和 PWM2（脉冲宽度调制） | V2（V2.8） |
| SM567.1 | PWM2_PW_Update | BOOL | PWM2 更新脉冲宽度值：0 = 不更新；1 = 写入新脉冲宽度 | V2（V2.8） |
| SM567.2 | PTO2_PC_Update | BOOL | PTO2 更新脉冲计数值：0 = 不更新；1 = 写入新脉冲计数 | V2（V2.8） |
| SM567.3 | PWM2_TimeBase | BOOL | PWM2 时基：0 = 1μs/刻度，1 = 1ms/刻度 | V2（V2.8） |
| SM567.5 | PTO2_Operation | BOOL | PTO2 选择单段/多段操作： 0 = 单段操作；1 = 多段操作 | V2（V2.8） |
| SM567.6 | PLS2_Select | BOOL | PTO2/PWM2 模式选择：0 = PWM；1 = PTO。 | V2（V2.8） |
| SM567.7 | PLS2_Enable | BOOL | PTO2/PWM2 使能：0 = 禁用；1 = 启用。 | V2（V2.8） |
| SMW568 | PLS2_Cycle | WORD | PWM2 周期值（2 到 65,535 个单位时基）；PTO2 频率值（1 到 65,535 Hz） | V2（V2.8） |
| SMW570 | PWM2_PW | WORD | PWM2 脉冲宽度值（0 到 65,535 个单位时基） | V2（V2.8） |
| SMD572 | PTO2_PC | DWORD | PTO2 脉冲计数值（1 到 2^32 - 1） | V2（V2.8） |
| SMB576 | PTO2_Seg_Num | BYTE | 当前执行的 PTO2 包络的段数 | V2（V2.8） |
| SMW578 | PTO2_Profile_Offset | WORD | PTO2 包络表的起始位置（从 V0 开始字节偏移） | V2（V2.8） |
| SMB580 | PTO3_Status | BYTE | PTO3 状态 | V2（V2.8） |
| SM580.4 | PLS3_Abort_AE | BOOL | 由于添加错误终止 PTO2 包络：0 = 未终止；1 = 终止 | V2（V2.8） |
| SM580.5 | PLS3_Disable_UC | BOOL | PTO3 用户在 PTO 包络运行过程中手动将其禁用 ：0 = 未禁用；1 = 手动禁用 | V2（V2.8） |
| SM580.6 | PLS3_Ovr | BOOL | PTO3 管道上溢/下溢，管道为满时装载管道或传送空管道时：0 = 无溢出，1 = 管道上溢/下溢 | V2（V2.8） |
| SM580.7 | PLS3_Idle | BOOL | PTO3 空闲：0 = PTO 正在执行；1 = PTO 空闲。 | V2（V2.8） |
| SM581.0 | PLS3_Cycle_Update | BOOL | PTO3/PWM3 更新周期或频率值：0 = 不更新；1 = 写入新周期/频率 | V2（V2.8） |
| SMB581 | PLS3_Ctrl | BYTE | 监视和控制 Q0.2 的 PTO3（脉冲串输出）和 PWM3（脉冲宽度调制） | V2（V2.8） |
| SM581.1 | PWM3_PW_Update | BOOL | PWM3 更新脉冲宽度值：0 = 不更新；1 = 写入新脉冲宽度 | V2（V2.8） |
| SM581.2 | PTO3_PC_Update | BOOL | PTO3 更新脉冲计数值：0 = 不更新；1 = 写入新脉冲计数 | V2（V2.8） |
| SM581.3 | PWM3_TimeBase | BOOL | PWM3 时基：0 = 1μs/刻度，1 = 1ms/刻度 | V2（V2.8） |
| SM581.5 | PTO3_Operation | BOOL | PTO3 选择单段/多段操作： 0 = 单段操作；1 = 多段操作 | V2（V2.8） |
| SM581.6 | PLS3_Select | BOOL | PTO3/PWM3 模式选择：0 = PWM；1 = PTO。 | V2（V2.8） |
| SM581.7 | PLS3_Enable | BOOL | PTO3/PWM3 使能：0 = 禁用；1 = 启用。 | V2（V2.8） |
| SMW582 | PLS3_Cycle | WORD | PWM3 周期值（2 到 65,535 个单位时基）；PTO3 频率值（1 到 65,535 Hz） | V2（V2.8） |
| SMW584 | PWM3_PW | WORD | PWM3 脉冲宽度值（0 到 65,535 个单位时基） | V2（V2.8） |
| SMD586 | PTO3_PC | DWORD | PTO3 脉冲计数值（1 到 2^32 - 1） | V2（V2.8） |
| SMB590 | PTO3_Seg_Num | BYTE | 当前执行的 PTO3 包络的段数 | V2（V2.8） |
| SMW592 | PTO3_Profile_Offset | WORD | PTO3 包络表的起始位置（从 V0 开始字节偏移） | V2（V2.8） |
| SMB929 | TRACE_0_Control | BYTE | Trace0是否激活: 0=否; 1=是 | V3 G2（V3.2） |
| SMB930 | TRACE_0_Status | BYTE | Trace0状态：0=未配置; 1=已配置; 2=记录中; 3=已触发; 4=停止 | V3 G2（V3.2） |
| SMB931 | TRACE_1_Control | BYTE | Trace1是否激活: 0=否; 1=是 | V3 G2（V3.2） |
| SMB932 | TRACE_1_Status | BYTE | Trace1状态：0=未配置; 1=已配置; 2=记录中; 3=已触发; 4=停止 | V3 G2（V3.2） |
| SMB933 | TRACE_2_Control | BYTE | Trace2是否激活: 0=否; 1=是 | V3 G2（V3.2） |
| SMB934 | TRACE_2_Status | BYTE | Trace2状态：0=未配置; 1=已配置; 2=记录中; 3=已触发; 4=停止 | V3 G2（V3.2） |
| SMB935 | TRACE_3_Control | BYTE | Trace3是否激活: 0=否; 1=是 | V3 G2（V3.2） |
| SMB936 | TRACE_3_Status | BYTE | Trace3状态：0=未配置; 1=已配置; 2=记录中; 3=已触发; 4=停止 | V3 G2（V3.2） |
| SMB2000 | PTO4_Status | BYTE | PTO4 状态 | V3 G1（V3.0） |
| SM2000.4 | PLS4_Abort_AE | BOOL | 由于添加错误终止 PTO4 包络：0 = 未终止；1 = 终止 | V3 G1（V3.0） |
| SM2000.5 | PLS4_Disable_UC | BOOL | PTO4 用户在 PTO 包络运行过程中手动将其禁用 ：0 = 未禁用；1 = 手动禁用 | V3 G1（V3.0） |
| SM2000.6 | PLS4_Ovr | BOOL | PTO4 管道上溢/下溢，管道为满时装载管道或传送空管道时：0 = 无溢出，1 = 管道上溢/下溢 | V3 G1（V3.0） |
| SM2000.7 | PLS4_Idle | BOOL | PTO4 空闲：0 = PTO 正在执行；1 = PTO 空闲。 | V3 G1（V3.0） |
| SM2001.0 | PLS4_Cycle_Update | BOOL | PTO4/PWM4 更新周期或频率值：0 = 不更新；1 = 写入新周期/频率 | V3 G1（V3.0） |
| SMB2001 | PLS4_Ctrl | BYTE | 监视和控制 Q0.4 的 PTO4（脉冲串输出）和 PWM4（脉冲宽度调制） | V3 G1（V3.0） |
| SM2001.1 | PWM4_PW_Update | BOOL | PWM4 更新脉冲宽度值：0 = 不更新；1 = 写入新脉冲宽度 | V3 G1（V3.0） |
| SM2001.2 | PTO4_PC_Update | BOOL | PTO4 更新脉冲计数值：0 = 不更新；1 = 写入新脉冲计数 | V3 G1（V3.0） |
| SM2001.3 | PWM4_TimeBase | BOOL | PWM4 时基：0 = 1μs/刻度，1 = 1ms/刻度 | V3 G1（V3.0） |
| SM2001.5 | PTO4_Operation | BOOL | PTO4 选择单段/多段操作： 0 = 单段操作；1 = 多段操作 | V3 G1（V3.0） |
| SM2001.6 | PLS4_Select | BOOL | PTO4/PWM4 模式选择：0 = PWM；1 = PTO。 | V3 G1（V3.0） |
| SM2001.7 | PLS4_Enable | BOOL | PTO4/PWM4 使能：0 = 禁用；1 = 启用。 | V3 G1（V3.0） |
| SMW2002 | PLS4_Cycle | WORD | PWM4 周期值（2 到 65,535 个单位时基）；PTO4 频率值（1 到 65,535 Hz） WORD | V3 G1（V3.0） |
| SMW2004 | PWM4_PW | WORD | PWM4 脉冲宽度值（0 到 65,535 个单位时基） WORD | V3 G1（V3.0） |
| SMD2006 | PTO4_PC | DWORD | PTO4 脉冲计数值（1 到 2^32 - 1） DWORD | V3 G1（V3.0） |
| SMB2010 | PTO4_Seg_Num | BYTE | 当前执行的 PTO4 包络的段数 | V3 G1（V3.0） |
| SMW2012 | PTO4_Profile_Offset | WORD | PTO4 包络表的起始位置（从 V0 开始字节偏移） WORD | V3 G1（V3.0） |
| SMW2014 | EM8_Alarm | WORD | 扩展模块总线插槽 8 | V3 G2（V3.2） |
| SMW2016 | EM9_Alarm | WORD | 扩展模块总线插槽 9 | V3 G2（V3.2） |
| SMW2018 | EM10_Alarm | WORD | 扩展模块总线插槽 10 | V3 G2（V3.2） |
| SMW2020 | EM11_Alarm | WORD | 扩展模块总线插槽 11 | V3 G2（V3.2） |
| SMW2022 | EM12_Alarm | WORD | 扩展模块总线插槽 12 | V3 G2（V3.2） |
| SMW2024 | EM13_Alarm | WORD | 扩展模块总线插槽 13 | V3 G2（V3.2） |
| SMW2026 | EM14_Alarm | WORD | 扩展模块总线插槽 14 | V3 G2（V3.2） |
| SMW2028 | EM15_Alarm | WORD | 扩展模块总线插槽 15 | V3 G2（V3.2） |
| SMB2030 | EM8_ID | BYTE | 模块 8 ID 寄存器 | V3 G2（V3.2） |
| SMB2031 | EM8_Err | BYTE | 模块 8 错误寄存器 | V3 G2（V3.2） |
| SMB2032 | EM9_ID | BYTE | 模块 9 ID 寄存器 | V3 G2（V3.2） |
| SMB2033 | EM9_Err | BYTE | 模块 9 错误寄存器 | V3 G2（V3.2） |
| SMB2034 | EM10_ID | BYTE | 模块 10 ID 寄存器 | V3 G2（V3.2） |
| SMB2035 | EM10_Err | BYTE | 模块 10 错误寄存器 | V3 G2（V3.2） |
| SMB2036 | EM11_ID | BYTE | 模块 11 ID 寄存器 | V3 G2（V3.2） |
| SMB2037 | EM11_Err | BYTE | 模块 11 错误寄存器 | V3 G2（V3.2） |
| SMB2038 | EM12_ID | BYTE | 模块 12 ID 寄存器 | V3 G2（V3.2） |
| SMB2039 | EM12_Err | BYTE | 模块 12 错误寄存器 | V3 G2（V3.2） |
| SMB2040 | EM13_ID | BYTE | 模块 13 ID 寄存器 | V3 G2（V3.2） |
| SMB2041 | EM13_Err | BYTE | 模块 13 错误寄存器 | V3 G2（V3.2） |
| SMB2042 | EM14_ID | BYTE | 模块 14 ID 寄存器 | V3 G2（V3.2） |
| SMB2043 | EM14_Err | BYTE | 模块 14 错误寄存器 | V3 G2（V3.2） |
| SMB2044 | EM15_ID | BYTE | 模块 15 ID 寄存器 | V3 G2（V3.2） |
| SMB2045 | EM15_Err | BYTE | 模块 15 错误寄存器 | V3 G2（V3.2） |
