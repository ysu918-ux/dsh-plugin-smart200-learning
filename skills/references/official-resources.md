# 权威资料源（西门子官方 + GitHub）

联网核实日期：2026-11-26。链接失效时优先到西门子工业支持中心站内搜索文档标题/文档号，而不是信任第三方镜像。

## 西门子官方：软件与手册

| 资源 | 链接 | 说明 |
|---|---|---|
| 软件/固件兼容矩阵 | https://www.ad.siemens.com.cn/download/materialaggregation_5149.html | 先按完整订货号核对V2、G1 V3.0、G2 V3.1～3.3；原页部分条目冲突见官方专题，不以最新软件一刀切 |
| STEP 7-Micro/WIN SMART V3.0 安装包（历史版本） | https://w2.siemens.com.cn/smart/file/STEP_7_MicroWIN_SMART_V3.0.0.0_2.zip | 仅登记既有版本入口；.smartV3不能证明G2硬件，不默认推荐下载此版 |
| S7-200 SMART G2 系统手册 | https://www.ad.siemens.com.cn/download/documentdetail_18345.html | 文档编号20260113，2026-01-13，23MB；核对修订与目标G2版本，不宣布永远最新 |
| S7-200 SMART V3.0 系统手册（中文） | https://support.industry.siemens.com/cs/document/109978364/ | 文档号109978364；按目标硬件/固件适配，与G2资料分开 |
| 产品手册 V3.0（PDF） | https://w2.siemens.com.cn/smart/file/S7-200_SMART_system_manual_zh-CHS_1.pdf | 硬件选型与参数 |
| V2.8.2.1 软件下载页 | https://www.ad.siemens.com.cn/download/documentdetail_18047.html | 老项目维护用 |
| V2.7 及历史资料汇总帖 | https://wap.siemens.com.cn/club/bbs/postStory/1783203.html | 老版本软件、产品样本 |
| S7-200 SMART 产品页面 | https://w2.siemens.com.cn/smart/Product/S7 | 持续更新入口 |
| 下载中心（产品筛选） | https://www.ad.siemens.com.cn/download/filter?productTypeId=7759 | 按产品号 7759 筛 S7-200 SMART 全部文档 |
| 西门子下载中心首页 | https://ad.siemens.com.cn/download/ |  FAQ、样本、接线、通信案例 |

## 西门子官方：结构化学习路径

- PLC 编程专题门户：https://www.ad.siemens.com.cn/topicportal/index_57.html
  分组：编程基础入门 / 编程指令与故障解析 / 通信与编程。含下列 1847 课程入口。
- 1847 工业学习平台（课程 ID）：
  - S7-200 SMART 跟我做：https://1847.siemens.com.cn/course/detail/1/17746/1019 — 硬件家族、基本功能、常用指令、软件流程、应用场景。零基础从这里开始。
  - 200 SMART 入门萌新：https://1847.siemens.com.cn/course/detail/1/17999/1049
  - 小白快速入门：https://1847.siemens.com.cn/course/detail/1/1811107/1019 — 硬件、系统块组态、下载与状态表监控。
  - 编程软件使用及调试：https://1847.siemens.com.cn/course/detail/1/1811202/3936
  - 编程指令概览（一）：https://1847.siemens.com.cn/course/detail/1/1811205/1027
  - 编程指令概览（二）：https://1847.siemens.com.cn/course/detail/1/1811206/3540
  - 编程技巧详解：https://1847.siemens.com.cn/course/detail/1/17565/3195 —  PLC 执行逻辑、上升沿失效、定时器/计数器不动作、指针批量赋值、极值查找、顺序控制。对应本地阶段 1–2 之后的提升。
  - 拥有属于自己的指令：https://1847.siemens.com.cn/course/detail/2/1809661/17322 — 子程序调用原理与库封装。
  - 基本库 LBC：https://1847.siemens.com.cn/course/detail/2/1810866/1810503
  - 跟我学/跟我做之通信功能：https://1847.siemens.com.cn/course/detail/1/17748/1055 — 串口/以太网原理与配置、Modbus/USS/PROFINET、调试与常见问题。
  - 串口通信精讲：https://1847.siemens.com.cn/course/detail/1/17872/3370 — 自由口收发条件、Modbus RTU 主从、报文分析、USS。
  - 通信技巧详解：https://1847.siemens.com.cn/course/detail/1/18034/3051 — 自由口故障诊断、Modbus RTU 轮询方法。
  - Modbus RTU 通信实践：https://1847.siemens.com.cn/course/detail/1/1811213/3529
- V3.0 运动控制指令简介（MC_Power / MC_Reset / MC_Stop 与运动控制变量表）：https://www.ad.siemens.com.cn/download/materialaggregation_3784.html
- 常用指令库总览（官方标准库与转化库下载）：https://www.ad.siemens.com.cn/productportal/prods/s7-200-smart-portal/200smarttop/software/library/library_links/Library_links.html
  随软件自动集成：Modbus RTU Library、USS Library。可转化导入的 S7-200 库：Toggle、Clock_integer、Logic_operation、modulo、logo_function、real_compare、graycode、shutter_control、Counter_DINT、Frequency、scale、BCD、Sign operation、arc functions、Daylight_saving_time，以及 LGF 系列（算术平均、冒泡排序、数据转换、日期计算、边沿检测、随机整数、极值搜索）。
  注意：转化库的兼容性与功能性未在 S7-200 SMART 上充分验证，西门子不提供担保。
