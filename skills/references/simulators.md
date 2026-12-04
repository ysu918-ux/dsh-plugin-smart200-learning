# 教学仿真器：无硬件练习与边界（2026-11-26 核实）

> 用途：补上学习路径里"阶段 0 没有仿真器"的空缺。用户最初的需求就是"学习方式方法"——在真机之前用浏览器仿真器练梯形图逻辑，是有效的过渡手段。
> **硬边界（2026-11-27 修订）**：下面两类要分清——
> ① **通用教学仿真器**（两个 LadderLab、Open-Industry-Project、ProtoForge）**不是** S7-200 SMART 仿真器，不认 `.smart`，不替代 Micro/WIN SMART，只练通用逻辑与扫描周期概念；
> ② **`seikosantana/SIM7-200`** 是唯一**直接吃 MicroWIN 导出 AWL** 的开源模拟器，但只覆盖真实项目用到的**指令子集**，非官方、未与真机逐条比对（见 §八）。
> 两类都不能当"SMART 行为已复现"的依据。出处见 `evidence-ledger.md` §八、§二十六。

## 一、能力与合作度对照（先看清能干什么）

| 项目 | Star | 定位 | 中文本地化 | 自检课程 | 扫描调试 | 与 Smart200 关系 |
|---|---:|---|---|---|---|---|
| `wakeup595626-cmyk/ladderlab` | 2 | 中文优先浏览器梯形图教学仿真器 | ✅ 全中文 | 14 个课设模板（6 实验+3 机器+5 基础） | 逐周期观察能流 | 明确不兼容；通用逻辑可迁移 |
| `MohammadrezaConstructor/ladderlab` | 3 | IEC 61131-3 LAD/ST 教学模拟器 | ❌ | 38/39 课 8 章，自动批改 | 真扫描调试器 + 时序图 + 交叉引用 | 无 Siemens 支持；概念教学 |
| `Open-Industry-Project/Open-Industry-Project` | 189 | 浏览器仓储/产线虚拟调试 | 部分 | 项目测试 | 内置 PLC + PLCopen XML | S7 PUT/GET 只写 1200/1500 |
| `suoten/ProtoForge` | 335 | 32 种工业协议零硬件仿真 | — | — | 协议级仿真（含 S7） | 测上位机/SCADA，非练梯形图 |
| `seikosantana/SIM7-200` | 0 | **吃真实 AWL 的扫描周期模拟器** + Modbus TCP 从站 + Web GUI | ❌ | — | 单步扫描、强制 I/Q/V | **能跑 MicroWIN 导出的 STL 子集**；非官方、子集、未比对真机（见 §八） |

## 二、推荐路径（按学习阶段）

- **阶段 0–1（开关量/自锁/互锁/定时器）**：`wakeup595626-cmyk/ladderlab` 中文界面 + 14 模板最顺手。浏览器在线地址 `https://wakeup595626-cmyk.github.io/ladderlab/`，首次可联网加载后离线用，工程存本机浏览器（`游客模式`，无登录无云同步）。作业完成导出 `.ladderlab.json` 备份。
- **阶段 2（扫描周期/边沿/互锁/故障排查）**：`MohammadrezaConstructor/ladderlab` 的扫描调试器更细——单步执行"读输入 → 逐 rung → 写输出"，时序图、强制 I/O、看门狗 FAULT、编译通过但行为错的排错课。单文件 `ladderlab.html` 可放 U 盘离线，无需安装。
- **阶段 6（综合产线/虚拟调试概念）**：`Open-Industry-Project` 有传送带/传感器/机器人/AGV与PLCopen XML，外部S7声明为1200/1500；本次没有SMART连接证据，不推荐当SMART兼容方案。只迁移产线逻辑思路。
- **通信调试（Modbus TCP/S7 上位机）**：`ProtoForge` 零硬件模拟 32 协议设备，用于验证上位机/SCADA/网关代码，不用于练 Smart200 程序。

## 三、迁移到 Smart200 时必须建立的映射（别跳过）

两个 LadderLab 都**不声明支持 S7-200 SMART**：

- 地址格式不同（IEC `%IX0.0` / `%QX0.0` vs Smart200 `I0.0` / `Q0.0` / `V` / `M`）
- 定时器/计数器编号与时基细节不同（T37–T63 100ms 等 Smart200 特有约定）
- 没有 Smart200 的特殊存储器、中断事件号、HSC/PTO/PWM、GET/PUT 等工程特性
- 不生成也不打开 `.smart` 工程，不能下载到 CPU
- "V14/V21 指令档案"只是仿真器开放的**基础指令子集**，不是完整版本复刻

**训练方法**：在仿真器里验证逻辑思路 → 列出 I/O 与地址映射表 → 在 Micro/WIN SMART 里按真实地址重建 → 用五关验证确认 → 真机实测。别把仿真器结论直接当 Smart200 行为。

## 四、两个 LadderLab 的可复用"教学设计"（可直接抄进本技能的辅导流程）

`MohammadrezaConstructor/ladderlab` 每课结构：**理论图示 → 任务 → 分级提示 → 小测验 → Check my program（脚本化测试序列自动判分，用自然语言解释失败原因）→ 可看模型答案/撤销**。8 章主题正好对应本地六阶段：

