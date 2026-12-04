# STL 静态检查原型（独立项目登记）

本页只登记一个**独立于本技能包**的项目，不把它写成包内能力，也不声称本包能做静态检查或官方编译。

## 一、项目位置与状态

- 路径：`C:/Users/Administrator/Desktop/Smart200skill/smart200-lint/`（原型 0.4.0）
- 内容：`README.md`、`rules.json`、`lint.py`、`tests/`（构造样例 + `run_tests.py` + `crosscheck_engine.py` + `m001_engine_check.py` + `real_project_sweep.py`）
- 状态：确定性文本检查原型；未安装为工具、未连接 PLC。**0.3.0 与 `POU_IsValidNet` 交叉核对 4/4 一致；0.4.0 在 25 个真实工程上做规模扫描并按结果修正误报，M001 引擎真值 3/3 一致**（见 §五/§六），但本机 COMPILE 通道不可用，仍不等于官方编译通过。

## 二、一手来源（本版四页官方正文）

| 来源 | 页面 / 日期 | 取用要点 |
|---|---|---|
| `SRC-TIMER` | https://www.ad.siemens.com.cn/download/materialaggregation_439.html ，2026-01-16 | V2.8及以下 T0–T255 / V3.0 T0–T511；类型-时基-T号表；同一 T 号不可同时 TON 与 TOF；100ms 每扫描只执行一次；PT 有效操作数；T7 只能作 TONR；子程序条件调用造成定时器/计数器重叠 |
| `SRC-INT` | https://www.ad.siemens.com.cn/productportal/Prods/s7-200-smart-portal/200SmartTop/programming/Interrupt.html ，2026-01-16 | ATCH/ENI/DISI/DTCH/RETI/CLR_EVNT 语义；INT 0–127；EVNT 按 CPU 范围（CR40 与 SR/ST 不同）；中断初始化用 SM0.1 且只一次 |
| `SRC-CT` | https://www.ad.siemens.com.cn/productportal/Prods/s7-200-smart-portal/200SmartTop/programming/Counter.html ，2024-01-10 | CTU/CTD/CTUD；C0–C255；PV 有效操作数；同一 C 号不可分配给多个计数器；计数范围 0–32767；多次调用子程序不能使用计数器 |
| `SRC-TIMER-OPT` | https://www.ad.siemens.com.cn/download/materialaggregation_440.html ，2026-01-16 | 子程序多次调用时不能使用定时器；可用 BGN_ITIME/CAL_ITIME 对位信号计时 |

G2 系统手册页（文档 18345，2026-01-13，23MB）本次静态读取只返回元数据，未取得指令正文，故未据此写规则。规则表逐条带来源与原文摘录，见项目内 `rules.json`。

## 三、规则与严重度

| ID | 严重度 | 检查 |
|---|---|---|
| T001 | ERROR | TON/TOF/TONR 的 T 号与类型、目标版本匹配 |
| T002 | ERROR | 同一 T 号同时用于 TON 与 TOF |
| T003 | WARN | 100ms TON/TOF 出现多次（仅该 T 号确可作为 TON/TOF 时计入） |
| T004 | ERROR | PT 操作数是否在官方表2允许形式内 |
| T005 | INFO | PT 为常数 0 时提示人工确认（4.6.0；未做真机验证） |
| C001 | ERROR | 计数器编号是否超出 C0–C255 |
| C002 | ERROR | 同一 C 号分配给多个 CTU/CTD/CTUD |
| C003 | ERROR | PV 操作数是否在官方允许形式内 |
| C004 | ERROR | PV 常数是否超出 0–32767 |
| C005 | INFO | CTU/CTUD 的 PV 为常数 0 时提示人工确认（4.6.0；CTD 不覆盖，未做真机验证） |
| I001 | ERROR | ATCH 事件号是否超出目标 CPU 范围 |
| I002 | ERROR | 中断例程编号是否超出 0–127 |
| I003 | WARN | 有 ATCH/ENI 但全文无 SM0.1 初始化条件 |
| I004 | INFO | DISI 不清空队列，清空需 CLR_EVNT |
| G001 | WARN | 同一 SBR 被 CALL 多次，需人工确认扫描重叠 |
| G002 | INFO | 未纳入规则集的助记符，只提示不判错 |
| G003 | INFO | 多次调用子程序且全文仍有定时器/计数器时，提示 BGN_ITIME/CAL_ITIME 路径 |
| M001 | ERROR | `NETR`/`NETW` 是经典 S7-200 专属、SMART 不支持（以太网改 GET/PUT）；来源为引擎实测笔记，已用本机 POU_IsValidNet 一手复核 |