- S7-200 库导入 SMART 的方法：https://www.ad.siemens.com.cn/productportal/Prods/s7-200-smart-portal/200SmartTop/software/library/Imported_s7-200_library_to_SMART.html
- 常见指令库专题汇总：https://www.ad.siemens.com.cn/download/materialaggregation_144.html

## 本轮新增的官方专题（2026-11-26）

具体版本规则、排错动作及网页冲突见`references/official-techniques.md`，不是仅凭标题推荐附件。

| 专题 | 一手入口 | 用途 |
|---|---|---|
| G1/G2硬件对比 | https://www.ad.siemens.com.cn/download/materialaggregation_5485.html | 不把V3软件等同G2硬件 |
| G2 V3.1功能/迁移 | https://www.ad.siemens.com.cn/download/materialaggregation_4026.html | 按版本看迁移、Trace及新增能力 |
| SR24 G2 V3.3 | https://www.ad.siemens.com.cn/download/materialaggregation_5620.html | 16PID、8HSC、PROFINET资源限定到该代 |
| PROFINET概述 | https://www.ad.siemens.com.cn/download/materialaggregation_567.html | 传统V2.4控制器/V2.5 I-device，过程映像 |
| HSC/PROFINET V3.2移植 | https://www.ad.siemens.com.cn/download/materialaggregation_5590.html / https://www.ad.siemens.com.cn/download/materialaggregation_5589.html | 打开仍可改MLFB/目标固件；移植后复核 |
| 定时器 | https://www.ad.siemens.com.cn/download/materialaggregation_439.html | T号、类型、时基、刷新与重复调用 |
| HSC | https://www.ad.siemens.com.cn/download/materialaggregation_464.html | 输入资源、微秒/毫秒滤波与倍频 |
| PID G2迁移 | https://www.ad.siemens.com.cn/download/materialaggregation_5486.html | 传统8/新G2 16、调用参数变化 |
| 数据日志 | https://www.ad.siemens.com.cn/download/materialaggregation_533.html | 固件V2.0已有；EEPROM循环覆盖/上传清除 |
| Trace增强 | https://www.ad.siemens.com.cn/download/materialaggregation_3829.html | V3.3采样、任务和存卡/覆盖边界 |
| G2 PROFINET拓扑 | https://www.ad.siemens.com.cn/download/materialaggregation_5625.html | V3.2拓扑替代向导；原页笔误保留 |
| G2 V3.2运动预算 | https://www.ad.siemens.com.cn/download/materialaggregation_4074.html | 总轴/物理轴/IRT周期/HSC6、7与编码器轴共享资源 |
| G2 V3.2新功能概述 | https://www.ad.siemens.com.cn/download/materialaggregation_4050.html | 2026-08-26；仅ST32固件V3.2、不可降级、IRT轴限制、8条新指令、项目打包、RUN模式编辑 |
| 模拟量编码FAQ | https://www.ad.siemens.com.cn/download/materialaggregation_113.html | 传统4～20mA=5530～27648、温度编码与滤波/精度 |
| 硬件诊断/AM06实例 | https://www.ad.siemens.com.cn/productportal/Prods/s7-200-smart-portal/200SmartTop/in_out/Diagnose/diagnose.html / https://www.ad.siemens.com.cn/productportal/Prods/s7-200-smart-portal/200SmartTop/in_out/Diagnose/diagnose_example.html | LED/PLC信息/SM交叉核对，报警字分字段，传统地址不套G2 |
| 中断指令与例程 | https://www.ad.siemens.com.cn/productportal/Prods/s7-200-smart-portal/200SmartTop/programming/Interrupt.html | DISI仍排队、DTCH/CLR_EVNT区别；SMB34初始化与库持续调用不同 |

新增进阶解释与练习见`references/official-advanced.md`；部分页提示登录全文，只引用已读正文。DSH工程候选及Snap7纯Python/Partial支持与验收分层，见`references/github-data-tools.md` §8/9。

Modbus Master、传统PID向导/FAQ/自整定的确切门户URL和三个官方.smart例程入口在官方专题中登记。仅阅读正文与登记附件，本轮未下载/运行；部分正文或附件要求登录，公开可读不等于全部免登录，也不等于开源许可。

## GitHub / 开源生态

区分**第三方工程工具**、**存储区通信库**与**其他PLC平台的官方库**。第三方SMART工具可做V2离线分析/V3引擎导出，见`references/mcp-and-binary.md`；不能继续说所有项目都只做通信。