| LadderLab 章节 | 对应本技能阶段 |
|---|---|
| Ladder basics（首 rung、扫描周期、NC、AND/OR） | 阶段 1 |
| Latching and edges（自锁、S/R、边沿、过载故障灯） | 阶段 1–2 |
| Timers（TON/TOF/TP/闪烁/交通灯/TONR） | 阶段 1 |
| Counters and numbers（CTU/CTUD、模拟量比较、计算） | 阶段 2 + 阶段 6 |
| Applications（正反转互锁、车库门、气动顺序、分拣传送带） | 阶段 1 + 6 |
| Structured Text（赋值/IF/CASE/FB） | Smart200 **不支持 SCL**，只作概念了解 |
| Troubleshooting（编译通过但行为错） | **五关验证**（`mcp-and-binary.md` §四）+ 阶段 E 排错 |
| Projects（车库/停车场/分拣线/电梯） | 阶段 6 综合工程 |

`wakeup595626-cmyk/ladderlab` 的 **AI 课设闭环**值得抄：要求 Agent ①列 I/O 表与状态转换表 ②生成完整工程 JSON ③跑校验器（`node scripts/check-project.mjs`）④跑通导入→编译→导出→分享链接 ⑤推演启动/过程/到点/停止复位 ⑥给可打开链接。**并明确"网页本身不调用 AI、不上传题目、不假装已生成或验证"**——与 TIA 范式"能力边界诚实"一致。它的 SFC 归纳只从"状态证据"（置位/复位步序、状态位自保持、节拍表）推导，找不到就画"组合逻辑"视图，不硬套模板——这个诚实做法可借鉴。

## 五、依赖闸

1. 用户想"没真机怎么练" → 先给两个 LadderLab 的在线地址，说明是**通用梯形图**不是 Smart200 仿真。
2. 不推荐安装、不代装、不替用户打开网页；给地址和边界即可。
3. 在线地址失效时按项目名去 GitHub 仓库 README 找最新链接，不要猜 URL。
4. 涉及安全/真机动作，仍按本技能既有边界：必须由用户实测。

## 六、官方PID对象模型不等于完整SMART仿真器

新增来源：官方PID自整定门户列PID_SIM.smart，环境Micro/WIN SMART V2.2、一路PID和被控对象模型库。它可替代真实热工对象的教学模型，但网页未证明没有CPU也能执行。未下载、未解析、未运行，不宣称本机可用，更不直接套G2。

确切链接与版本限制见references/official-techniques.md §5。可借鉴“先开环核对信号，再观察SP/PV/输出”的教学方法；完整PLC软件仿真、对象模型、通信模拟器是三类能力，不混称“官方SMART仿真器”。

## 七、工具入口

- 中文 LadderLab：https://github.com/wakeup595626-cmyk/ladderlab ｜ 在线：https://wakeup595626-cmyk.github.io/ladderlab/
- 英文 LadderLab（38/39 课）：https://github.com/MohammadrezaConstructor/ladderlab ｜ 在线：https://mohammadrezaconstructor.github.io/ladderlab/
- Open Industry Project：https://github.com/Open-Industry-Project/Open-Industry-Project ｜ 在线：https://www.openindustryproject.org/app/?scene=demo
- ProtoForge：https://github.com/suoten/ProtoForge

## 八、唯一吃真实 AWL 导出的开源模拟器：SIM7-200（受限子集）

来源：`https://github.com/seikosantana/SIM7-200`（Python，2026-10-06 创建，README 一手读取，**本机未安装运行**）。

**它做什么**：读 MicroWIN SMART 纯文本 AWL 导出件，用扫描周期解释器跑；把内存暴露成 **Modbus TCP 从站**（SCADA 可当真实 PLC 连），另有 Web GUI 单步扫描、监视/强制 I/Q/V 位。

**支持的指令子集**（README 原文列举，非全指令集）：
`LD/LDN/A/AN/O/ON/ALD/OLD/LPS/LPP/=/S/R/EU/TON/CALL/MOVB/MOVW/MOVD/AB=`。

**工程文件**：没有 OB1 概念，用一个 `*.sim.json` 代替，声明加载哪些 AWL、扫描顺序、初始内存：

```json
{"plc_id": 1, "awl_dir": "..", "files": ["awl/plc1/MOTOR.awl"],
 "scan_order": ["GUDANG_ILOCKS"], "initial_memory": {"V31.0": 1}, "modbus_tcp_port": 5020}
```

**与本包工具串联**（这是它最大的价值）：

1. `scripts/smart_mcp_cli.py export-all <工程> --out <目录>` → 拿到 `MAIN.awl`/`SBR_0.awl`/…（实测可用）
2. 写一个 `*.sim.json` 指向这些 AWL，声明扫描顺序与初值
3. `uv run python -m sim7200 gui --port 8080` 单步跑、看位变化
4. 逻辑调通后回 Micro/WIN SMART 用真实地址重建，走五关验证

**必须说清的边界**：

- **指令子集**：没有 `TOF/TONR`、计数器、比较/算术族、`ATCH/ENI/DISI` 中断、HSC/PTO/PWM、GET/PUT、PID —— 真实工程里这些一多，它就跑不全。
- **不认 `.smart`**：只吃导出的 AWL 文本，不解析工程；符号表、系统块、数据块都不参与。
- **扫描周期语义未与真机比对**：边沿存储位、定时器时基刷新、首次扫描位等细节未验证，**不能拿它的结果当 SMART 真值**。
- **许可与维护状态**：README 未写许可协议，仓库极新（0 star、1 fork），**许可=待确认**，别往生产流程里塞。
- 它适合"逻辑思路 + 扫描顺序"演练，不适合验收。

**推荐用法**：阶段 2–3 拿它跑自己写的 AWL 片段，看"输入变 → 位怎么翻"；一到定时器/中断/通信就换回真机或 Micro/WIN 的监控表。别把它当仿真验收工具。