用法：`python lint.py sample.stl --version v2|v3 --cpu sr_st|cr40 [--json]`。退出码 0 无 ERROR、1 有 ERROR、2 输入或规则错误；WARN/INFO 不影响退出码。

## 四、边界（回答时必须一起说明）

- 输入是 STL/AWL **纯文本**，不是 `.smart` / `.smartV3` 二进制；**不解析工程、不检查 LAD 图形**。
- 不是官方编译器：本版规则集不完整，未知助记符只报 INFO；不得据"零诊断"声称程序可执行或已通过官方编译。
- 未覆盖 V3.3 新增的 IEC 定时器、双字计数器、沿指令等未经本次核实的语法。
- 不写 PLC、不下载、不强制、不启停；与 `ai-agent-governance.md` §七的"编译门"不是同一层，不能代替官方编译。
- 与 `plc-st-review` 的区别：后者是 IEC 61131-3 结构化文本工具，**不能用于 `.smart`**；本原型只处理 SMART 语句表文本，两者规则互不迁移。

## 五、验证记录与引擎交叉核对

8 项构造用例全部通过（原 5 项 + 计数器合法/非法 + 多次调用子程序），含逐字节确定性断言，退出码 0。历史修正：`T7` 是 TONR 专用 1ms 号，误用于 TON 时由 T001 报告，不再按 100ms 定时器重复计入 T003。

**0.3.0 起做了真实引擎交叉核对**（`tests/crosscheck_engine.py`）：从空白模板复制独立工程、导入 AWL 块，问软件自己的 `POU_IsValidNet`（引擎脚本第 3 关 VALIDATE），4/4 一致：

| 对照块 | lint 判定 | 引擎 VALIDATE |
|---|---|---|
| 合法 TON T37 + 比较指令 | 无 ERROR | 网络有效 |
| 一个网络两条 rung | 无 ERROR（网络结构不属 lint 维度） | 网络无效 |
| T7 用于 TON | T001 ERROR | 网络无效 |
| C256 越界 | C001 ERROR | 网络无效 |

核对中新增两处解析修正：① AWL 块头/`BEGIN`/`END_*` 结构行不再误报 G002；② `LDW>=` 等带比较后缀的助记符被正确识别，不再截成 `LDW` 误报。

**交叉验证的三条实测边界，回答时一并说明**：

- 本机 COMPILE 通道不可用：原样空白模板编译也 `ret=-1`，引擎日志 `compile=00000000`（函数指针空）。故以 VALIDATE 为真值，**不用 COMPILE 报告通过**。
- 引擎自带 `stlcheck` 对**无 Tab 缩进的 AWL** 有盲区（两 rung 无效网络被其判为合法）；本包不复制该结论，引擎真值取 VALIDATE。
- 只注入脚本自己启动的独立实例，跑完即杀；用户正编辑的窗口（本次 `MWSmartV3.exe`）全程未注入、未改动。不写客户工程、不连 PLC。依赖不可用时脚本以退出码 3 明确降级，不输出 PASS。

## 六、真实工程规模验证（0.4.0）

`tests/real_project_sweep.py` 对 `D:/PLC` 的真实 `.smart` 工程做只读扫描（工程副本 + 独立引擎实例导出 AWL），**25 个工程全部导出成功**。这是 lint 首次跑在真实工程而非构造样例上。

