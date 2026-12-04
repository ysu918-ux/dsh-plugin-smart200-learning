# GitHub 优化方向核实（2026-11-27）

本轮只做**一手核实 + 方向提炼**：读取仓库 README / LICENSE 正文 / commit 元数据 / 文件 blob SHA，未安装、未运行任何第三方工具，未把清单的转述当作上游原文。

## 一、快照标识与独立性判定

| 仓库 | 一手文件 blob SHA | 许可正文 | 最新 commit | 独立性 |
|---|---|---|---|---|
| `tia-forge/awesome-plc-ai` | README `a8eda9d0d0032410e882f66a1b39c4fbb94f2e15`；LICENSE `0e259d42c996742e9e3cba14c677129b2c1b6311` | CC0 1.0（清单内容）；其中链接资源各自许可 | `efd99e03a5988dba15f3c29198c7d02a76dfd335`（2026-11-19） | 单一维护清单；维护者自披露并列出自家商业产品 TiaLink（2 条），**不算多来源交叉印证** |
| `HeytalePazguato/plc-st-review` | README `f27a4be87e34073153cd33fb0ddc5bcdf3ed670e`；LICENSE `e21d1e0ade6a26b6272af0f1836cc4d831b4e77a`；`docs/check-limitations.md` `d231fa059a6d4ac761c5290e3284b7b50b1e1122` | MIT（Copyright 2026 Jorge Centeno） | `1f7730d01656c53b4619a93dee95f83b31bc9981`（2026-06-09，v1.0.3） | 单一作者项目，非镜像；与本机任何已登记工具无 blob 重合 |

其余搜到的候选（`clei32879-gif/electrical-copilot`、`lingtongxinyv/PLC-AI-Agent`、`Maidamai/smart-s7-connector`、`cyheng/s7-200-smart-mcp` 等）本轮**只拿到仓库元数据，未读一手源码与许可正文**，一律标"待确认"，不作为本版方向依据。

## 二、核心发现

1. **`plc-st-review` 是确定性 linter，不是 LLM 审查器**。它用 tree-sitter 解析 IEC 61131-3 Structured Text，建符号表后由独立检查模块产出结果；README 明确 "No LLM is involved. Findings are deterministic."，并给出四条属性：可复现、可审计、可气隙部署、源码不出本机。这与 `smart200-lint` 的设计方向一致，但我们此前没有把这四条写成方法论。
2. **它给每条规则写了"能抓什么 / 不能抓什么"**，并声明全局限制"没有流分析，不知道变量运行时值"，以及 "A check that doesn't fire isn't necessarily a sign that the code is fine"。这是本轮最值得迁移的做法：我们的规则此前只有来源和严重度，没有能力边界。
3. **`awesome-plc-ai` 的接入前清单**六条与我们六关清单高度重合；其中 "warnings as errors" 和 "proposal/diff over write + dry-run/rollback" 两条是我们治理文本里较弱的部分。它也把 `Smart200-MicroWIN-MCP` 标为 Source-available（无开源许可），与 `references/ai-agent-governance.md` 的既有判定一致。

## 三、可迁移方向（按优先级）

| # | 方向 | 价值 | 成本 | 本版动作 |
|---:|---|---|---|---|
| 1 | 规则限制清单：逐条写 Catch / Doesn't catch，并声明无流分析 | 高 | 低 | **已实现**：`references/rule-limitations.md` |
| 2 | 确定性四属性写入治理：可复现 / 可审计 / 可气隙 / 源码不出本机 | 高 | 低 | **已写入**规则限制页的全局段，治理页不重复展开 |
| 3 | `EDGE_TRIG_REUSED` 思路：同一边沿条件被多处 EU/ED 复用 | 中高 | 中高 | **4.7.0 已澄清并转向**：官方 FAQ 说明每条 EU/ED 各有隐含存储位，"同一条件出现在多个网络"本身不是该提案描述的风险；真正风险是含 EU/ED 的子程序被多次 CALL。原提案按原义关闭，改为 `sweep_projects.py` 的跨块人工复核候选，不新增 lint 规则 |
| 4 | `TIMER_PT_ZERO` / `COUNTER_PV_ZERO`：PT/PV 为 0 | 中 | 中 | 列候选：SMART STL 的 PT/PV 语义与 ST 不同，需对照官方表后才可落地 |
| 5 | before/after AST 差异审查（签名漂移、常量变更） | 中 | 高 | 暂不采纳：SMART 工程是二进制、AWL 导出非 Git 友好文本，缺稳定 before 状态 |

## 四、明确不采纳

- **不把 IEC 61131-3 ST 规则直接套到 SMART STL**：ST 是结构化文本，STL/AWL 是语句表，规则编号与语义不能跨语言映射；只迁移方法论，不迁移规则条目。
- **不引入商业工具**：TiaLink、PLCs.ai、T-IA Connect 等闭源或按项目收费，与本包"零成本 + 可离线 + 不联网下载"边界冲突。
- **不把 Source-available 仓库当开源依赖**；清单里的 star 数是 2026-10-15 的流行度提示，不是质量分，本轮未用 API 复核当前星数。
- **不给镜像仓库重复计数**，沿用 `references/ai-agent-governance.md` 的三级判定。

## 五、证据纪律

本页所有事实均来自上面列出的 blob SHA 对应文件；star 数、许可与厂商事实若来自清单，按清单核实日期表述，不冒充本轮实测。未连接 PLC、未下载软件、未安装第三方工具。
