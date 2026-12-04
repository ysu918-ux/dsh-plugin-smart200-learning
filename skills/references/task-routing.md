# 任务路由与证据规则

借鉴MIGO-OvO/plc-skill的vendor-neutral/vendor-aware分层方法，按SMART实际平台修正。外部架构只作方法参考，不复制其他厂商指令。出处见evidence-ledger.md §七；本文件规则于2026-11-26统一到3.3.0。

## 一、先分类，再加载最窄资料

| 分类 | 判据 | 路由与动作 |
|---|---|---|
| A 学习路径 | 怎么学/从哪开始 | learning-path.md，先确认硬件/软件，再给阶段0～6的前三步 |
| A2 无硬件练习 | 仿真/没真机 | simulators.md；通用教学仿真与官方PID对象模型都不能冒充完整SMART软件仿真器 |
| B 例子定位 | 有没有XX例子 | project-index.md + scripts/scan_projects.py；只读定位不整理/删除用户资料 |
| C 指令概念 | 定时器/HSC/PID等 | official-techniques.md；运动预算/模拟量诊断/中断细节走official-advanced.md；给原理、版本、最小练习、验证方法 |
| D 逻辑生成 | 帮写程序 | 明确I/O、时序和停止/复位；给梯形图文字模板或经依赖验证的工程路径，不凭空造二进制 |
| E 排错 | 编译过不动/通信不通 | 分观察和假设；官方专题 + mcp-and-binary.md验证层；先查资源/调用/地址，不盲目改参数 |
| F 工程读改 | 读工程/改块 | 先scripts/check_smart_mcp.py；V2可用CLI离线读，V3经引擎，能力以实际工具结果为准 |
| G 越界 | TIA/SCL/其他品牌/安全认证 | 指出范围并转对应平台；普通PLC逻辑不替代安全回路或认证 |
| H 版本迁移 | MLFB/固件/打开/迁移/G1/G2 | official-techniques.md §1/9；保留源工程，不将组态目标变化当现场刷固件 |
| H2 版本能力核对 | 这台/这代支持不支持某功能、能不能用某软件组态、某上限是多少 | **先跑 `scripts/version_check.py`**（数据在 `version_matrix.json`，说明见 version-matrix.md）；只答支持/不支持/待确认三种。同一订货号跨多代（`6ES7288-1ST32-0AA0` 在 V3.1/3.2/3.3 都有）必须补固件才能定代，否则待确认；官方页面互相矛盾时也答待确认，不替官方选一个 |
| I 数据采集 | nodes7/Node-RED/Modbus点表 | github-data-tools.md；地址、质量、过期、字序、API版本与许可，不默认SMART兼容 |
| J 工具接入治理 | AI/MCP工具评审、第三方可信度、许可、镜像判定、经典S7-200与SMART区分 | ai-agent-governance.md；六关清单§七、镜像三级判定§八、报告模板§九；先只读后写、镜像不翻倍、未安装未实测标待确认 |
| K STL文本静态检查 / 无界面 CLI / 批量扫描 / 规则边界 | 语句表文本预检、规则一手来源、纯 CLI 边界、真实工程命中统计、规则能力限制 | static-check-prototype.md + headless-cli.md + rule-limitations.md + evidence-ledger.md §18；文本 lint 真 CLI，工程导出/批量扫描是 CLI 外观/引擎内核；scan_projects.py 只按文件名分类，sweep_projects.py 才导出 AWL；改规则后跑 tests/run_golden.py 防回归；规则没触发不等于没问题，不替代官方编译、不宣称零闪现 |

平台混用先纠正：“博途的SMART”“SCL写SMART”“三菱Y点当SMART输出”等不能默默合并。关键词粗筛可能误触发，加载后仍须检查实际平台和任务。

## 二、证据优先级

1. 匹配完整CPU订货号、固件和组态软件的西门子系统手册/发行说明/参数资料。
2. 同版本官方技术专题与FAQ，保留网页自身冲突及公开访问边界。
3. 本包references的已核实摘要与本机工具实测记录；注意其时间、样本和验证层。
4. PLCopen/IEC通用概念、官方课程及本地工程练习方法，不越过SMART具体语义。
5. 第三方一手README/源码/许可证，仅在其平台与版本范围内引用；社区博客只作排错线索。

官方与本包冲突，以匹配目标的官方依据为准，不用“G2手册永远比V3手册优先”替代适配判断。官方不同页冲突时记录差异，等待MLFB/发行说明确认，不自行合成一个数。本包不存在templates目录；练习方法来自learning-path.md和project-index.md登记的本地项目。

## 三、证据标签与验证层

- 确认事实：官方正文/当前工具结果明确支持，附版本和来源。
- 文档判断：根据资料整理的推理或排错顺序，不冒充官方原文。
- 假设：信息不全时的临时前提。
- 待确认：需要工程、现场、硬件或版本资料进一步确定。

分开报告“资料可读”“依赖可导入”“服务启动/枚举”“实际工程读取”“保存/完整性”“原生编译/引擎有效”“真机行为”。前一层成功不能代替后一层。上游作者实测不能说成用户本机实测；CLI读到不能说MCP已挂载；读值不能说读到梯形图。

## 四、输入不完整

生成/改工程至少需要I/O、步序/时序、停止与复位、CPU完整型号/订货号、固件和软件版本。缺项先问或给明确占位符，不编地址。上位机采集另需协议、授权目标、点表、周期和质量要求。现场下载、启停、强制、写值、网络/驱动设置先让用户确认；方案不能屏蔽急停/限位作为常规步骤。

## 五、回答形态

先给结论和适用范围，再给最小可验证动作。排错用“现象A；假设B；验证C”，避免只说“应该是”。用小图或时序辅助概念教学，但不把通用图当厂商实际程序截图。无硬件可构造数据/通用逻辑测试，标记非SMART真机验证。

## 六、平台与工具分工

| 场景 | 去向 |
|---|---|
| SMART学习/版本/工程 | 本技能 |
| TIA S7-1200/1500 SCL/Openness | tia-portal-assistant等相应TIA技能，先确认本机存在 |
| 三菱MELSEC/GX Works2/3 | mitsubishi-plc-learning |
| 安全回路/SIL/PL认证/现场电气设计 | 具备相应资质的专业人员 |
| 外部SMART运行时 | mcp-and-binary.md +依赖闸；不随技能分发 |

索引入口：references/official-resources.md；核实与修正：references/evidence-ledger.md；新增专题：references/official-techniques.md、references/github-data-tools.md、references/ai-agent-governance.md、references/static-check-prototype.md。