- **"无界面"的实际边界**：脚本自启的独立实例底层是 `subprocess.Popen([MWSmart.exe, 工程])`，是真实软件进程、有窗口，只是脚本自启自关、不碰用户实例——属自动化，不是无头。`smart200_mcp/container.py` 可离线 zlib 解包 V2 工程，但解出的是二进制指令流，不是可 lint 的 AWL 明文；V3 工程加密不可离线解。因此**要拿到可 lint 的 AWL 文本必须经引擎导出进程**，没有纯 CLI 路径。
- **修改前基线（0.3.0）**：25 工程共 347 条诊断，ERROR 1 / WARN 6 / INFO 340；INFO 几乎全是 G002 误报，高频词为 EU(82)、END_VAR/VAR 等声明段(118)、LRD/LPS/LPP(83)、MOVB/MOVW/MOVD(29)、OLD/ALD/RLB(10)。证明 0.3.0"已知助记符"集合过窄。
- **0.4.0 修正**：把引擎实测合法集合（`_LOGIC_ONLY`/`_STANDALONE`）与真实工程中观测到的官方基础指令（传送/移位/高速计数/跳转等）纳入已知，变量声明段（VAR/END_VAR 等）作为声明语法过滤，不再报 G002。**25 工程全量复扫（同一批）**：G002 归零、未知助记符清单为空；剩余 ERROR 1（I001）+ WARN 6（G001×5、I003×1）+ INFO 4（G003×4）。对比基线 INFO 340→4（-98.8%），ERROR/WARN 全部保留，误报清除且实质命中未误删。
- **实质规则在真实工程中命中**：I001（事件号越界 1 次）、I003（缺 SM0.1 初始化 1 次）、G001/G003（多次调用子程序 5/4 次）。
- **M001 一手核实**：`tests/m001_engine_check.py` 用本机 `POU_IsValidNet` 确认 NETR/NETW 判网络无效（`invalid=[1]`）、GET 对照有效，3/3 一致。

## 七、CLI 前端与无可见窗口边界（0.5.0）

4.2.0 起 `smart200ctl.py` 与 `lint.py`/`rules.json` 已随技能包发布在 `scripts/`，完整能力矩阵、换机依赖与用词纪律见 `references/headless-cli.md`。以下保留 0.5.0 原始实测记录。

独立项目新增 `smart200ctl.py` / `smart200ctl.cmd`。`lint` 子命令是**真纯 CLI**；`export/check` 是**CLI 外观 + 引擎自动化内核**，报告明确写 `pure_cli=false`。

- 一条命令完成“复制工程 → 隔离实例导出 AWL → lint → `VALIDATE` → JSON/MD 报告”。本机空模板 `check` 实测 PASS：导出块非空、lint 0 诊断、引擎 `completed=true / all_valid=true`。
- 窗口隐藏三路径实测：① `SW_HIDE`+`CREATE_NO_WINDOW` 仍短暂出现；② 私有桌面 `lpDesktop` 对 MWSmart 无效（窗口仍在用户桌面，诊断脚本 `tests/debug_desktop.py` 留证）；③ WinEvent `CREATE/SHOW` 钩子 + 10ms 轮询无条件隐藏，最终可见窗口 0。
- `tests/test_hidden_ui.py` 功能性 5/5 通过，但如实记录 `startup_flash_detected=true`：启动瞬间仍可能闪一帧。准确表述是**启动后隐藏的自动化流水线**，不是零闪现、不是无 GUI 进程、不是纯 CLI。
- 零闪现若要做，需要进程内 CBT/ShowWindow 钩子 DLL，比现有引擎注入更深，版本与合规风险更高，本版明确不做。

## 八、包内批量扫描入口（4.3.0）

0.4.0 独立项目的 `tests/real_project_sweep.py` 能力已随包落地为 `scripts/sweep_projects.py`：复用 `smart200ctl` 的隐藏启动补丁，对工程副本逐个导出 AWL 再跑 lint，汇总规则/严重度/未知助记符并写 JSON。默认 `--root D:/PLC`，用 `--limit/--offset` 控制批次，缺引擎退出码 3。

本机冒烟：`--limit 2` 两个真实工程 2/2 成功、0 诊断、最终可见窗口 0。4.5.0 又用包内脚本跑完 `--limit 25 --offset 0`：25/25 成功，ERROR 1 / WARN 6 / INFO 4，与 4.0.0 历史基线逐项一致，G002 零命中，详见 `references/evidence-ledger.md` §20（2 工程冒烟仍见 §18）。**不要把它和 `scan_projects.py` 混用**：后者只按文件名分类，不读取程序内容。