本轮未找到西门子官方SMART完整工程解析/仿真项目，但不能凭siemens组织的pinned项目断言官方无任何PLC库。官方SIMATIC AX的S7-1500轴库LAxisCtrl是反证；不适用于SMART、安装涉及registry登录且许可为复合条款，本轮不安装。来源与边界见`references/github-data-tools.md`和`references/evidence-ledger.md`。

| 项目 | 链接 | 用途与提醒 |
|---|---|---|
| kevensun/s7-200smart | https://github.com/kevensun/s7-200smart | 中文项目，含 `200smart.py`、`S7-200smart点表范围.txt`、网关源码与 `.smart` 样例。10 stars / 17 forks，2018 年后未更新。看点是点表范围与网关实现思路。 |
| CPCIV/s7-200smart | https://github.com/CPCIV/s7-200smart | 上述项目的 fork，作者同时 fork 了 python-snap7 与 HslCommunication，适合对照看同一协议的不同封装。 |
| gijzelaerr/python-snap7 | https://github.com/gijzelaerr/python-snap7 | 本次仓库及本机版本3.6.0为纯Python，MIT；SMART支持矩阵列Partial，未见SMART实测验收行。模式3为S7Basic连接类型；接口与固件需验证，详见数据工具专题§8。 |
| Snap7历史C库 | https://github.com/snap7/snap7 | 旧版生态参考，不再称当前python-snap7 3.6.0必要的原生底层。 |
| dethier/ghsl / gentlman2006/HslCommunication | https://github.com/gentlman2006/HslCommunication | C# 工业物联网通信框架，支持西门子/三菱/欧姆龙/Modbus 等，适合做上位机。 |
| GitHub snap7 topic | https://github.com/topics/snap7 | 持续发现 PLC 数据采集、SCADA、Node-RED 相关项目。 |

新增四个通信项目：plcpeople/nodeS7、st-one-io/node-red-contrib-s7、pymodbus-dev/pymodbus、epsilonrt/mbpoll。已整理只读采集、点表、质量/过期、字序、API版本及许可证，详见`references/github-data-tools.md`；未安装，未证明SMART兼容。

AI工具治理与镜像识别：tia-forge/awesome-plc-ai（16★，CC0清单正文，维护方自述销售TiaLink，利益相关）、xzcnmb/PLC-AI-Assistant（与本机Smart200MCP同作者，证据状态标签与写操作审批范式）、HeytalePazguato/plc-st-review（MIT，ST确定性lint，只迁机制不迁规则）、humbertogamez23/open-ppi-bridge（GPL-3.0，经典S7-200，非SMART）。agentthink/dsh-automation-inspector的README与dsh-plc-decode字节相同；同日完成全树逐文件核验，46个文件的blob SHA、路径与大小全一致，已升级为A级内容镜像（确定），仍按一个独立来源计数，不推断谁复制谁或动机。逐项blob SHA、边界与落地决定见`references/evidence-ledger.md` §十一/§十二、`references/ai-agent-governance.md` §五/§八；均为文档与元数据核实，未安装未实测。

STL 静态检查原型（独立项目）的一手规则来源仅两页官方正文：定时器指令 https://www.ad.siemens.com.cn/download/materialaggregation_439.html 与中断指令及其例程 https://www.ad.siemens.com.cn/productportal/Prods/s7-200-smart-portal/200SmartTop/programming/Interrupt.html （均 2026-01-16）。G2 系统手册页（文档 18345，2026-01-13）本次静态读取只返回元数据，未取得指令正文，未据此写规则。原型 0.2.0 另取两页正文：计数器指令 https://www.ad.siemens.com.cn/productportal/Prods/s7-200-smart-portal/200SmartTop/programming/Counter.html （2024-01-10，C0–C255、PV 操作数、同号不可复用、0–32767）与优化使用定时器 https://www.ad.siemens.com.cn/download/materialaggregation_440.html （2026-01-16，多次调用子程序不能用定时器、BGN_ITIME/CAL_ITIME 替代）。项目只检查 STL/AWL 纯文本，不解析 .smart、不替代官方编译；详见 `references/static-check-prototype.md`。

**边界**：Snap7读存储区不等于读工程。V2可由已验证的离线工具/CLI读取；V3依赖Micro/WIN与引擎路径，不可用时再请求截图。旧项目星数、fork和平台声明是当时快照，不作当前维护状态或安全性的保证。

## 排错顺序（遇到问题时按此走）

1. 系统块：CPU 型号、IP/波特率/站号、保持区、脉冲输出、HSC 是否启用。
2. 物理层：接线、终端电阻、共地、屏蔽、24V 电源容量。
3. 参数一致性：主从双方波特率/校验/站号/IP/端口/寄存器基址。
4. 程序扫描：能流是否真的接通、沿指令是否被同一扫描周期吃掉、定时器时基。
5. 监控证据：优先只读状态表、程序状态、经授权的报文采集；把Done/Error、质量与最后成功时间一起判断。强制输入/输出不是只读监控，现场实施前须确认安全状态和授权。第三方工具安装与许可另行核对。
6. 最后才怀疑硬件损坏。