## 九、规则限制清单（4.4.0）

本版（4.4.0）为当时的 16 条规则逐条补上"抓什么 / 不抓什么"（现已增至 18 条，以 `scripts/rules.json` 为准），见 `references/rule-limitations.md`。核心声明：**规则没触发不等于程序没问题**——无流分析、不跨块建符号表、不是官方编译。全局限制与确定性四属性（可复现 / 可审计 / 可气隙 / 源码不出本机）一并登记。

方法论来自一手核实的 `plc-st-review`（MIT，IEC 61131-3 **Structured Text** 检查器），但只迁移写法，不迁移其 ST 规则条目；仓库快照、许可与不采纳清单见 `references/github-directions-2026-11-27.md`。边沿复用与 PT/PV=0 列为待验证候选，尚未成为规则。

## 十、包内 golden 回归门禁（4.5.0）

流程文档阶段 D2 此前只在独立项目有覆盖，技能包缺这一关。本版把 `smart200-lint` 0.5.0 的 9 项构造用例与确定性检查搬进包的 `tests/`：`python tests/run_golden.py` 断言退出码、规则 ID 集合、严重度计数，并核对相同输入逐字节一致。本机实测 **10/10 通过**，纯文本 lint、不启动引擎、不连 PLC。

`scripts/package_check.py` 的 C10 只核对回归入口与 golden 声明的样本是否随包齐全（`tests/run_golden.py`、`.stl` 样本、`tests/test_cross_block.py`），不执行测试。边界说清：回归只防退化，**不替代** `POU_IsValidNet` 引擎真值与真实工程复扫；改 `lint.py`/`rules.json` 后必须先跑 golden，再谈引擎核对或批量扫描。4.6.0 新增零预设样本后为 10 项用例 + 1 项确定性检查（11/11）；4.7.0 另有跨块候选回归 2/2。

## 十一、PT/PV 零预设提示（4.6.0）

4.4.0 列为候选的 PT/PV=0 现在落地为 **T005 / C005，严重度 INFO**，不是 ERROR：

- 官方正文（2026-11-27 重新读取）：定时器页写"当前值等于或大于预设时间时，定时器位接通"，并建议"要确保最小时间间隔，请将预设值 (PV) 增大 1"；计数器页写"当前值 >= 预设值时，计数器位接通（CTU/CTUD）"与"计数器计数范围为 0～32767"。据此只能说**零预设值得人工确认**，不能声称官方禁止 0。
- 本机只读 `smart_mcp_cli.py check-stl` 对含 `TON T37, 0` 与 `CTU C5, 0` 的样本返回 `valid=true / invalid_count=0`；该结论来自第三方引擎的 `stlcheck`，**不是西门子官方编译，也不是真机运行验证**。
- C005 只覆盖 CTU/CTUD：CTD 的 PV 是装载值、置位条件是"当前值=0"，语义不同，不套同一条提示。变量 PT/PV 运行时为 0 的情况不在静态检查范围。
- 证据与验证层登记见 `references/evidence-ledger.md` §21；逐条能力边界见 `references/rule-limitations.md`。

## 十二、边沿复用澄清与跨块候选（4.7.0）

官方《子程序调用的常问问题》（2026-01-16）第 3 问明确：每条 EU/ED 指令都隐含一个布尔存储位；同一条沿指令所在子程序被多次 CALL 时，多个调用共享该存储位，沿逻辑会失效。由此：

- `EDGE_TRIG_REUSED` 原提案（"同一条件被多处 EU/ED 复用"）按官方语义**关闭**：不同网络的 EU/ED 各有自己的存储位，不构成该提案描述的风险。
- 真正风险改由 `scripts/sweep_projects.py` 0.2.0 以**跨块候选**输出：含 EU/ED 的块被 CALL 超过一次，报告 `cross_block_candidates`，带块名/CALL 次数/沿指令计数；不是 lint 规则，也不是错误判定。
- 逐块 lint 看不到主程序的 CALL 次数，因此这件事不进 `lint.py`；`tests/test_cross_block.py` 2/2 验证候选识别与零候选，不启动引擎。证据见 `references/evidence-ledger.md` §22。
