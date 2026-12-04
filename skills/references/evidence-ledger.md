# 外部资料证据台账（联网核实）

> 核实日期：2026-11-26。这是按《工程化技能编写流程.md》阶段 A「建证据台账」产出的版本。
> 用途：①给外部说法留可核查出处；②记录有限检索范围内的未发现项及后续反证，不能把搜索未发现升级成全局不存在。版本/星数/访问状态是历史快照。3.3.0最新修正见§九。
> 规则：只记实际访问/核实过的一手来源；二手博客只作线索，不作依据。`official-resources.md` 是精简索引，这里留核实过程。

---

## 目录

- 一、本轮新增的官方发现
- 二、有限检索结论（已按后续反证修正）
- 三、GitHub 生态盘点（2026-11-26）
- 四、对技能包的落地决定
- 五、检索式留档（下次按同样口径复核）
- 六、GitHub 上真正的 Smart200 技能/工具（2026-11-26 第二轮，重大修正）
- 七、GitHub 上的 SKILL.md 形态 PLC 技能包（2026-11-26 第三轮）
- 八、教学仿真器（2026-11-26 第四轮，补"无硬件练习"缺口）
- 九、3.3.0新增官方专题与通信资料（2026-11-26）
- 十、GitHub接入后补查 → 3.4.0（2026-11-26）
- 十一、GitHub 第五轮：AI 工具治理与镜像识别 → 3.5.0（2026-11-26）
- 十二、逐文件镜像核验与接入清单 → 3.6.0（2026-11-26）
- 十三、STL 静态检查原型（独立项目）→ 3.7.0（2026-11-26）
- 十四、STL 检查器规则扩展 → 3.8.0（2026-11-26）
- 十五、引擎真值交叉核对与 AWL 块支持 → 3.9.0（2026-11-26）
- 十六、真实工程规模扫描与 G002 误报修正 → 4.0.0（2026-11-26）
- 十七、无界面/纯 CLI 边界复核与 smart200ctl → 4.1.0（2026-11-27）
- 十八、包内批量扫描与证据复现（4.3.0）
- 十九、GitHub 优化方向核实（4.4.0）
- 二十、包内脚本 25 工程全量复现（4.5.0）
- 二十一、PT/PV 零预设候选的核实与落地（4.6.0）
- 二十二、边沿复用候选的澄清与跨块扫描（4.7.0）
- 二十三、V3 工程离线可解性复核与 G2 V3.2 新指令（4.8.0）
- 二十四、点表导出与引擎侧只读 CLI（4.9.0）
- 二十五、跨块体检（5.0.0）
- 二十六、SIM7-200 与引擎闪窗根因（5.1.0）
- 二十七、V2 `.smart` 离线解包（5.2.0）
- 二十八、符号表离线体检（5.3.0）
- 二十九、离线取 CPU 型号与固件（5.4.0）
- 三十、V3 类型库与 FB 接口离线提取（5.5.0）
- 三十一、整库离线盘点：为什么"不导 AWL"也能盘清一库工程（5.6.0）
- 三十二、块体尺寸：离线判断"哪个块被改过"（5.7.0）
- 三十三、系统符号表：每份工程都自带一份 SM 区手册（5.8.0）
- 三十四、索引为什么会烂：把"会变的数字"关进生成块（5.9.0）
- 三十五、`COMPILE ret=-1` 是假阴性：写路径的三方证据（5.10.0）
- 三十六、往工程里写符号表：先证明"能逐字节重建"，再谈修改（5.11.0）
- 三十七、往 V3 工程里写符号表：描述符不能猜，zip 不能重写（5.12.0）
- 三十八、"导出 → 改 → 写回"的闭环：三处静默丢数据的地方（5.13.0）
- 三十九、上一轮写进去的「保持」，差点成了错误的答案（5.14.0）
- 四十、真机在线层：两条被实测推翻的结论，和一条藏了四轮的解析 bug（5.15.0）
- 四十一、我上一轮把「Put/Get」的位置指错了（5.16.0）

---

## 一、本轮新增的官方发现

### 1. S7-200 SMART G2 系统手册（2026-01-13 发布）

- 链接：https://www.ad.siemens.com.cn/download/documentdetail_18345.html
- 文档编号 **20260113**，大小 23MB，类型：手册，归类于 SIMATIC S7-200 SMART。
- **重要性**：新增G2官方手册入口，按目标硬件/固件与手册修订选用，不保证它永远最新。文件名或截图中的G2字样只作定位线索，不能独立证明工程目标硬件。
- 口径冲突处理：按CPU完整订货号、固件、软件及手册范围适配；G2不无条件高于G1 V3.0或传统V2手册。

### 2. SCALE 库的确切来源与安装路径（官方问答，2026-04-24）

- 链接：https://www.ad.siemens.com.cn/service/answer/solve_351132_1264.html
- 官方答复要点：
  - 从《模拟量比例换算》文档中部下载 `scale.smartlib`；
  - 拷到编程软件安装目录下的 `StandardLibs` 子文件夹，重开软件即出现模拟量转换指令；
  - 早期版本库路径：`C:\Users\Public\Documents\Siemens\STEP 7-MicroWIN SMART\Lib`。
- 与本地资料对应：`smart200项目/scale.smartlib` 已存在；`references/official-resources.md` 里登记的常用库页面可下载。
- 相关官方页：https://www.ad.siemens.com.cn/productportal/Prods/s7-200-smart-portal/200SmartTop/software/library/scale_library/analog_scaling.htm

### 3. 官方下载中心与筛选入口（复核）

- 下载中心：https://www.ad.siemens.com.cn/download/
- S7-200 SMART 产品筛选（productTypeId=7759）：https://www.ad.siemens.com.cn/download/filter?productTypeId=7759
- Products 入口：https://w2.siemens.com.cn/smart/Product/S7
- 常用指令库总页（复核仍有效，2025-12-08 更新）：https://www.ad.siemens.com.cn/productportal/prods/s7-200-smart-portal/200smarttop/software/library/library_links/Library_links.html

---

## 二、有限检索结论（已按后续反证修正）

检索不到不证明不存在；以下保留查询范围与修正，避免把第三方包装冒充官方，也避免使用早期过度否定。

| 查了什么 | 结论 | 出处 |
|---|---|---|
| 西门子官方是否有PLC库 | 撤回“官方没有TIA/SMART PLC库”的泛化。SIMATIC AX的LAxisCtrl是S7-1500官方库反证；不适用SMART，许可与registry登录见§九。 | https://github.com/simatic-ax/LAxisCtrl |
| 是否找到官方SMART完整工程解析/生成项目 | 本轮未找到西门子官方SMART完整工程工具；第三方V2解析/V3引擎工具已找到，见§六。专有二进制不等于不可读取。 | 本次官方/GitHub查询范围；§六/九 |
| `tia-portal-openness` topic 下是否有 SIMATIC SD 专门仓库 | **没有明确标注**。20 个仓库里 2 个 SimaticML 相关（`caprican/SimaticML`、`dbpage03/CSSimaticMLTools`），无 SIMATIC SD 专项。 | https://github.com/topics/tia-portal-openness |
| S7-200 仿真软件是否有官方免费版 | 只有老 S7-200 的 Simulation 用法讨论帖；**未见官方提供 S7-200 SMART 的完整仿真器**。第三方下载的"仿真软件"不作依据。 | https://www.ad.siemens.com.cn/club/bbs/Post_105689_3_0_28_0_0_0__0.html |

**核对方法**：分别核实发布组织、目标平台、完整/局部能力和许可。不能只因第三方包装就否定，也不能因官方组织有其他PLC库就说SMART兼容。

---

## 三、GitHub 生态盘点（2026-11-26）

### 3.1 S7-200 SMART 方向（延续上一轮，结论不变）

| 项目 | 核实状态 | 备注 |
|---|---|---|
| `kevensun/s7-200smart` | 有效 | 10 stars / 17 forks，2018 年后未更新。含 `200smart.py`、点表范围 txt、网关 zip、`.smart` 样例。 |
| `CPCIV/s7-200smart` | 有效 | 上述 fork；作者同时 fork python-snap7 与 HslCommunication。 |
| `gijzelaerr/python-snap7` | 有效 | 连接 200 SMART 设模式 3。 |
| `snap7/snap7` | 历史生态参考 | C库；当前python-snap7 3.6.0已为纯Python，不能继续称它是必要底层，见§十。 |
| `gentlman2006/HslCommunication` | 有效 | C# 工业物联网通信框架。 |

### 3.2 TIA Portal / Openness 方向（本轮新增盘点）

来源：`https://github.com/topics/tia-portal-openness`，共 20 个仓库。按用途分组：

| 分组 | 代表项目 | Star | 更新 | 链接 |
|---|---|---:|---|---|
| MCP 桥接 LLM→TIA | `Czarnak/tia-portal-mcp`（V21，C#） | 145 | 2026-11-26 | https://github.com/Czarnak/tia-portal-mcp |
| MCP 通用桥 | `a4webdev/tiacommander-mcp` | 70 | 2026-11-20 | https://github.com/a4webdev/tiacommander-mcp |
| TIA Add-In XML 导入导出 | `Parozzz/TiaUtilities` | 42 | 2026-11-18 | https://github.com/Parozzz/TiaUtilities |
| VCI+Git 连接器 | `IgorCoraine/TIA_Add-In_VCI_Git_Connector` | 27 | 2026-09-11 | https://github.com/IgorCoraine/TIA_Add-In_VCI_Git_Connector |
| SCL 生成 + PLCSIM | `agimx-ai/seedagent-tia-programming`（V16–V21，即本地 seedagent 技能的上游） | 17 | 2026-10-12 | https://github.com/agimx-ai/seedagent-tia-programming |
| TIA Git Add-In | `Czarnak/tia-git-addin` | 16 | 2026-07-20 | https://github.com/Czarnak/tia-git-addin |
| SimaticML 接口 | `caprican/SimaticML`（C#） | 13 | 2026-04-05 | https://github.com/caprican/SimaticML |
| VS Code 扩展 | `feelautom/tia-connect-vscode`（SCL/STL 编辑、CI/CD） | 11 | 2026-10-08 | https://github.com/feelautom/tia-connect-vscode |
| MCP 网关 V17–V21 | `tia-forge/tialink` | 4 | 2026-11-18 | https://github.com/tia-forge/tialink |
| DSH 插件（5 技能 + 5 MCP 端点） | `tia-forge/dsh-tiaforge` | 3 | 2026-11-23 | https://github.com/tia-forge/dsh-tiaforge |
| 在线值只读 MCP | `BetterTIA/watch` | 1 | 2026-11-26 | https://github.com/BetterTIA/watch |
| 项目树只读 MCP | `BetterTIA/reader` | 1 | 2026-11-26 | https://github.com/BetterTIA/reader |
| 带自动回滚的 MCP | `Herzog-GmbH/herzog-tia-mcp` | 1 | 2026-11-21 | https://github.com/Herzog-GmbH/herzog-tia-mcp |
| SimaticML 工具（V18） | `dbpage03/CSSimaticMLTools` | 0 | 2024-07-12 | https://github.com/dbpage03/CSSimaticMLTools |

### 3.3 `huahaizo/tia-portal-openness-ai` 实读（独立 AI skill + Openness 脚手架）

- 链接：https://github.com/huahaizo/tia-portal-openness-ai
- 定位：中文描述的 AI skill + C# Openness 控制器，**不含 Siemens 专有 DLL/文档**，不隶属 Siemens。
- 工作流：`需求 → AI 动作计划 → JSON/YAML 指令 → C# 控制器 → TIA 项目`。
- 支持 V15–V21；自动扫描 `C:\Program Files\Siemens\Automation\Portal V*\PublicAPI\V*\Siemens.Engineering.dll` 选最高版本。
- **与本地 TIA 技能高度一致的发现**（互为印证）：
  - 用户必须加入 `Siemens TIA Openness` 本地组并重新登录：`net localgroup "Siemens TIA Openness" "$env:USERNAME" /add`
  - `Siemens.Engineering.dll` 加载失败多因程序集解析器注册太晚——`Main` 只做 `AssemblyResolve` + 加载 DLL，Openness 逻辑放独立 runner 延迟调用。
  - 不要只信"退出码 0"或"文件时间变了"，必须用 Openness 再读回项目核对。
  - 安全提醒：下载到 PLC/HMI、在线模式、删除块/变量、改硬件地址/网络参数、未备份写入，均需人工确认。
- 目录结构：`SKILL.md` / `README.md` / `agents/openai.yaml` / `references/` 下的 Openness 模式文档 / `scripts/new-openness-controller.ps1`——与本机 `tia-portal-assistant` 的"主文件 + references + scripts"分层是同一范式。（此处描述的是**外部仓库**的结构，非本包文件。）

---

## 四、对技能包的落地决定

| 发现 | 落到哪里 |
|---|---|
| G2 手册（20260113）比 V3.0 手册更新 | 升级 `official-resources.md` 的官方手册表，标为 G2 首选 |
| SCALE 库安装路径与官方问答 | 加入 `pitfalls.md` 模拟量分组的出处 |
| 早期官方GitHub无PLC库判断 | 已被SIMATIC AX反证撤回；索引改成目标平台和有限检索范围 |
| TIA 生态 20 项目盘点 | 本台账 §3.2，供 TIA 相关追问时引用；不塞进 Smart200 主索引 |
| tia-portal-openness-ai 与本地 TIA 技能互相印证 | 本台账 §3.3，强化 Openness 铁律的可信度 |

---

## 五、检索式留档（下次按同样口径复核）

- `S7-200 SMART 系统手册 site:ad.siemens.com.cn`
- `S7-200 SMART 指令库 smartlib scale site:ad.siemens.com.cn`
- `github S7-200 SMART PLC open source communication simulator`
- `github siemens TIA Portal Openness official examples`
- `TIA Portal Openness site:support.industry.siemens.com`
- `github S7-200 SMART skill SKILL.md agent` （无 SKILL.md 形态结果，技能是 MCP 形态）
- `github Smart200 OR s7-200smart repositories` （找到两个 MCP + 格式逆向项目）
- `github Smart200 MCP 五关验证 AWL`
- `github plc skill SKILL.md repositories` （找到 plc-skill / plc-programming-skill / AI-TwinCAT-Skill / FX5U skill）
- `github "SKILL.md" plc` （仓库搜索无结果，需搜 plc skill 才能找到）
- `github vendor-aware PLC skill task-router knowledge-priority`
- `github PLC ladder simulator education 38 lessons nine machines`
- `github plc-simulator topic` （教学仿真器集中地，按 star 与更新时间筛）

---

## 六、GitHub 上真正的 Smart200 技能/工具（2026-11-26 第二轮，重大修正）

> 本轮找到第三方SMART工程工具，撤回“所有项目都只做通信”的早期判断；是否官方与能否解析是两个问题。官方其他平台PLC库的反证另见§九。

### 1. `bulaofen0036-coder/Smart200-MicroWIN-MCP`（30★，2026-08-25）

- 链接：https://github.com/bulaofen0036-coder/Smart200-MicroWIN-MCP
- 定位：MCP server for STEP 7-Micro/WIN SMART V3，引擎注入自动化 + AWL 部署五关验证 + 离线 V2 解析。25 工具。
- 架构：MicroWIN SMART **没有 Openness 等价物**（无 COM、无命令行、内置 JSON-RPC 只管 PROFINET），所以走三层混合，各层可靠度在工具描述里如实标注。
- 核心能力：引擎调用（注入）导出 AWL/XML/编译/保存/脚本工作流 ✅；AWL 解析 ✅；离线 V2 `.smart` 解包/符号/POU 名/功能框统计/工程对比 ✅ 11/11 真实工程；V3 离线 ❌ 加密但引擎可处理；在线 snap7 ⚠️ 未真机。
- 最实用：V3.x 打不开老 V2 工程（迁移只吃 V2.8 存的），本工具能直接离线读 V2，不装 V2.8 也能看老工程。

### 2. `xzcnmb/Smart200MCP` v0.6.0（15★，2026-09-07）

- 链接：https://github.com/xzcnmb/Smart200MCP
- 与上面同源（共享 AWL 五关/符号表/示例工程提交历史），扩展到 **42 工具**：新增在线监控/交叉引用/程序段监控/引擎在线（下载/上传/启停/事件日志）、V2.8 移植。
- 安装：wheel `pip install --no-deps dist/smart200_mcp-0.6.0-py3-none-any.whl`，依赖 `mcp>=2.0.0`/`python-snap7>=3.1.0`/`pywinauto>=0.6.9`；或源码。挂 MCP 后先 `smart_doctor`。
- 环境变量：`SMART200_EXE` / `SMART200_TEMPLATE` / `SMART200_SCRIPT_TIMEOUT`（默认 180s）。
- 已知边界如实：在线层（snap7 + 引擎在线）和下载到 PLC **均未真机验证**；上传走副本不覆盖原工程。

### 3. `wpyoga/s7-200-smart-project-file`（6★，2026-07-29）

- 链接：https://github.com/wpyoga/s7-200-smart-project-file
- **V2 `.smart` 格式已逆向**，有 Kaitai Struct 定义 + V2.x/V3.x 格式文档 + web 工具 + 模板。
- 关键结构：`SH3\0` 头 + 版本 + salt + SHA-512 密码哈希 + 未压缩长度 + **zlib 流**（`78 9c` 是 zlib 头不是加密）。解压后含系统块/程序块/符号表/状态表/数据块/CPU 信息/各配置段。
- 目标：JSON 互转 + git 版本控制（理想字节一致）；非目标：破解密码、与西门子竞争。
- V3 数据段加密未解出。

### 4. 其他相关

- `hev0x/S7200-toolkit-decrypt`（10★）：读/破解 EEPROM 里的 S7-200 密码——**非目标、不采用**。
- `JoelYuan/s7-200smart-v-binary-viewer`（4★，Go）：V 区二进制查看器。
- `falionname/Siemens`（89★）：S7-200/300/400/1200/1500 TCP 通信组件 C#。
- GitHub code search 需登录，`plc skill SKILL.md` 无公开结果——**未发现以 SKILL.md 形式分发的 Smart200 专家技能包**；可用的"技能"是 MCP 服务器形态。

### 5. 对本技能的修正决定

| 旧说法 | 新说法 |
|---|---|
| `.smart` 是二进制不可解析，只能截图 | V2 可离线解析；V3 加密但 MCP 引擎可导出；无 MCP 时才截图 |
| 只能给步骤让用户手动搭 | 有 AWL `smart_deploy` 部署路径（需 MCP + MicroWIN） |
| 编译通过就能跑 | `COMPILE ret=0` 不是判据，要五关验证（引擎真值 + 往返 + 落盘指纹） |
| NETR/NETW 可用于以太网 | SMART 不支持，以太网用 GET/PUT；实测 22 条只 NETR/NETW 不支持 |

落地：`references/mcp-and-binary.md` + `scripts/check_smart_mcp.py`（依赖闸）+ SKILL.md 铁律 1/10/11 与边界改写。

---

## 七、GitHub 上的 SKILL.md 形态 PLC 技能包（2026-11-26 第三轮）

> 上一轮结论"无 SKILL.md 形态"需修正：有，而且有生产级的。**但都没有 Smart200 专属模块**，所以只迁移架构，不抄内容。

### 1. `MIGO-OvO/plc-skill` v1.0.0（34★，MIT，2026-05-13）

- 链接：https://github.com/MIGO-OvO/plc-skill
- 定位：生产级 AI agent PLC 技能，**两层架构**——common PLC 层（跨厂商：扫描周期、状态机、输出所有权、互锁、调试、代码审查）+ vendor 层（按平台路由）。明确目标是避免"把每个请求压成模糊 IEC 伪代码"和"混用厂商生态"。
- 规模：vendor 模块 10 + common references 26 + common templates 17 + examples 20 + evals 16。
- 支持深度分层（值得抄的设计）：Mitsubishi FX3U 最深；Siemens/Rockwell/Omron targeted；其余 baseline。**明确写"不要假设每个厂商路径深度相同"**。
- 三条核心机制（已迁移到本技能 `references/task-routing.md`）：
  1. **任务路由**：vendor-known / vendor-unknown / mixed-vendor / out-of-scope 四类，平台未知时从 common 层回答并标注哪些细节依赖平台；混用平台时先指出不匹配。
  2. **证据优先级**：bundled references → vendor 官方手册 → IEC 61131-3/PLCopen → templates/examples → 社区材料。官方与 bundled 冲突时，官方对已确认平台优先。
  3. **证据标签**：Confirmed fact / Document-based judgment / Assumption / Open point。排错时分离观察事实与假设。
- 维护门禁：`npm test` 校验内部引用、frontmatter、runtime payload 边界、模板厂商中立性、eval 覆盖——与本机 TIA 技能 `package_check.py` 同一思路。

### 2. `cuiziyang-070509/plc-programming-skill`（7★）

- 链接：https://github.com/cuiziyang-070509/plc-programming-skill
- IEC 61131-3 ST/LAD/FBD/STL，覆盖西门子/三菱/CODESYS；`SKILL.md + reference.md + examples.md` 三文件结构。
- 可借鉴：内置**安全检查清单**（急停、互锁、超时、越限、上电初始化）+ **代码审查清单** + 仿真测试指导。8 个完整案例。本技能现有 pitfalls 偏"坑"，缺正向 checklist，可补。

### 3. `BA4IHS/plc-fx5u-Create-skill`（5★，三菱 FX5U）

- 链接：https://github.com/BA4IHS/plc-fx5u-Create-skill
- 按描述生成 GX Works3 可导入 CSV（UTF-16LE with BOM、Tab 分隔、7 列、注解列必须为空、步号偶数递增、定时器 100ms 时基 K=秒×10）。外部仓库结构为SKILL.md、3份参考文件与write_csv.py脚本（并非本包资源）。
- 可借鉴点：把"输出格式规范"写死成可机器校验的条款（编码/分隔符/列结构/注解列空），以及"生成后必须用 GX Works3 验证再下载"的收尾铁律。与 Smart200 的 AWL 落盘/五关验证同构。

### 4. `Lance0901/AI-TwinCAT-Skill`（21★，2 天前更新）

- 链接：https://github.com/Lance0901/AI-TwinCAT-Skill
- PowerShell 模块 + MCP（TcAuto），87 cmdlet，驱动 TwinCAT 3 IDE：打开/编辑/编译/激活/下载/ADS 读写/自动化测试，主打"无弹窗"。
- 可借鉴的**自动化门禁工程实践**（与本技能 MCP 章节直接相关）：
  - 弹窗扫描分级：`MODAL_SCAN_INCOMPLETE`（未知/消失的 IDE 进程、窗口不可读）与 `IDE_MODAL_DIALOG` 分开，不允许把"扫不到"当成"没有弹窗"。
  - 0 字节备份即失败：`TREEITEM_BACKUP_FAILED reason export-empty`，不靠"文件存在"判断备份成功。
  - 调用截止时间：Export 145s / Remove 265s，每道门只拿剩余时间，没预算就不发起 COM 调用；`timeoutMs = deadline + 35s`。
  - 回滚动作也要走同样的严格门（5s 内部超时），不能因为"是回滚"就放宽。
  - **测试先写失败再转绿**，关键修复做故障注入：把修复改回去确认测试真的 FAIL，再还原并核对文件 MD5。
- 这几条与 Smart200 MCP 的"五关验证/反向哨兵/故障注入"是同一套工程哲学，互相印证。

### 5. `huahaizo/tia-portal-openness-ai`（88★）

- 链接：https://github.com/huahaizo/tia-portal-openness-ai
- 已在 §3.3 实读；第三轮搜索确认其 88★，是 plc-skill 搜索下的高星结果。TIA 方向，非 Smart200。

### 6. 本轮落地决定

| 发现 | 落地 |
|---|---|
| plc-skill 任务路由 + 证据优先级 + 证据标签 | 新增 `references/task-routing.md`，SKILL.md 开工第一步接入 |
| plc-skill "混用平台先指出" | 写入路由表与 SKILL.md |
| plc-skill 支持深度分层 | 本技能按 V2/V3 + 有无 MCP 分能力矩阵（`mcp-and-binary.md`） |
| TwinCAT 严格门/0字节备份/截止时间/故障注入 | 作为工程哲学记入台账；本技能现有门禁补反向哨兵思路 |
| FX5U 输出格式写死 + 生成后验证 | 与 Smart200 AWL 五关同构，已在 `pitfalls.md` 035–042 覆盖 |

---

## 八、教学仿真器（2026-11-26 第四轮，补"无硬件练习"缺口）

> 用户最初需求是"学习方式方法"。前三轮找到的都是 MCP 工具，这一轮补上**真机之前的练习手段**。全部明确**不是 S7-200 SMART 仿真器**，只作通用梯形图逻辑训练。

### 1. `wakeup595626-cmyk/ladderlab`（2★，2026-11-21）

- 链接：https://github.com/wakeup595626-cmyk/ladderlab ｜ 在线：https://wakeup595626-cmyk.github.io/ladderlab/
- **中文优先**浏览器梯形图教学仿真器，MIT。不用博途、不连真 PLC。
- 14 个课设模板：6 课程实验 + 3 机器课设 + 5 基础示例；抢答器 2–8 路、电梯 2–10 层、流水灯 2–8 路可参数化。支持 TON/TOF/TONR、CTU、边沿、整数指令，逐周期扫描观察能流。
- 导出 PNG/SVG/分页 PDF/完整图/SFC 归纳图；`.ladderlab.json` 项目导入导出、整包备份、分享链接。
- **AI 课设闭环**（值得抄）：列 I/O 与状态转换表 → 生成完整 JSON → `node scripts/check-project.mjs` 校验 → 导入→编译→导出→分享链接 → 推演启动/过程/到点/停止复位 → 给可打开链接。明确"网页不调用 AI、不上传题目、不假装已生成或验证"。
- 边界：明确不兼容 TIA/SIMATIC 工程、专有指令、硬件配置；V14/V21 档案只是基础指令子集；访客模式无账号无云同步，清站点数据会丢工程，要导出备份。

### 2. `MohammadrezaConstructor/ladderlab`（3★，2026-10-14）

- 链接：https://github.com/MohammadrezaConstructor/ladderlab ｜ 在线：https://mohammadrezaconstructor.github.io/ladderlab/
- IEC 61131-3 LAD/ST 教学模拟器，**38/39 个自检课程 8 章 + 9 台动画机器**（数量口径冲突：仓库描述 38、提交说明 39）。
- 扫描调试器：输入映像 → 程序自上而下 → 输出映像；5–100ms 模拟周期；**单步读输入/逐 rung/写输出**，时序图、强制 I/O、RUN/STOP/FAULT（除零、数组越界、看门狗 → 输出全释放）。
- 9 台机器：I/O 训练器、电机启动器、交通灯、水箱、传送带、车库门、气动压力机、停车场、电梯，危险动作会解释原因。
- 每课结构：理论图示 → 任务 → 分级提示 → 小测验 → Check my program（脚本化测试序列自动判分，自然语言解释失败）→ 模型答案/撤销。
- 单文件 `ladderlab.html` 约 0.9MB 可离线；纯 JS 无构建，`npm test`。
- 边界：README 无 Siemens/S7-200 SMART 任何声明；地址 `%IX0.0` 不同于 Smart200 `I0.0`；无 HSC/中断/通信/PID。

### 3. `Open-Industry-Project/Open-Industry-Project`（189★，2026-11-26）

- 链接：https://github.com/Open-Industry-Project/Open-Industry-Project ｜ 在线：https://www.openindustryproject.org/app/?scene=demo
- 浏览器仓储/制造仿真器，内置 PLC（IEC 61131-3 ST/LAD 子集），传送带/传感器/分流器/机器人/AGV，PLCopen XML 导入导出，产线逻辑项目测试，桌面版可虚拟调试。
- 外部 PLC：Modbus TCP / OPC UA / EtherNet/IP / **S7 PUT/GET（明确 S7-1200/1500）** / SLMP / ADS。**没有 S7-200 SMART**。
- 边界：项目早期开发，breaking changes 随时可能；PLC 引擎行为仍在比对修正。

### 4. `suoten/ProtoForge`（335★，2026-11-26）

- 链接：https://github.com/suoten/ProtoForge
- 零硬件模拟 32 种工业协议（Modbus TCP/S7/OPC UA/BACnet/MQTT 等），测 SCADA/HMI/网关，不是梯形图练习工具。

### 5. 落地决定

- 新增 `references/simulators.md`：能力对照表、分阶段推荐、迁移映射表、两个 LadderLab 的教学设计（课程结构与 AI 课设闭环）、依赖闸、入口。
- `task-routing.md` 新增 A2 无硬件练习类；SKILL.md 路由表与使用原则接入，强制"给仿真器时同时说明非 Smart200 兼容"。
- 检索边界留档：本次未找到官方完整SMART软件仿真器；所列第三方教学工具未声明支持SMART工程。官方PID对象模型例程是不同层能力，新增见§九，不推断为无CPU运行。

---

## 九、3.3.0新增官方专题与通信资料（2026-11-26）

本轮针对未覆盖的版本矩阵、迁移、诊断、时序取证和上位机点表，阅读一手正文；未下载软件/官方工程附件，未安装新依赖，未运行新通信项目或连接真机。来源URL与可执行辅导步骤在references/official-techniques.md和references/github-data-tools.md集中保存。

### 9.1 官方证据改变了什么

| 一手来源（ad.siemens.com.cn的materialaggregation页面编号） | 新发现/修正 |
|---|---|
| 5149 / 5485 / 4026 / 5620 | 按MLFB分传统V2、G1 V3.0、G2 V3.1～3.3；最新软件与文件扩展名不等于硬件兼容 |
| 5590 / 5589 | V3.2“打开”也可变订货号和目标固件；标准CPU迁移到ST32，HSC/网络拓扑须复核 |
| 567 | PROFINET控制器从软件/固件V2.4，I-device从V2.5；撤回“V3新增” |
| 439 | TON/TONR/TOF的T号、时基与刷新点；不套TIA .Q或TP |
| 正式Modbus Master门户 | CTRL每扫描、单MSG、First脉冲、Done不等于成功、Error在Done时有效、286字节V区/最多120字或1920位 |
| 5486 + 正式PID向导/FAQ/自整定门户 | 传统8回路与G2 16分版本；SMB34/采样/内存/手动归一化；PID_SIM是对象模型不是完整仿真器 |
| 464 / 5590 | HSC输入资源/IB0或IB1/滤波μs与ms/4倍计数，迁移保留后仍需复核 |
| 533 | 数据日志固件V2.0已有，循环覆盖与上传清除可能有副作用 |
| 3829 / 4026 | Trace V3.1已有，V3.3增强；工程128轨迹/PLC4任务/每轨迹32信号分开，上传下载覆盖/卡数据分开 |
| 5625 | V3.2拓扑替代旧向导；原页ST332疑似笔误和结尾旧向导步骤矛盾保留 |

原网页冲突不擅自合表：5149 CR重复固件上限、-0AA2表软件V3.2与下载V3.3.0.1不一致；PID旧8/新G2 16按版本；5590向导保留与重选输入并存。5589末尾登录提示意味着本次只能证明公开可读部分，不能保证全文/附件免登录。

三份官方示例仅登记链接：Modbus_Master_Test.smart、PID_SIM.smart、Data_Log.smart。未下载、未打开、未解析或真机验证；免费不等于开源再分发许可。

### 9.2 四个此前未收录的GitHub通信项目

| 项目 | 核实正文 | 可迁移方法 |
|---|---|---|
| plcpeople/nodeS7 | README/nodeS7.js中的MIT | 标签翻译/批量读/_COMMERR/anythingBad，排除README实际writeItems调用 |
| st-one-io/node-red-contrib-s7 | README/LICENSE，GPL-3.0-or-later | Endpoint、S7 In三种消息模式、diff与质量过期；底层@st-one-io/nodes7 |
| pymodbus-dev/pymodbus | README/LICENSE及client文档，BSD-3-Clause | 零基地址、关键字count/device_id、isError、FLOAT32/word_order；latest为4.0.0dev17非本机版 |
| epsilonrt/mbpoll | README/COPYING，GPLv3 | 无尾随writevalues才读，-0零基/-1单次/-t类型/-B字序 |

四项在本次所读README未明确保证SMART兼容，统一通用S7/Modbus参考，不当工程解析器/梯形图仿真器。不引用Node-RED失效doc/API.md，不把LOGO VM映射当SMART，不把464006当PDU地址，不把GPL/开发版API随意复制成运行例程。

### 9.3 官方PLC库泛化反证

- 官方组织：https://github.com/simatic-ax ，自述Siemens开源空间。
- LAxisCtrl：https://github.com/simatic-ax/LAxisCtrl ，S7-1500/1500T轴库，MC v9/v10；README要求先登录GitHub registry。
- 实际许可文件：https://github.com/simatic-ax/LAxisCtrl/blob/main/LICENSE.md 。西门子Royalty-Free条款1.4，含部分源码MIT与限制适用条件，不把全仓标纯MIT。
- 官方LGF入口：https://www.ad.siemens.com.cn/download/documentdetail_12471.html ，文档109479728，S7-1200/1500；未确证官方LGF GitHub仓，不能编URL。

本轮不安装LAxisCtrl：平台非SMART且安装涉及登录。正确信息是“官方其他PLC库存在，但本次未找到官方SMART完整工程解析/仿真项目”。不要再以siemens组织pinned列表作为全局不存在的证据。

### 9.4 落地与验收边界

新增两个专题，统一SKILL、路由、索引、学习路径、踩坑和仿真说明；保留原工程与外部运行时边界。触发用例是关键词粗筛，不是模型实际调用率；结构自检不是厂商编译或真机验证。本轮只对技能文件和已有依赖做验证，具体结果以发布记录为准。

## 十、GitHub接入后补查 → 3.4.0（2026-11-26）

### 10.1 新官方资料

新增references/official-advanced.md，来源4074（G2 V3.2运动控制资源，2026-04-09）、113/114（模拟量FAQ/接线，2024-01-05）、797/796（硬件诊断/AM06例子，2024-01-12）、435（中断指令，2026-01-16）。具体确切门户URL、原页访问限制与练习在该文件。

- 4074总16轴/物理8轴/PTO5/IRT8等是各自与合计上限；HSC6/7与本地编码器轴互斥，1/2/4ms建议含资源占用前提。表不是所有G1/SR型号的PTO能力保证，页末登录提示不忽略。
- 113传统普通模拟量0～20mA编码0～27648，4～20mA工作段5530～27648；RTD/TC温度除10限该模式，先诊断后缩放。分辨率不等于转换精度。
- 796 AM06示例SMW104=0008H为第0输入通道超下限；报警字分d/s/c/a。797的CPU ID范围原文SMB1300-SMB1049倒置，保留疑点，不自行猜更正。传统SM地址不套G2，796公开内容可读但提示登录全文。
- 435 DISI仍让事件排队，DTCH与CLR_EVNT不同；SM0.1初始化SMB34事件10的100ms例子不等于PID/RTU库只调用一次。未展开的抢占、队列容量与G2事件表不猜。
- 离线用构造数据核对4～20mA的5530/16589/27648→0/50/100，以及0008H位提取。只有数学验证，不是AIW读取或硬件报警实测；无工程附件下载/运行。

### 10.2 已使用GitHub连接器读取一手仓库

python-snap7 master提交快照：2aca5459cba0ce21d65f255882bcd562d86392f1。
- README.rst blob SHA：fa7c040dc92a41b055ac8943599ca4eca1fce398。
- pyproject.toml：d6ac7dabb39a8140b5d9ce68742ad98e61f858b3，版本3.6.0、纯Python、Python>=3.10。
- LICENSE：dd335da9b048bf4d67abff1bc2d3c6c2caa75be9，MIT正文。
- doc/plc-support.rst：be476280ee54601539f2c97c646f5b6873fd236f，SMART列Partial，已验收硬件表仅1200/1500指定型号，不冒充SMART13/13。
- doc/thread-safety.rst：0429addbd36e2bf884206600621dd92cc4f7ccb8，Client非线程安全，心跳/并行请求消耗预算，不等于原子业务快照。
- doc/real-plc-testing.rst：8df46f1e3e03539352b704c965b4ef97736ad97b，smoke/写scratch/admin分权限；TIA fixture不能直接给SMART使用，强制终止不能保证回滚。

本机只读元数据确认python-snap73.6.0及connect/set_connection_type/set_connection_params/read_area/db_read/get_connected签名；读取set_connection_type源码的1=PG/2=OP/3=S7Basic。不创建Client连接、不发PLC请求、不安装升级。旧“python-snap7一定是原生C封装”的当前规则已更正，历史描述按版本留档。

新候选taoziliyouchong/dsh-plc-decode：main快照b3a30cf94fc653c8c1239092348efbed2ae4cafb，package0.3.1；README blob d21d9ca8a5b69f6647ee104de01f1ace78e8f530，LICENSE MIT blob 7ddd9bd200b518403761aaef65c24d5b737b7d7a。声明SH3.smart/DEM.smartlib、LAD/符号/地址/对比，未取得V3解密证明。只核实文档/许可/元数据，不安装DSH宿主或插件；未确认完整宿主免登录条件，保留既有只读CLI。

README库引脚能力与限制并存、推断助记符和未知码保留，工具注册数量不是已验证覆盖率。工具虽不改源工程，但会写报告及状态；大小/mtime指纹不替代SHA-256。方法已编入references/github-data-tools.md，不打包第三方源码。

### 10.3 版本与文件层验证

3.4.0新增进阶参考并同步主入口/路由/索引/学习路径/50条坑/台账与触发用例。既有脚本未改代码，本轮不扩到PLC运行。来源快照不等于安装版本全部文件一致，连接器可读取不等于候选已安装或已验收；发布检查与真机测试分开报告。

## 十一、GitHub 第五轮：AI 工具治理与镜像识别 → 3.5.0（2026-11-26）

### 11.1 新增一手仓库（连接器读取，均只核实文档/元数据）

| 仓库 | 快照/标识 | 核实要点 | 处理 |
|---|---|---|---|
| tia-forge/awesome-plc-ai | README blob a8eda9d0d0032410e882f66a1b39c4fbb94f2e15 | 16★，清单正文 CC0，最后核对2026-10-15；维护方汇智网自述销售TiaLink并列入清单；Smart200-MicroWIN-MCP标Source-available | 取接入前六关与安全警告作方法；利益相关来源，不当中立评测；不复制清单条目当本包能力 |
| xzcnmb/PLC-AI-Assistant | README blob 2b095034a3d30ef98cc5524c2318ee0152e2fe10 | C# net8.0，2026-11-06更新，与本机Smart200MCP同作者；Verified/Experimental/Unsupported状态标签，物理写默认关+审批token+审计哈希链；SMART需--smart-project-root且只查工作副本 | 治理范式编入ai-agent-governance.md；未安装未运行，SMART V2能力不写成本包实测 |
| HeytalePazguato/plc-st-review | README blob f27a4be87e34073153cd33fb0ddc5bcdf3ed670e | MIT，15★，80类检查（59单版本+21diff），tree-sitter WASM，无LLM；目标IEC 61131-3 ST | 只迁移"命名检查+严重度+门控"机制；明确不检查.smart、不把ST规则当SMART规则 |
| humbertogamez23/open-ppi-bridge | README blob 7f866494e9309ac4de9bb62afce663bb50558870 | GPL-3.0，1★，2026-11-07更新；CPU 21x/22x经典S7-200，PPI/AWL/EEPROM直刷 | 只登记引脚A/B与共地、960B PDU、USB延迟现象作迁移线索；不引入写类能力，不套SMART |
| agentthink/dsh-automation-inspector | README blob d21d9ca8a5b69f6647ee104de01f1ace78e8f530；new commit e3fb50a76892b5a6a85b630c35849f4e43e83dfe | 0★，2026-11-26新建；README与dsh-plc-decode字节相同，目录结构对应 | 高度疑似镜像/再打包；未逐文件比对，措辞止于"高度疑似"；按一个项目计数，证据不翻倍 |

### 11.2 搜索层候选（仅登记，未读一手README）

- JoelYuan/s7-200smart-v-binary-viewer（4★，Go，S7指令查看SMART V区）、clei32879-gif/electrical-copilot（20★，清单称直出多品牌梯形图工程）、sm-pranav/S7-PLC-Ladder-Logic-Simulator（0★，S7-1200/1500风格单文件仿真）。
- bulaofen0036-coder/Smart200-MicroWIN-MCP 当前README描述明确写"3-gate verification / offline V2 parsing"，30★，2026-11-26更新；与本包五关验证口径一致，仍按外部运行时处理。
- 以上均标待确认：搜索结果的描述不等于一手核实，更不等于本机安装或真机验收。

### 11.3 落地决定

- 新增references/ai-agent-governance.md，SKILL路由/使用原则/铁律12/验收清单、task-routing.md分类J、official-resources.md索引同步接入。
- 触发粗筛扩为40条（36正+6反，含AI工具评审与经典S7-200区分），非模型实际调用率。
- 本轮未安装任何第三方工具、未连PLC、未改工程、未复制第三方源码；外部写类能力只登记不采用。
- 保留"只核实README/元数据"的层间边界：blob SHA证明内容相同，不证明仓库整体等同，也不证明镜像由谁发布或恶意与否。

## 十二、逐文件镜像核验与接入清单 → 3.6.0（2026-11-26）

### 12.1 全树逐文件比对（连接器目录列举，一手数据）

| 仓 | HEAD commit | 提交时间（UTC） | 提交者 / 说明 |
|---|---|---|---|
| taoziliyouchong/dsh-plc-decode | b3a30cf94fc653c8c1239092348efbed2ae4cafb | 2026-11-25T08:55:02Z | taoziliyouchong / "0.3.1: hmismart 直读已附加库、变量表三列；ladder 补 shell 回落" |
| agentthink/dsh-automation-inspector | e3fb50a76892b5a6a85b630c35849f4e43e83dfe | 2026-11-26T12:15:30Z | Your Name &lt;you@example.com&gt; / "init" |

- 比对范围：根目录13个条目，并展开全部子目录（`.github/ISSUE_TEMPLATE`、`assets`、`assets/codesys-tools`、`publish`、`scripts`），共46个文件；每个文件的 `path` / `size` / blob SHA 两仓完全一致，各级目录 `tree` SHA 也逐级相同。
- 关键指纹：`README.md` d21d9ca8a5b69f6647ee104de01f1ace78e8f530；`LICENSE` 7ddd9bd200b518403761aaef65c24d5b737b7d7a；`package.json` a69c48658e2307d294ee107438efc052d635c1dd；`index.js` 2e7e22b7015826aaa8d9e222d496b219c3e919a2；`scripts/smoke.mjs` e2b18053d3592229bd4e933535a4115e708d31fa；`assets/codesys-tools/` 六个 .py 文件 SHA 亦逐个一致。
- 判定：按 `ai-agent-governance.md` §八的 A/B/C 三级标准，本次为 **A 级内容镜像（确定）**——当前快照内容完全相同，证据按一个项目计。
- 禁止推断：提交时间先后、`init` 提交与默认占位作者只支持"后建仓一次性导入"的方向判断；不证明谁复制谁、发布者真实身份或动机。结论绑定上述 commit，上游更新后必须重跑。
- 层间边界：仅通过 GitHub API 读取目录元数据与 blob SHA；未下载或执行第三方源码，未安装、未连 PLC、未改工程。

### 12.2 落地决定

- `ai-agent-governance.md` 新增 §七六关执行清单（准入/只读/编译/diff提案/仿真/真机，每关有判定标准、留痕与不通过动作）、§八镜像三级判定、§九第三方能力报告模板；§五的原"高度疑似"保留为历史并加升级注记。
- SKILL.md 升 3.6.0，使用原则、铁律12、路由表与验收第7条同步；`task-routing.md` 分类J、`official-resources.md` 索引同步。
- 触发粗筛新增 2 正 1 反（共 43 条），仍是关键词粗筛，不是模型实际调用率。
- 本轮未新增外部依赖、未修改既有判定脚本、未写入 PLC；所有第三方能力仍停留在文档与元数据层。

## 十三、STL 静态检查原型（独立项目）→ 3.7.0（2026-11-26）

### 13.1 一手来源核实

- `materialaggregation_439.html`（定时器指令，2026-01-16）：静态读取到正文，取得 V2 T0–T255 / V3 T0–T511、类型-时基-T号对应表、"同一个定时器编号不能同时用于 TON 和 TOF"、"100ms 只执行一次"、PT 有效操作数、"T7 只能用作 TONR"、条件调用子程序造成定时器/计数器重叠。
- `programming/Interrupt.html`（中断指令及其例程，2026-01-16）：取得 ATCH/ENI/DISI/DTCH/RETI/CLR_EVNT 语义、INT 0–127、EVNT 按 CPU 的允许范围、"初始化中断程序只需调用一次，因此用SM0.1作为条件"。
- G2 系统手册页 `documentdetail_18345.html`（文档 20260113，23MB，2026-01-13）：本次只返回标题/编号/大小/日期等元数据，未取得指令正文；因此**未**据此写任何规则。
- 两页均为西门子官方页面，但只覆盖定时器与中断；未取得完整 SMART STL 语法表，规则集明确不完整。

### 13.2 项目落地

- 另立项目 `C:/Users/Administrator/Desktop/Smart200skill/smart200-lint/`（原型 0.1.0）：`README.md`、`rules.json`（10 条规则，逐条带 source 与 evidence）、`lint.py`、`tests/`（3 个构造文本 + `run_tests.py`）。
- 规则来源与严重度：T001–T004（定时器，SRC-TIMER）、I001–I004（中断，SRC-INT）、G001（SRC-TIMER）、G002（范围边界）。未知助记符只报 INFO，不判错。
- 本技能包只登记该项目（新增 `references/static-check-prototype.md`、路由分类K、SKILL 验收第8条、索引与 CHANGELOG），项目不在技能包 zip 内，未安装为工具。

### 13.3 验证与修正

- 5 项构造用例全过，退出码 0：合法 v2/sr_st 零诊断；非法 v2/cr40 命中 T001/T002/T003/T004/I001/I002/I003/I004/G002（ERROR 6、WARN 2、INFO 2）；合法 v3/sr_st（T500 与 `*VD100`）；同文本按 v2 检查 T500 越界；同输入输出逐字节一致。
- 修正一处真实规则作用域问题：T7 是 TONR 专用 1ms 号，误用作 TON 时已由 T001 拦截，不再按 100ms 定时器重复计入 T003；修正后复测 5 项全过。
- 验证只在构造文本上进行；未与 Micro/WIN SMART 编译器交叉验证，未在真机运行，不解析 `.smart`，不检查 LAD 图形。

### 13.4 层间边界

只读官方页面正文、只写本地独立项目文件；未下载工程、未安装工具、未连接 PLC、未改已有工程。官方编译器是否接受构造样例仍待确认，"零诊断"不等于编译通过。

## 十四、STL 检查器规则扩展 → 3.8.0（2026-11-26）

### 14.1 新增一手来源

- `programming/Counter.html`（计数器指令，2024-01-10）：CTU/CTD/CTUD；Cxx WORD 常数 C0–C255；PV INT 允许 IW/QW/VW/MW/SMW/SW/LW/T/C/AC/AIW/*VD/*LD/*AC/常数；"请勿将同一计数器编号分配给多个计数器"；计数范围 0～32767；同一周期多次调用子程序不能使用上升沿、下降沿、定时器与计数器。
- `materialaggregation_440.html`（优化使用定时器，2026-01-16）：子程序多次调用时不能使用定时器；可用 BGN_ITIME/CAL_ITIME 对位信号计时；双字毫秒最大约 49.7 天。
- 两页均为西门子官方正文；仍未取得完整 SMART STL 语法表，规则集保持不完整声明。

### 14.2 落地与验证

- `smart200-lint` 由 0.1.0 升 0.2.0：规则 10 → 15 条（新增 C001–C004、G003），`rules.json` 的 sources 由 2 → 4，每条规则仍带 source 与 evidence。
- 构造用例 5 → 8 项，全部通过：新增计数器合法（C0/C1、PV 上界 32767）、计数器非法（C256 越界、C5 重号、PV `VB100` 形式非法、PV 40000 越界）、多次调用子程序触发 G001/G003；确定性逐字节一致断言保留。
- 技能包仅同步登记页 `references/static-check-prototype.md`、SKILL 版本、官方资源索引与 CHANGELOG；项目仍独立于技能包 zip，未安装为工具。

### 14.3 交叉验证边界

只读探测 `check_smart_mcp.py` 报本机已安装 `C:\Program Files (x86)\Siemens\STEP 7-MicroWIN SMART\MWSmart.exe`，探测时 `tasklist` 无运行实例。但构造样例是程序片段，缺少 POU、中断程序与符号表定义，不能作为完整工程直接编译；本轮未启动软件、未做官方编译器交叉验证、未在真机运行。"零诊断"只表示本版规则集内未发现问题。

## 十五、引擎真值交叉核对与 AWL 块支持 → 3.9.0（2026-11-26）

### 15.1 起因与纠偏

用户指出本机已打开软件且工具链可自启。复核 `check_smart_mcp.py --json`：Windows + mcp/snap7/pywinauto 依赖齐 + `smart200-mcp.exe` 在 PATH + `MWSmart.exe` 存在，`usable: true`。上一轮"样例是片段、不能编译"的回避不成立，本轮实际执行交叉验证。

### 15.2 引擎通道实测（独立实例，非用户窗口）

- 从空白模板 `template.smart` 导出 OB1 作格式参照：块头 `ORGANIZATION_BLOCK MAIN:OB1` / `TITLE=` / `BEGIN` / `Network N` / `END_ORGANIZATION_BLOCK`，与软件手动导出一致。
- `COMPILE` 对照实验：**原样空白模板也 `ret=-1`**，日志 `find=... compile=00000000`（函数指针空），判定本机 V2.8 引擎 DLL 的 COMPILE 通道不可用，`COMPILE ret=0` 不能作判据。
- 改用第 3 关 `VALIDATE`（`POU_IsValidNet`）：已知两 rung 无效网络报 `VALIDATE 'MAIN' net=1 INVALID`，合法网络 `nets=1 invalid=0`，双向准确。

### 15.3 交叉核对结果（4/4 一致）

| 对照块 | lint | 引擎 VALIDATE |
|---|---|---|
| 合法 TON T37 + 比较指令 | 无 ERROR | 网络有效 |
| 一个网络两条 rung | 无 ERROR（维度外） | 网络无效 |
| T7 用于 TON | T001 ERROR | 网络无效 |
| C256 越界 | C001 ERROR | 网络无效 |

交叉验证暴露并修正两处真实解析缺陷：① `LDW>=` 被 `LINE_RE` 截成 `LDW` 误报 G002；② AWL 块结构行（块头/`BEGIN`/`END_*`）未排除，会误报 G002。修正后 8 项构造用例复跑全过。另发现引擎自带 `stlcheck` 只收 Tab 开头指令行，对无缩进 AWL 有盲区（两 rung 无效网络被其判合法）；本包不复制该模块结论，引擎真值取 VALIDATE。

### 15.4 安全与边界

只注入脚本自己 `launch_instance` 起的独立实例，跑完 `kill_instance`；用户正编辑的 `MWSmartV3.exe`（PID 12520）全程未注入、未改动，核验后仍在。临时工程从空白模板复制，不写客户工程、不连 PLC、不下载、不启停。本机无 MCP 或引擎不可用时脚本退出码 3 明确降级，不输出 PASS。状态标签：VALIDATE 4/4 一致=已验证；COMPILE=本机不可用；真机运行=未做。

## 十六、真实工程规模扫描与 G002 误报修正 → 4.0.0（2026-11-26）

### 16.1 起因：用户指出"可无界面运行"

用户两次纠偏：软件可自启、可无界面运行。复核确认：独立实例 `engine.launch_instance` → `subprocess.Popen([MWSmart.exe, 工程])`，是脚本自启自关的**真实 GUI 进程**，非无头、但绝不碰用户窗口（本次用户 V3 为 PID 12520，全程未注入）。查 `smart200_mcp/container.py`：`SH3\0` 头 V2 工程可离线 zlib 解包，但实测解出 51101 字节二进制指令流，`ORGANIZATION_BLOCK`/`Network 1` 均 0 命中，不是可 lint 的 AWL 明文；V3 工程数据段加密（熵 7.99）明确不可离线解。结论：**拿到可 lint 的 AWL 必须经引擎导出进程，本机工具链无纯 CLI/无 GUI 路径**。用户"可无界面运行"的要求在"自动化自启自关"层面已满足，在"无 GUI 进程"层面受工具链事实限制，据实记录不掩盖。

### 16.2 真实工程规模扫描（25/25）

`tests/real_project_sweep.py` 复制工程副本、独立引擎实例导出全部 AWL、lint 扫描。25 个 `.smart` 工程全部导出成功，0 失败，每个 3–8 块。

- 修改前基线（规则 0.3.0）：347 条诊断 = ERROR 1 / WARN 6 / INFO 340。INFO 几乎全是 G002 误报。未知助记符 TOP：EU 82、END_VAR 59、LRD 43、VAR 22、VAR_OUTPUT 22、LPS 20、LPP 20、MOVB 15、VAR_INPUT 15、AENO 8、MOVW 8、OLD 6、MOVD 6、ALD 2、RLB 2。
- 真实工程同时命中实质规则：I001×1（编码器工程事件号越界）、I003×1（缺 SM0.1）、G001×5 + G003×4（Modbus/GET-PUT 工程多次调用子程序）。
- 修正：0.4.0 将引擎实测合法集合（`stlcheck.py` 的 `_LOGIC_ONLY`/`_STANDALONE`）、真实工程观测到的官方基础指令（MOVB/MOVW/MOVD/AENO/RLB/RRB/INCB/FILL/HSC/HDEF/JMP/ORB 等）纳入已知，VAR/END_VAR/VAR_INPUT/VAR_OUTPUT 等声明段过滤。**25 工程全量复扫（同一批）**：G002 归零、未知助记符清单为空；剩余 ERROR 1（I001）+ WARN 6（G001×5、I003×1）+ INFO 4（G003×4）。对比基线 INFO 340→4（-98.8%），ERROR 1 与 WARN 6 全部保留，误报清除且实质命中未误删。

### 16.3 M001 一手核实

从 `stlcheck.py::_NOT_IN_SMART`（二手实测笔记，非官方正文）取 NETR/NETW，用本机 `POU_IsValidNet` 复核：NETR、NETW 均判网络无效（`invalid=[1]`），对照 GET 有效，`tests/m001_engine_check.py` 3/3 一致。M001 由二手升级为本机一手真值，但不冒充西门子官方文字结论。

### 16.4 边界与状态

只扫描 V2 `.smart`（V3 加密工程不在样本内）；工程只读、用副本，未改 D:/PLC 原工程、未连 PLC、未下载、未写寄存器。单测 10 项全过、M001 3/3、技能两道门禁见发布记录。状态标签：真实工程 G002 修正=已验证（25 工程基线 + 25 工程同批复扫）；M001=本机一手真值；无 GUI 导出路径=工具链不支持；真机运行=未做。扫描结束独立实例全部退出，用户 V3 实例（PID 12520）全程未动。

## 十七、无界面/纯 CLI 边界复核与 smart200ctl → 4.1.0（2026-11-27）

### 17.1 起因与授权

用户问“你能不能办到纯CLI？”，随后授权“你想做到无界面要下载什么就去下载”。本轮先查工具链再动手，不为了“下载过”而安装无关依赖。

### 17.2 外部一手/近一手核查

- 西门子工业支持站内检索 `STEP 7-Micro/WIN SMART command line / export AWL`：只找到“右键程序块 → 导出 *.awl”的 GUI 操作说明（如 `wap.siemens.com.cn/club/bbs/post/1094780.html`），**未见官方 CLI、COM 或 Openness 等价接口**。
- 第三方 Smart200 MCP 资料同样描述“基于 .awl 导入导出 + 逆向内部函数”的非官方自动化，并明确版本敏感、合规边界与窗口焦点脆弱性。
- 本包既有记录（`evidence-ledger.md` §120）：MicroWIN SMART 无 Openness 等价物、无 COM、无命令行，内置 JSON-RPC 只管 PROFINET。
- 结论：**真正纯 CLI（不启动 MWSmart.exe）在本机工具链下无路径**；本轮不声称突破该事实。

### 17.3 本机依赖审计（无需下载）

| 依赖 | 结果 |
|---|---|
| `smart200_mcp` | 在 `C:/Users/Administrator/.workbuddy-ai/.../Lib/site-packages/smart200_mcp` |
| `MWSmart.exe` | `C:\Program Files (x86)\Siemens\STEP 7-MicroWIN SMART\MWSmart.exe` |
| 空白模板 | 同目录 `template.smart` |
| 引擎 DLL | `smarthook_v28.dll`（`paths.engine_dll()` 按 V2.8 自动切换） |
| 注入器 | `inject_native.exe`（零 .NET 依赖） |
| Win32 控制 | Python 标准库 `ctypes` 可用；`pywinauto`/`win32gui` 也在 MCP 环境，但本方案无需 |
| 联网 CDP | 浏览器远程调试未开；本次只用静态网页检索与本机 API，未操作用户浏览器 |

因此本轮**没有下载或安装任何新依赖**；用户授权保留为“若确需再下载”，实际未发生。

### 17.4 三条隐藏路径的实测

1. `STARTUPINFO.wShowWindow=SW_HIDE` + `CREATE_NO_WINDOW`：仍观察到 `Afx:00D30000:...` 与 `SmartApp` 窗口短暂出现。
2. 私有桌面：用 `CreateDesktopW` + `STARTUPINFO.lpDesktop` 起 MWSmart，实测窗口仍在用户桌面（`_windows_for_pid(pid)=70`），私有桌面 `EnumDesktopWindows=0`。连记事本能进私有桌面，说明不是 API 调用错误，而是 **MWSmart 自身忽略/重置桌面**。诊断脚本 `tests/debug_desktop.py` 留证，该路径已放弃。
3. WinEvent `EVENT_OBJECT_CREATE/SHOW` 钩子 + 10ms 轮询无条件 `ShowWindow(SW_HIDE)`：报告最终 `visible_windows_detected=0`；`tests/test_hidden_ui.py` 289 次采样、功能性 5/5 通过（PID 登记、导出非空、VALIDATE 完成、报告 hidden、PASS），但 `startup_flash_detected=true`，即启动瞬间仍可能闪一帧。

### 17.5 修正后的准确表述

- `smart200ctl lint` = **真纯 CLI**（纯文本 AWL/STL，不起软件）。
- `smart200ctl export/check` = **CLI 外观 + 引擎自动化内核**：底层仍启动隔离 `MWSmart.exe` 实例，按 PID 白名单注入；报告里写死 `pure_cli=false`。
- 隐藏能力 = **无可见界面的自动化流水线（启动后隐藏）**，不是零闪现、不是无 GUI 进程、不是纯 CLI。
- 要彻底零闪现需要进程内 CBT/ShowWindow 钩子 DLL（比现有引擎注入更深），版本与合规风险更高，本版明确不做。

### 17.6 安全

始终只观察/隐藏本次自己启动并登记在 `LAST_LAUNCH_STATE` 的 PID；私有桌面诊断用独立临时工程；未写客户工程、未连 PLC、未下载、未启停。状态标签：纯文本 lint=已验证；CLI 流水线=已验证（空模板 check PASS，JSON/MD 报告落盘）；零闪现=未达成；真机运行=未做。

## 十八、包内批量扫描与证据复现（4.3.0）

4.3.0 起 `scripts/sweep_projects.py` 随技能包发布，把 4.0.0 的"25 工程真实扫描"能力从独立项目搬进包内，并去掉硬编码路径与无隐藏窗口的缺陷。

### 18.1 与独立项目旧脚本的差异

| 维度 | `tests/real_project_sweep.py`（0.4.0） | `scripts/sweep_projects.py`（4.3.0） |
|---|---|---|
| 引擎依赖 | 硬编码 Python site-packages 路径 | `smart200ctl._load_engine()` + `paths.check()` |
| 工程根目录 | 硬编码 `D:/PLC` | `--root` 可覆盖，默认 `D:/PLC` |
| 窗口可见性 | 未做隐藏 | 复用私有桌面 + WinEvent 隐藏补丁 |
| 实例收尾 | 注释写 kill，代码未调用 | `analyze_project` 的 `restore()` 关闭桌面与实例 |
| 报告 | stdout JSON | stdout JSON + `--json` 落盘 |

### 18.2 本机实测

命令：`python scripts/sweep_projects.py --limit 2 --root D:/PLC --json report.json`

结果：2/2 导出成功，每工程 3 个块，0 条诊断；`rules_version=0.5.0`、`ctl_version=0.1.0`、`visible_windows_detected=0`，退出码 0。样本为历史批次头两个工程（`2s循环闪烁.smart`、`2s循环闪烁2.smart`）。

### 18.3 与历史基线的关系

- 4.0.0 记录的 25/25 工程全量结果（ERROR 1 / WARN 6 / INFO 4，G002 由 340 归零）仍有效，但那是独立项目脚本产出。
- 本版只跑 2 个样本做冒烟，**未重跑 25 工程全量**；要复现历史数字需 `--limit 25 --offset 0`。
- 状态标签：包内批量扫描能力=已验证（2 工程冒烟）；25 工程全量数字=历史记录（4.0.0）；真机运行=未做。

## 十九、GitHub 优化方向核实（4.4.0）

一手读取 README / LICENSE / commit / 文件 blob SHA；未安装、未运行任何第三方工具。完整表与方向优先级见 `references/github-directions-2026-11-27.md`。

### 19.1 快照与独立性

- `tia-forge/awesome-plc-ai`：README `a8eda9d0d0032410e882f66a1b39c4fbb94f2e15`、LICENSE `0e259d42c996742e9e3cba14c677129b2c1b6311`（CC0 1.0）、commit `efd99e03a5988dba15f3c29198c7d02a76dfd335`（2026-11-19）。维护者自披露并列出自家商业产品，属**单一来源清单**，不用于交叉印证。
- `HeytalePazguato/plc-st-review`：README `f27a4be87e34073153cd33fb0ddc5bcdf3ed670e`、LICENSE `e21d1e0ade6a26b6272af0f1836cc4d831b4e77a`（MIT）、`docs/check-limitations.md` `d231fa059a6d4ac761c5290e3284b7b50b1e1122`、commit `1f7730d01656c53b4619a93dee95f83b31bc9981`（2026-06-09）。单一作者、非镜像。
- 其他候选只有仓库元数据、未读一手许可正文，标"待确认"。

### 19.2 采纳与边界

- **采纳**：逐条"抓/不抓"对照与确定性四属性，落地为 `references/rule-limitations.md`（当时 16 条规则全部登记，现为 18 条）。
- **候选待验证**：边沿复用、PT/PV 为 0；需 SMART STL 语义与本机引擎真值，未验证前不新增规则 ID。
- **不采纳**：把 ST 规则直接套 SMART STL；商业工具；Source-available 当开源依赖；star 数当质量分；镜像仓库重复计数。

### 19.3 状态标签

GitHub 方向=单一来源清单核实；`plc-st-review` 规则体系=一手 README + MIT 正文核实，**未在 SMART 上执行**；候选规则=待确认；真机运行=未做。

## 二十、包内脚本 25 工程全量复现（4.5.0）

### 20.1 实测条件

命令：`python scripts/sweep_projects.py --root D:/PLC --limit 25 --offset 0 --version v2 --cpu sr_st --json report25.json`，解释器为装有 `smart200_mcp` 的本机 Python。原始 JSON 留在交付目录的 `.tmp_sweep/report25.json`，不随技能包分发（内含机器路径）。

### 20.2 结果

- 25/25 工程导出成功，`engines_fail=[]`，`rules_version=0.5.0`、`ctl_version=0.1.0`，退出码 0；报告 `pure_cli=false`、`visible_windows_detected=0`。
- 合计 **ERROR 1 / WARN 6 / INFO 4**：`I001` 1、`I003` 1、`G001` 5、`G003` 4；`unknown_mnemonics_top=[]`（G002 零命中）。
- 与 4.0.0 独立项目脚本在同一批 25 工程上的历史基线**逐项一致**：ERROR 1、WARN 6、INFO 4，G002 由 340 归零，实质命中未误删。差异只在工具来源（包内 `sweep_projects.py` vs 独立项目 `tests/real_project_sweep.py`）。
- 诊断落点可核对：`9号编码器控制运动.smart` 出 I001+I003；`modbus rtu 主站/主站2`、`MODBUS RTU 变频器通信连接`、`modbustcp 主站/主站1` 出 G001（其中 4 个同时出 G003）。

### 20.3 状态标签与边界

包内批量扫描 25 工程=**已验证（本机一手实测）**；历史基线=同批工程复现一致；真机运行=未做；V3 加密工程不在本批样本内；导出仍是 CLI 外观 + 隔离引擎实例，不是纯 CLI，也不等于官方编译通过。扫描只读工程副本，未改 `D:/PLC` 原工程、未连 PLC、未下载或写寄存器。

## 二十一、PT/PV 零预设候选的核实与落地（4.6.0）

### 21.1 官方一手正文（2026-11-27 重新读取）

- 定时器页 `https://www.ad.siemens.com.cn/download/materialaggregation_439.html`（发布时间 2026-01-16）：原文"在使能输入 IN 接通时开始计时。当前值等于或大于预设时间时，定时器位接通。"；"要确保最小时间间隔，请将预设值 (PV) 增大 1。"；PT 允许形式含"常数"。
- 计数器页 `https://www.ad.siemens.com.cn/download/materialaggregation_432.html`（发布时间 2024-01-10）：原文"CTU：当前值 >= 预设值时，计数器位接通；CTUD：当前值 >= 预设值时，计数器位接通；CTD：当前值 = 0 时，计数器位接通。"；"计数器计数范围为0～32767。"；PV 允许形式含"常数"。
- 结论边界：官方**允许 0 作为常数形式**，并给出"≥ 预设值即置位"的比较关系，但**没有**"禁止 PT/PV=0"或"零预设必然立即置位"的原文。据此只落地 INFO 人工确认提示，不落地 ERROR，也不把推断写成官方结论。

### 21.2 本机工具实测

命令：`python scripts/smart_mcp_cli.py check-stl zero_operand.stl`（样本含 `TON T37, 0` 与 `CTU C5, 0`），返回 `valid=true / total=2 / invalid_count=0`，退出码 0。该结果来自外部 `smart200_mcp` 的 `stlcheck` 静态预检，**不是西门子官方编译，也不是真机运行验证**；只说明零常数在语法层可解析。

### 21.3 规则与验证层

- 新增 `T005`（PT 常数 0，TON/TOF/TONR）与 `C005`（PV 常数 0，仅 CTU/CTUD），严重度 INFO，`rules.json` 升 0.6.0；CTD 的 PV 是装载值且置位条件为"当前值=0"，语义不同，不套 C005。
- 能力边界：只看文本常数 0；变量运行时为 0、真机行为、官方编译均不在覆盖范围，逐条对照见 `references/rule-limitations.md`。
- 25 工程回归：用 `rules.json` 0.6.0 再跑同一批包内扫描（`.tmp_sweep/report25_v46.json`），25/25 成功，`by_rule` 仍为 G001 5 / G003 4 / I001 1 / I003 1，`by_severity` 仍为 ERROR 1 / WARN 6 / INFO 4，T005/C005 零命中；与 §20 的 0.5.0 结果逐项一致，新增规则未改变既有基线。
- 状态标签：官方正文=一手网页读取；零常数语法可解析=本机第三方引擎只读预检；25 工程无新增命中=本机一手实测；运行时行为=未验证；真机运行=未做。

## 二十二、边沿复用候选的澄清与跨块扫描（4.7.0）

### 22.1 官方一手正文

`https://www.ad.siemens.com.cn/productportal/Prods/s7-200-smart-portal/200SmartTop/programming/SBR_FAQ/FAQ.html`（《子程序调用的常问问题》，发布时间 2026-01-16）第 3 问原文要点：

- "每条上升沿下降沿指令都隐含一个布尔数据资源来存储上一次输入信号的'1'、'0'状态。"
- 示例：子程序 SBR_0 内用 IN1 接上升沿捕捉，主程序用 SM0.0 连续两次调用；M0.0 复位、M0.2 置位时，监控显示 M0.1 持续为 0、M0.3 保持为 1，并附两个扫描周期的状态表。
- 同一页第 4 问另述：内部使用定时器/计数器的子程序在同一时刻被多次调用，或同号资源被多个同时调用的子程序使用，会造成逻辑错误。

**澄清**：`EDGE_TRIG_REUSED` 原提案说"同一边沿条件被多处 EU/ED 复用"；按上述官方语义，每条 EU/ED 有自己的存储位，不同网络共用同一输入条件本身不是该提案的风险。真正风险是**同一条 EU/ED 所在子程序被多次调用**，存储位被多调用共享。原提案按原义关闭，不新增 lint 规则。

### 22.2 包内能力

`scripts/sweep_projects.py` 升 0.2.0：扫描导出的 AWL 明文，汇总"含 EU/ED 的子程序块被 CALL 超过一次"为 `cross_block_candidates`，每条候选带工程名、块名、CALL 次数和 EU/ED 计数；报告明确写"只作人工复核候选，不是 lint 规则/官方编译/真机结论"。0.3.0 追加 `scan_stats`（AWL 文件数、CALL 调用点、含沿指令块数、被多次调用子程序数），让"0 候选"可审计。纯文本回归 `tests/test_cross_block.py` 2/2 通过（有 EU 多次调用产出 1 条候选；无沿指令零候选）。

### 22.3 25 工程实测（本机一手）

条件同 §20：`--root D:/PLC --limit 25 --offset 0 --version v2 --cpu sr_st`，`rules.json` 0.6.0，`sweep_projects.py` 0.3.0，报告 `.tmp_sweep/report25_v47b.json`。

- 25/25 导出成功，`engines_fail=[]`，`visible_windows_detected=0`。
- 诊断与 4.5.0/4.6.0 基线逐项一致：ERROR 1 / WARN 6 / INFO 4（G001 5、G003 4、I001 1、I003 1），G002 零命中。
- 跨块扫描覆盖：108 个 AWL 文件、31 个 CALL 调用点、18 个含 EU/ED 的块，`edge_multicall_candidates=0`，`subprograms_called_multiple` 未出现（即无子程序被 CALL 超过一次）。
- 结论边界：0 候选是**扫过但没有**，不是没扫到；这批 25 个工程以点灯、循环、MODBUS/PROFINET 通信示例为主，子程序复用少，不能据此推断"现场程序普遍没有该问题"。

### 22.4 状态标签与边界

官方 FAQ=一手网页读取；跨块候选检测=本机纯文本回归；25 工程候选数=本机一手实测；真机验证=未做。逐块 lint 看不到主程序 CALL 次数，所以这件事**不能**塞进 `lint.py` 规则集；候选也不等于程序错误，是否真的出错取决于调用条件与存储位状态。

## 二十三、V3 工程离线可解性复核与 G2 V3.2 新指令（4.8.0）

### 23.1 纠正旧结论

4.7.0 及以前的 `mcp-and-binary.md` 写"V3 `.smartV3` 数据段加密、离线不可解"，**这句话过头了**。复核后改为三层：

| 层 | 能否离线 | 依据 |
|---|---|---|
| 外壳解密 + zip 解包 | ✅ 能（未设密码工程） | 公开逆向文档给出 AES-256-GCM、默认口令 `SMART200_V3_PRJ_KEY`、固定 IV/AAD |
| 符号表 / UDT / 状态图 / 元数据（XML） | ✅ 能 | 解出即明文，字段级可用 |
| 块内指令逻辑（`.poubin`）/ 数据块（`.dbbin`）/ 系统块（`.bin`） | ❌ 不能 | 二进制段布局未逆向完 |
| 口令保护工程 | ❌ 不能 | GCM 强认证，不做口令猜测 |

### 23.2 本机一手实测

- 样本：`D:/PLC/smart200/项目 1.smartV3`（版本串 `R03.00.01.00`）、`D:/PLC/smart200/S7 200 SMART G2 运动控制.smartV3`（`R03.01.00.00`）。
- 结果：两者保护标志均 `0002`（未加密），各解出 **21 个 zip 条目**；`m_mGlbVarTables.xml` 分别为 90 424 B / 96 235 B；程序块 9 个 / 8 个（`MAIN`、`SBR_0`、`INT_0`、`FB_0`、`MC_*`）。
- 符号表：`项目 1` 解析出 462 个命名变量、6 张表（系统变量表 389、I/O 变量 40、POU Variables 28、FB实例表 11、变量表 1 共 7、常量表 1 共 5）。
- zip 条目名为 **GBK**，按 UTF-8 读会乱码，需 cp437→GBK 回转；本包 `scripts/v3_unpack.py` 已处理。

### 23.3 G2 V3.2 新指令与规则影响

官方《S7-200 SMART G2 V3.2 新功能概述》（2026-08-26）列出 8 条新指令：`R_TRIG`、`F_TRIG`、`CTU_DINT`、`CTD_DINT`、`CTUD_DINT`、`IEC_TON`、`IEC_TOF`、`IEC_TONR`。

- 改前实测（`lint.py` 0.6.0 + `rules.json` 0.6.0）：这 8 条全部落进 G002「未纳入本版规则集」，只提示不判错，**未产生 ERROR 误报**——因为定时器/计数器规则只认 `TON/TOF/TONR` 与 `CTU/CTD/CTUD`，新指令不在其操作数分支里。
- 4.8.0 处理：纳入 `KNOWN_MNEMONICS`（不再刷 G002），**不立操作数规则**（形式未经引擎逐条核实，凭猜会造假阳性）；`sweep_projects.py` 0.3.1 把 `R_TRIG`/`F_TRIG` 与 `EU`/`ED` 一起纳入跨块复用候选统计。
- 25 工程复扫（`sweep_projects.py` 0.3.1 + `rules.json` 0.6.1）：25/25 成功、`engines_fail=[]`，ERROR 1 / WARN 6 / INFO 4 与 4.7.0 基线逐项一致，跨块候选仍 0（108 AWL / 31 CALL 点 / 18 含沿块）；V2 样本里本就没有 `R_TRIG`/`F_TRIG`，扩集不改变结论。报告 `.tmp_sweep/report25_v48.json`。
- golden 新增 `tests/v32_instructions.stl`：7 条新指令样本，断言 exit 0、零诊断，防以后把新指令误判成错误。用例数 11 → 12。

### 23.4 状态标签与边界

公开逆向文档=二手（单一来源，未交叉验证其加密参数推导过程）；**解密成功=本机一手实测**（两例真实 `.smartV3` 解出 zip 并解析符号表）；块内逻辑不可读=依据该文档自述的未解项，本机未尝试重建设施；V3.2 新指令清单=官方页一手读取；新指令操作数语义=**未验证**，故不立规则。真机运行、官方编译仍未验证。

## 二十四、点表导出与引擎侧只读 CLI（4.9.0）

### 24.1 本机一手实测

| 能力 | 命令 | 实测结果 |
|---|---|---|
| 块结构概览 | `smart_mcp_cli.py overview <工程>` | 4.4 秒返回：3 块 / 4 网络 / 21 条指令；`never_called=["SBR_0","INT_0"]`；`referenced_but_missing=[]`（样本 `D:/PLC/smart200/smart200项目/2s循环闪烁.smart`） |
| 整工程导出 | `smart_mcp_cli.py export-all <工程> --out <目录>` | 退出码 0，产出 `MAIN.awl`、`SBR_0.awl`、`INT_0.awl`；输出标 `layer=engine_injection`、`pure_cli=false` |
| 点表导出 | `io_table.py <工程.smartV3> --only io` | `项目 1.smartV3` 出 38 行 I/Q；`--only v` 出 2 行（VD16 当前位置、VD20 当前速度） |

### 24.2 分层结论

- `io_table.py` 走 V3 离线解包（§二十三），**真纯 CLI**：不启动软件、不联网、不需要引擎。
- `overview` / `export-all` 走隔离 MicroWIN 实例，属"CLI 外观 + 引擎自动化"，输出必须带 `pure_cli=false`；它们的返回值不是官方编译结论。
- `overview` 的 `never_called` / `referenced_but_missing` 是跨块信息，逐块 lint 拿不到——这也是为什么跨块能力只能放在扫描层或引擎层。

### 24.3 状态标签与边界

引擎侧两项=本机一手实测（单工程样本，未做多工程统计）；点表=本机一手实测（两例 V3 工程）。三条 AWL 硬规矩（编码/SAVEAS/导出带依赖块）来自上游项目 README 的实测记录，**二手**，本机未逐条复现；引用时写"上游实测记录"。点表不含程序逻辑，未命名点不出现；`never_called` 只说明没被调用，不等于死代码该删。

## 二十五、跨块体检（5.0.0）

### 25.1 为什么必须单开一层

`lint.py` 只看单个 AWL 文件，同一地址在两个子程序里各写一个 `=` 线圈，逐块永远合法。要发现这类问题必须拿到**全工程**的地址读写表，只能走引擎 `smart_xref`。

### 25.2 本机一手实测

| 项 | 命令 | 结果 |
|---|---|---|
| 引擎侧体检 | `xref_audit.py <工程>` | 21 秒；2 条 INFO（X4：`SBR_0`、`INT_0` 从未被 CALL 且未被 ATCH）；`layer=engine_injection`、`pure_cli=false` |
| 离线复算 | `xref_audit.py --from-json xref.json --overview-json ov.json` | 与引擎侧结果一致（2 条 X4），不启动任何实例 |
| 权威判据 | `smart_mcp_cli.py validate <工程>` | 自动取块清单（MAIN/SBR_0/INT_0），`all_valid=true`、`completed=true` |
| 交叉引用耗时 | `smart_xref` | 14.3 秒（单工程） |

### 25.3 状态标签与边界

引擎侧与离线复算=本机一手实测（单工程样本，未做多工程统计）；X1~X5 的判定规则=本包自定，非官方；xref 的读写方向=上游启发式，**未与软件界面逐条比对**。X5 才是编译会挂的硬错误，X1~X4 只是复核候选。`never_called` 不等于死代码该删。真机运行、官方编译仍未验证。

## 二十六、SIM7-200 与引擎闪窗根因（5.1.0）

### 26.1 SIM7-200（GitHub，README 一手读取，未安装运行）

`seikosantana/SIM7-200`（Python，2026-10-06 创建，0 star / 1 fork）：吃 MicroWIN SMART 纯文本 AWL 导出件，跑扫描周期解释器，内存暴露为 Modbus TCP 从站，带 Web GUI 单步/强制。支持子集 `LD/LDN/A/AN/O/ON/ALD/OLD/LPS/LPP/=/S/R/EU/TON/CALL/MOVB/MOVW/MOVD/AB=`；用 `*.sim.json` 声明 AWL 清单、扫描顺序、初值与端口。README 未写许可协议 → **许可待确认**。未覆盖 TOF/TONR、计数器、比较算术、中断、HSC/PTO、GET/PUT、PID。状态：**二手文档核实，本机未运行**，扫描语义未与真机比对。

### 26.2 闪窗根因（本机一手定位）

`smart200_mcp/engine.py:142` 的 `launch_instance()` 是裸 `subprocess.Popen([mwsmart, project])`，**没有 STARTUPINFO**。`smart200ctl` 通过 `install_launch_patch` 替换该函数实现隐藏启动，但 5.0.0 新加的 `overview`/`export-all`/`xref`/`validate` 直接调 `server` 层，**绕过了补丁**，于是窗口可见。批量跑 3 个工程各 2 次调用 → 任务栏出现 6 个实例图标。

修法：两个入口都调 `_install_quiet()`（`ctl.install_launch_patch(engine, paths, visible=False)`）；并把 audit 的两次调用合并为一次（块信息从 `smart_xref.calls` 推导）。实测：21 秒 → 5 秒，运行后残留进程 0。

### 26.3 状态标签与边界

闪窗根因=本机一手定位（读源码 + 观察进程）；修复后耗时与残留=本机一手实测；`--audit` 只有 3 工程冒烟，**25 工程全量未跑**；SIM7-200=二手文档。零闪现仍未做到，`startup_flash_detected=true` 的历史记录继续有效。

### 26.4 通信宿主残留（5.1.1，本机一手）

现象：跑完 6 次引擎调用后，任务管理器里 `commL8Host.exe` 有 8 个，创建时间 14:44:37–14:53:28，与我每次调用一一对应；`MWSmartV3.exe` 已全部退出。父 PID 均为 `svchost`（1756），**按父进程追不到**。

处置：手工结束这 8 个（用户已授权"把后台关了"），并用 `scripts/quiet_engine.py` 在每次调用前后取 PID 差集，只清本次新增的宿主。实测一次完整调用后：`commL8Host`=0、`MWSmartV3`=0、`python`=0。

边界：不做按名批量清理（会误伤用户自己的 MicroWIN/TIA）；差集法在"调用前已有残留"时不会误清。

## 二十七、V2 `.smart` 离线解包（5.2.0）

### 27.1 为什么要做：98.7% 的工程以前是盲区

统计 `D:/PLC/smart200/` 全库：`.smart` **147** 个、`.smartV3` **2** 个。4.8.0 起本包只支持 V3 离线解包，等于把 147 个现场工程挡在门外——要看一眼符号表就得开一次 MicroWIN（4～20 秒 + 弹窗），而这正是用户反复投诉的痛点。

### 27.2 格式核实（外部来源 + 本机实测双向确认）

来源 `wpyoga/s7-200-smart-project-file`（GitHub，Kaitai Struct，6★）的 `doc/MicroWIN SMART V2.x file format.md`、`Symbol Table.md`、`Program Block.md`。

按文档逐字段核对真实文件 `2s循环闪烁.smart`（8542 B），**逐字节吻合**：

- 魔数 `53 48 33 00`（`SH3\0`）+ `R02.04.00.00`
- 偏移 0x70 起是 `78 9c`，标准 zlib
- 解压体首段：`1c`（编辑器版本 28 = V2.8）+ `d0 00 c9 00 66 00 01 00` + `03` + `02 00 00 00`（站号 2）+ `c0 a8 00 01`（192.168.0.1）+ `00` + `18 00` + `"V02.08.02.01_01.02.00.01"` + `00` + `0a 00` + `"2s循环闪烁"` + `00` + `00`（LAD）+ 3 B 空

该仓库同时独立给出了 V3 的全部常量（256 字节头、`R03.xx`、0x78 保护标志 `0002`/`0001`、AES-256-GCM、默认口令 `SMART200_V3_PRJ_KEY`、同一 IV/AAD），与本包 4.8.0 的逆向结论**完全一致**——两条独立路径互证。

### 27.3 全库实测结果

| 项 | 结果 |
|---|---|
| V2 工程解析成功 | **147 / 147**（0 失败） |
| 块数分布 | 3 块 ×116、4 块 ×4、5 块 ×13、6 块 ×1、7 块 ×6、8 块 ×2、9 块 ×4、10 块 ×1 |
| 用户命名变量合计 | 1413 个 |
| 符号表张数 | 每工程 2 张（`表格 1` + `系统符号`），系统符号表固定 279 条 |
| 表头定位命中 | 147/147 **唯一命中**，无多命中、无零命中 |

### 27.4 地址解析正确性的依据

系统符号表 279 条是免费的"标准答案"：`Always_On`=SM0.0、`First_Scan_On`=SM0.1、`Retentive_Lost`=SM0.2、`RUN_Power_Up`=SM0.3、`Clock_60s`=SM0.4、`Clock_1s`=SM0.5，与西门子定义逐条吻合。位地址按"从 X0.0 起第几位"换算（偏移 7 → `I0.7`，偏移 8 → `I1.0`），若换算写错，这 279 条会立刻错位。

### 27.5 与 AWL 导出真值的交叉核对（25 工程）

拿 `tests/../.tmp_sweep/report25.json` 里引擎导出 AWL 的块数当真值，与离线块数对比：

- **13 / 25 完全一致**
- 其余 12 个差异**全部**是库子程序：`modbus rtu 主站` 离线 3 / AWL 7（差 4 个 `MBUS_*`）、`GET PUT主1` 离线 3 / AWL 4（差 1 个 `ETH0_*`）等
- 在解压体里能搜到 `MBUS_CTRL`/`MBUS_MSG` 的**引用记录**（`02 03 <n> E9 03 ...`），但没有独立的 POU 头——块体在指令库里

结论：离线块数 = **用户程序块**，与引擎导出（用户块 + 库块）本就不该相等。这一点必须写进回答里，否则会被当成解析 bug。

### 27.6 口令保护的语义（与 V3 不同，容易答错）

V3 口令保护 = GCM 强认证，**离线完全不可解**（退出码 4）。
V2 口令只挡"软件打开"：zlib 流本身不加密，`salt` 与 64 B 哈希只是校验用。所以**口令保护的 V2 工程仍可离线读全部符号表与块清单**。本包会明确打印提示，但不做口令猜测、不绕过任何保护。

### 27.7 复现命令

```bash
python scripts/v2_unpack.py info    "D:/PLC/smart200/smart200项目/2s循环闪烁.smart"
python scripts/v2_unpack.py blocks  "工程.smart"
python scripts/v2_unpack.py symbols "工程.smart" --table 表格 --json
python scripts/io_table.py          "工程.smart" --out 点表.csv   # V2/V3 自动识别
python tests/test_v2_unpack.py                                     # 23 项，自拼夹具
```

### 27.8 边界

- 逐网络指令逻辑拿不到（cell 记录字段布局未逆向完），与 V3 的 `.poubin` 同一处境。
- WORD/INT、DWORD/DINT/REAL 只能按尺寸（2/4 字节）区分，无法细分。
- 不解析 POU 局部符号表（`B9 0B`）——点表不需要局部变量。
- 只读：不写、不改、不重打包。

## 二十八、符号表离线体检（5.3.0）

### 28.1 动机：编译通过证明不了程序是好的

上游 `bulaofen0036-coder/Smart200-MicroWIN-MCP` 的实测结论（其 README "五关验证" 一节）：**未定义的符号名不会让编译报错，而是让整个网络变成无效程序段，`COMPILE ret=0` 照样返回成功**。所以"编译过了"这句话在现场几乎没有信息量。符号表这一层的问题是最上游的成因，而且**纯离线就能查**，不需要开软件。

### 28.2 规则与依据

| 规则 | 查什么 | 依据 |
|---|---|---|
| `S1` | 名称重复（同名同址 / 同名不同址） | 同名不同址时引用指向不确定 |
| `S2` | 地址重叠（**位级**） | `VD0` 占字节 0–3，`VW0` 占 0–1，`VB0` 占 0，`V0.0` 占字节 0 第 0 位 → 全算重叠 |
| `S3` | 类型与地址形式矛盾 | BOOL 必须带 `.位号`；BYTE/WORD/DWORD/STRING 必须不带 |
| `S4` | 有名无地址 / 有地址无名 / 地址非法 | 编辑残留与非法地址都会让网络失效 |
| `S5` | V3 `sFlags` 问题位 | `wpyoga/s7-200-smart-project-file` 的 `Symbol Table.md` 位定义 |
| `S6` | V2 条目标志位 | 同上文档的"独立符号表条目"末尾 2 字节 |

V3 `sFlags` 位映射（b14 注释被改属正常编辑，**不报**）：b11 地址重叠 WARN、b9 初值格式错 INFO、b8 初值非法 WARN、b6 地址格式错 WARN、b5 地址值非法 WARN、b4 绑定但空址 INFO、b3 名为空 INFO、b2 名非法 WARN。

V2 标志字（本包按 `%04x` 输出后回转）：`0x0010` 重复或地址列有问题 WARN、`0x0030` 无效常量 WARN、`0x0020` 只有名字 INFO、`0x0008` 名称为空 INFO。

### 28.3 全库实测

| 项 | 结果 |
|---|---|
| 工程数 | **149**（147 V2 + 2 V3） |
| 体检成功 | **149 / 149**，0 失败 |
| `S2` 命中 | 6 处，分布在 **4** 个工程（全部 WARN） |
| `S4` 命中 | 13 处，分布在 **8** 个工程（全部 INFO） |
| `S1` / `S3` / `S5` / `S6` | 全库 **零命中** |

`S2` 六条逐条核对，全是真问题：

- `自动售货机 mov指令fill指令.smart`：`模式选择(VB0)`、`实际大R(VD0)` 重叠；`币数(VB1)`、`实际大R(VD0)` 重叠
- `自动售货机 比较指令.smart` / `转化.smart`：`币数(VB0)`、`实际大R(VD0)` 重叠
- `高速计数器控制 推杆 教版.smart`：`总数据(VD0)` 压住 `数据1(VW0)` 与 `数据2(VW2)`

`S4` 命中主要是"有地址但没命名"（`VD24`、`I0.0`、`Q0.6`、`Q0.7` 等）与"地址非法"（尺寸码 `0x40`）。

### 28.4 首版两处误报（已修，记录以免重犯）

1. **空行被当成"变量名非法"**：空行的 `sFlags` 是 `0x0C`（b2+b3 同时置位），只按位判会把每条空行都报出来。修正：名称为空时 b2/b3 都不报。
2. **FB 实例被当成"有名无地址"**：`初始轴`/`启动轴`/`回原轴` 这些 FB 实例本来就没有地址（编译器自动分配 `DB2.DBX…`）。修正：表名含 `FB` 或 `实例` 时跳过。

另外把"有地址无名"从"一条一个"改成**按表汇总一条**——`I/O 变量` 表有 32 个预置行，逐条报会直接淹没真问题。

### 28.5 测试里自查出的一处夹具错误

原断言写"`VW10` 与 `V10.3` 互不相干、不许报"，实际 `VW10` 占字节 10–11、`V10.3` 占字节 10 第 3 位，**真的重叠**。这说明 `S2` 的位级模型是对的，是夹具写错了。顺势把"字地址压住别人的位"单独立成一条断言。

### 28.6 复现命令

```bash
python scripts/symbol_audit.py "工程.smart"                # 退出码 1 表示有 WARN/ERROR
python scripts/symbol_audit.py "工程.smartV3" --json
python scripts/symbol_audit.py "工程.smart" --only S2,S3
python tests/test_symbol_audit.py                          # 26 项，纯字典夹具
```

### 28.7 边界

- `S2` 是"该地址被这个符号占用"的**静态判定**，不是真实读写分析；`T/C/HC/AC` 各自独立编号空间，不参与重叠判定。
- 全部结论是**复核候选**，不是官方编译结论，也不是真机结论。
- `S3` 只判"位地址 vs 字地址"这一层：V2 的 WORD/INT、DWORD/DINT/REAL 只能按尺寸区分，无法细分。
- 系统符号表默认排除（V3「系统变量表」/ V2「系统符号」），`--include-system` 才查。

## 二十九、离线取 CPU 型号与固件（5.4.0）

### 29.1 一条被推翻的外部结论

上游 `bulaofen0036-coder/Smart200-MicroWIN-MCP` 的 `docs/FORMAT.md` 明确写：

> 离线拿不到当前 CPU 型号（工程存模块 ID），改由 UI 层读

本机实测：**V2 和 V3 都能离线取到**，而且都能同时取到 CPU 固件版本。

### 29.2 V3 的取法

解密后的 zip 里有 `<工程名>/<工程名>.devproj`（明文 XML），`<device>` 元素的属性直接带型号：

```xml
<device version="31" name="S7 200 SMART G2 运动控制" MajorVersion="302" MinorVersion="0"
        BuildNumber="0" InstallNumber="2" BaudRate="1" DeviceType="CPU ST32">
  <creation>V03.02.00.00_00.00.00.02</creation>
  <DeviceVer>V03.02.00_00.00.00.00</DeviceVer>
  <TimeOBCompiled>2026-11-20 17:43:04.656</TimeOBCompiled>
```

注意 `DeviceType` 值里**有空格**（`CPU ST32`），用 `\w+` 之类的正则会在空格处截断，必须按 `"([^"]*)"` 取值。

### 29.3 V2 的取法

解压体里是一条结构化记录，不是散落的字符串：

```
08 00 | 43 50 55 20 53 54 33 30 | 00 | 15 00 | 56 30 32 2e 30 35 2e 30 31 5f 30 30 2e 30 30 2e 30 31 2e 30 30
长度8  | "CPU ST30"                | NUL| 长度21 | "V02.05.01_00.00.01.00"
```

即 `[u16 长度][型号][0x00][u16 长度][固件串]`。解析时在型号串之后试 0/1/2 三个偏移找"以 V 开头、含 ≥3 个点"的串，容掉那个 NUL。

### 29.4 覆盖率

| 项 | 结果 |
|---|---|
| V2 有型号 | **147 / 147** |
| V2 有固件 | **147 / 147** |
| 每工程不同型号串个数 | 全部为 **1**（不是硬件目录列表） |

型号分布：`CPU ST30` ×96、`CPU ST20` ×46、`CPU ST40` ×3、`CPU ST60` ×2。

V3 两例：`项目 1.smartV3` → `CPU ST40` / `V03.00.01_00.00.00.00`；`S7 200 SMART G2 运动控制.smartV3` → `CPU ST32` / `V03.02.00_00.00.00.00`。

"每工程只有一个型号串"是判断"它是配置值而非目录条目"的主要依据——若是硬件目录，一个工程里会列出十几种型号。

### 29.5 必须守住的口径

**工程里配的型号 ≠ 实际硬件型号。** 上游遇到过现场件：工程配 `ST20`、实际硬件 `ST32`。所以输出一律写"工程里配的，不是从 PLC 读回的"，真实硬件仍以软件"系统块"或 UI 读到的为准。这一条已写进 SKILL.md 验收清单第 18 条，并由 `tests/test_unpack_info.py` 用源码断言守住（两处输出文案必须含"不是从 PLC 读回的"）。

### 29.6 复现

```bash
python scripts/v2_unpack.py info "工程.smart"
python scripts/v3_unpack.py info "工程.smartV3"
python tests/test_unpack_info.py     # 15 项
```

## 三十、V3 类型库与 FB 接口离线提取（5.5.0）

### 30.1 `m_aUdtTable.xml` 不是"UDT 表"

文件名误导。实际内容是**类型库**，根元素 `Typelist`，两类子元素：

| 元素 | 含义 | 例 |
|---|---|---|
| `TypeArray` | 数组类型 | `REAL[4]`、`SYS_AXIS[16]`、`SYS_CAM_NODE[65535]`、`DWORD[32]` |
| `TypeFBUserDef` | FB 定义 | `MC_Power`、`MC_Home`、`MC_MoveAbsolute`、`MC_MoveRelative`、`MC_MoveJog`、`FB_0` |

`TypeFBUserDef` 的 `UserDefElement` 子元素就是成员表：`iecname`（成员名）、`type`（类型）、`vartype`（方向）、`DataTypeMask`（类型掩码）。

### 30.2 关键坑：`size` 是成员个数

```
<TypeFBUserDef name="MC_Power" size="11" typeclass="Userdef">
  ... 11 个 <UserDefElement> ...
```
`size="11"` 与 11 个成员一一对应。**按字节理解会全错**——`MC_MoveAbsolute` 的 `size="23"` 不是 23 字节（含 3 个 REAL 就 12 字节了，再加上其它成员远超 23）。

### 30.3 同一 FB 在不同工程里成员数不同

| 工程 | `MC_Power` 成员数 | 多出来的成员 |
|---|---|---|
| `项目 1.smartV3` | 11 | `t_Status`、`t_Valid`、`t_Error`、`t_ErrorID`、`LastEn` |
| `S7 200 SMART G2 运动控制.smartV3` | 6 | —（只有公开接口） |

所以回答"某指令有哪些参数"时必须说明**这是哪个工程里的定义**，不能说成"西门子官方定义"。

### 30.4 实测清单

`项目 1.smartV3`：4 个数组类型 + 6 个 FB（`FB_0` 0 成员、`MC_Power` 11、`MC_Home` 16、`MC_MoveAbsolute` 23、`MC_MoveRelative` 22、`MC_MoveJog` 21）。

`S7 200 SMART G2 运动控制.smartV3`：3 个数组类型 + 5 个 FB（`MC_Power` 6、`MC_Home` 9、`MC_MoveAbsolute` 15、`MC_MoveJog` 13）。

`MC_MoveAbsolute` 成员顺序（G2 工程，15 个）：`Axis`(SYS_AXIS*)、`Execute`(BOOL)、`Position`(REAL)、`Velocity`(REAL)…

### 30.5 未验证的部分

本机两例都**没有用户自定义 UDT**，只有库类型。用户 UDT 会不会以别的元素名出现（或嵌在别处）没有样本可验，所以文档里明确写"该路径未验证"，不臆测。

### 30.6 复现

```bash
python scripts/v3_unpack.py types "工程.smartV3"
python scripts/v3_unpack.py types "工程.smartV3" --only MC_
python scripts/v3_unpack.py types "工程.smartV3" --json
python tests/test_unpack_info.py    # 23 项
```

## 三十一、整库离线盘点：为什么"不导 AWL"也能盘清一库工程（5.6.0）

### 31.1 动机：批量的真实成本在引擎，不在解析

`sweep_projects.py` 要跑规则 lint（T/C/I/M/G 那套）就必须有 AWL，而 AWL 只能由引擎导出——
每个工程起一次 `MWSmart.exe`，4～20 秒，25 个工程就是几十分钟，全库 149 个要到小时级。
但**"这一库工程都是什么状况"这个问题，根本不需要 AWL**：

| 想知道的 | 需要 AWL？ | 离线可得？ |
|---|---|---|
| CPU 型号 / 固件 | 否 | ✅ `v2_unpack info` / `v3_unpack info` |
| 块清单（OB/SBR/INT/FB） | 否 | ✅ V2 块头 / V3 `.poubin` 条目 |
| 符号表规模、用户变量数 | 否 | ✅ 符号表解析 |
| 地址重叠 / 类型错配 / 标志位 | 否 | ✅ `symbol_audit` S1–S6 |
| 双线圈、未调用块、指令统计 | **是** | ❌ 需 AWL |

于是把前四行组合成 `project_inventory.py`，让用户按需分层：摸家底用盘点，查规则才导 AWL。

### 31.2 实测：149 个工程 1.59 秒

`D:/PLC/smart200`（147 V2 + 2 V3）：

```
合计 149 个工程：块 556 / 用户变量 1523 / WARN 6 / INFO 13 / 读取失败 0
```

- 块 556、用户变量 1523（= V2 1413 + V3 110）、WARN 6（全为 S2）、INFO 13（全为 S4），
  与 5.2.0 / 5.3.0 / 5.5.0 三轮分别统计的分项数字**逐项对得上**，没有互相矛盾。
- 对比：同样 149 个工程走 AWL 导出，按每工程 10 秒保守估约 25 分钟，且会在任务栏刷 149 次实例。

### 31.3 一个必须拆开的坑：系统符号 ≠ 用户变量

初版把符号表里所有"有名字的条目"都算成变量，结果**每个 V2 工程都显示 279**——
那是软件内置的系统符号表（`Always_On`=SM0.0、`First_Scan_On`=SM0.1、`Clock_1s`=SM0.5 等），
每份工程都带一份完整副本。混在一起，"变量数"这个字段就彻底失去信息量。

改成两列：`用户变量`（排除 `系统符号`/`系统变量表` 两张表）+ `系统符号`（单列计数）。
拆开后本机多数练习工程是 0～10 条用户变量，V3 两例是 73 / 37 条——这才是有意义的数字。

### 31.4 降级策略：坏文件不许把整库盘点打断

盘点的价值在"一次看全"，所以任何一个工程读失败都**不能抛异常**，只能降级成一行带备注的记录：

| 情况 | 处理 |
|---|---|
| 有魔数但没 zlib 流（截断/损坏） | 备注"读取失败：FormatError"，其余列留空 |
| V3 口令保护（`SystemExit(4)`） | 备注"读取失败：口令保护（V3 离线不可读，需软件另存副本）" |
| V3 不是 R03 或文件太小（`SystemExit(2)`） | 备注"读取失败：格式不受支持（exit 2）" |
| V2 口令保护 | **不失败**，照常解析，备注"口令保护（离线仍可读）" |
| 符号表条目解析中断 | 照常出行，备注追加"表解析中断：<表名>" |

### 31.5 复现

```bash
python scripts/project_inventory.py "D:/PLC/smart200"
python scripts/project_inventory.py "D:/PLC/smart200" --out 盘点.csv
python scripts/project_inventory.py "D:/PLC/smart200" --json
python scripts/project_inventory.py "D:/PLC/smart200" --markdown --limit 20
python tests/test_project_inventory.py    # 33 项
```

## 三十二、块体尺寸：离线判断"哪个块被改过"（5.7.0）

### 32.1 问题：符号表是空的，差异全在梯级里

做 `project_diff.py` 时先只比了"块清单 + 符号表 + 地址占用"，在 32 对同题多版工程上只命中 **7 对**。
原因很实在：本机多数 V2 练习工程**符号表是空的**（`表格 1` 里 5 行全无名），
块名也一模一样（`MAIN`/`SBR_0`/`INT_0`），真正的改动全在梯形图里。

于是要找一个新的、可离线算的"内容变了没有"的信号。想到的是**块在工程文件里占多大**。

### 32.2 V2 的取法：块跨度

块头是定长的 35 字节（`08` + 类型 + 索引 + `01000000` + 16 空 + `0D 00` + 名字长度前缀），
所以块头的字节偏移是可枚举的。**相邻两个块头的偏移差**就是前一个块的存储跨度：

```
2s循环闪烁.smart   MAIN@0x081e  SBR_0@0x2150  INT_0@0x246e
                   MAIN span 0x1932 = 6450 B
2s循环闪烁3.smart  MAIN@0x081f  SBR_0@0x1d0c  INT_0@0x202a
                   MAIN span 0x14ED = 5357 B   ← 差 1093 B
```

最后一个块没有"下一个块头"，一开始拿文件尾当上界，结果 `INT_0` 虚报 41775 B——
因为它把符号表、数据块、状态图、CPU 信息全吞进去了。

**解法**：符号表段的起点是 `06 <u16 表数>`，紧跟其后是 `08 B8 0B` 的表头。
本机 **147/147** 工程的第一个 `08 B8 0B` 之前 3 个字节都是 `06`，且符号表段**恒在程序块之后**
（147/147，0 例外）。于是最后一个块的上界 = `first_table_offset - 3`，
`INT_0` 的跨度从 41775 B 变成合理的 **759 B**。全库复验：147 个工程、0 个跨度缺失、0 个异常。

### 32.3 V3 的取法：`.poubin` 未压缩长度

V3 更简单——块体就是 zip 里的 `<块名>.poubin` 条目，`ZipInfo.file_size` 是**未压缩**的真实大小，
比 V2 的跨度还准（跨度里含块头与对齐填充）。代价是 `.poubin` 内部仍然不透明。

### 32.4 效果：命中率 7/32 → 22/32

| 口径 | 32 对同题工程里能指出差异的 |
|---|---|
| 块清单 + 符号表 + 地址占用 | 7 对 |
| 再加**块体尺寸** | **22 对** |

典型例子：`定时器训练1 → 定时器训练2` 的符号表与块清单**完全一致**，
只有尺寸说话——`MAIN 11769 → 10235（-1534 B）`。

剩下的 10 对里，4 对是**字节完全相同的副本**（md5 一致，报 0 正确），
6 对是文件差 1～126 B 但所有结构指标一致（`图形切换` 25900 vs 25901）。
对这 6 对，工具不装作"两版一样"，而是明说：

> 但两个文件并不相同（25900 B vs 25901 B，md5 不同）：差异落在本工具不解析的区段
> （块内网络记录、系统块、时间戳等），要定位必须开软件逐块对比。

### 32.5 必须守住的口径

- 尺寸是**代理**，不是指令条数，也不是官方长度字段。
- **尺寸变了 → 内容一定变了**（这个方向可信）。
- **尺寸没变 → 不代表内容没变**（改得跟原长度一样长时看不出来）。反方向不成立，不能反推。
- 跨度相同、md5 相同 → 才能说"两版字节完全一样"。

### 32.6 复现

```bash
python scripts/project_diff.py A.smart B.smart
python scripts/project_diff.py A.smart B.smart --markdown
python scripts/project_diff.py A.smart B.smart --json
python tests/test_project_diff.py    # 34 项
python tests/test_v2_unpack.py       # 25 项（含块跨度）
```

## 三十三、系统符号表：每份工程都自带一份 SM 区手册（5.8.0）

### 33.1 发现：不用查手册，工程文件里就有

每份 `.smart` / `.smartV3` 都内置一份完整的**系统符号表**（V2 里表名叫 `系统符号`，
V3 里叫 `系统变量表`），带地址、名称、类型和中文说明。`symbol_audit` 一直把它整表排除
（因为比它没有意义），但它本身是一份很有用的资料：学习者最常问的"SM0.1 是什么"
"时钟位有哪些""HSC0 的状态位在哪"，答案全在里头。

于是把它单独抽出来做成 `scripts/sys_symbols.py`，并把三份合并成 `references/system-symbols.md`。

### 33.2 三份表，不是三个平行版本，是**包含**关系

| 版本 | 条数 | 证据 |
|---|---|---|
| V2（`SH3\0`，如 V2.8） | **279** | 147 个工程里**逐条一致**（147/147 同一份内置表） |
| V3 G1（ST40 / V03.00.01） | **389** | 本机唯一 G1 工程 |
| V3 G2（ST32 / V03.02.00） | **448** | 本机唯一 G2 工程 |

两两 `diff` 的结果：

```
G2(448) vs G1(389)：只在 G2 有 59 条，只在 G1 有 0 条
G2(448) vs V2(279)：只在 G2 有 169 条，只在 V2 有 0 条
G1(389) vs V2(279)：只在 G1 有 110 条，只在 V2 有 0 条
```

**"只在旧版有"全部为 0** —— 新版只增不减。448 = 279 + 110 + 59 完全吻合。

这条包含关系正好解释一个高频困惑：**手册里写的 SM 位，旧 CPU 可能根本不认**。
例如 `SM2000.4`、`SM361.x`、`SMB2030+` 这些在 V2 的 279 条里都没有。

### 33.3 另一类差异：同址不同文

同址比对发现 54～67 处**说明文字**不同（名称完全一致），例如
`Clock_60s` 的说明在 V2 里以半角 `.` 结尾、在 V3 里是全角 `。`，另有若干措辞微调。
这不是数据错误，是不同版本软件内置的文案更新。合并表以 **V2 那份为基准**，差异用
`sys_symbols.py diff` 看，不在文档里重复列两版。

### 33.4 数据质量：41850 行全干净

149 个工程 × 各自条数 = 41850 行，检查结果：

- 无空名称（0 行）
- 无空说明（0 行）
- 无同址两名（0 处）
- 地址上限都是 `SMW98`，但新版在中间插了很多位

### 33.5 一个会毁掉整张表的坑：多行说明

系统符号的说明**是多行的**。例如 `SMW116 EM6_Alarm` 的说明跨两行。第一次生成表格时
直接原样输出，结果一行表格被拆成两行，整张 448 行的表在 Markdown 里全乱。

修法：单元格统一 `" ".join(str(v).split())` 压平空白，并把 `|` 转义成 `\|`。
验证方式是**数每行的竖线个数**：主表 450 行（448 数据 + 表头 + 分隔）列数必须全部一致。
`tests/test_sys_symbols.py` 里专门造了一条 `第一行\n第二行` 和一条 `a|b` 守这个回归。

### 33.6 复现

```bash
python scripts/sys_symbols.py show "工程.smart" --grep 时钟
python scripts/sys_symbols.py show "工程.smart" --area SM --grep HSC
python scripts/sys_symbols.py diff 旧工程.smart 新工程.smartV3
python scripts/sys_symbols.py union A B C --labels "V2（V2.8）","V3 G1（V3.0）","V3 G2（V3.2）" --out 表.md
python tests/test_sys_symbols.py    # 24 项
```

## 三十四、索引为什么会烂：把"会变的数字"关进生成块（5.9.0）

### 34.1 三个错，全是"手写数字"造成的

在重做索引时逐个核对，发现原 `references/project-index.md` 里有三处硬伤：

| 原文 | 实际 | 性质 |
|---|---|---|
| 共 **140** 个 `.smart` 工程 | **147 V2 + 2 V3 = 149** | 加工程后没更新 |
| **22** 份笔记、**160** 张截图 | **9** 份笔记、**165** 张截图 | 当初就是估的 |
| 文件头 `SH3\0R02.40.00.00` | 版本串 **`R02.04.00.00`** | **写错了**，且错了很久 |

第三条最难看：我们自己的 `v2_unpack.py` 从 5.2.0 起就按 `R02.04.00.00` 解析，**147/147 通过**，
也就是说代码一直是对的、文档一直是错的，而且没人发现——因为没人会拿文档里的字符串去对代码。

### 34.2 修法：会变的数字只允许存在一处

不是"这次把数字改对"，而是**把数字从正文里赶出去**：

- 正文写"约 150 个工程"这种不会立刻过期的说法；
- 精确数字只出现在两个**自动生成块**里：

```
<!-- GEN:stats -->  …统计（工程数/格式分布/CPU 分布/目录分布）
<!-- /GEN:stats -->
<!-- GEN:list  -->  …按六阶段分组的全量清单（每工程：格式/CPU/块数/用户变量/目录）
<!-- /GEN:list  -->
```

`build_index.py --update` 原地替换这两个块（手写正文一字不动），`--check` 只比对、过期退出码 1。
实测 `--update` 是**幂等**的：连跑两次文件字节不变，不会越刷越长。

### 34.3 顺带把"未归类"从 15 个压到 1 个

原分类只看文件名，149 个工程里有 15 个落到"其他"。逐个看下来，两类原因：

1. **关键词漏了**：`变频器，2S切换一个模式`、`PRO练习主1--跑马灯老师的程序`、`三菱.smart`、
   `图形切换*`（4 个）、`时钟`、`记录设备运行时间`、`超市购物折扣`、`转化`、`3种循环控制灯`。
   补了 `变频器`/`pro练习`/`三菱`/`图形`/`轴`/`时钟`/`运行时间`/`购物`/`转化`/`循环控制灯`。
2. **文件名真的没信息**：`项目 1.smartV3`。这个用**块名兜底**解决——它的块是
   `MC_Power`/`MC_Home`/`MC_MoveAbsolute`，一眼就是运动控制。

兜底规则：`MC_*`/`PTO`/`PWM`/`轴`/`笔`/`插补`/`步进` → 运动；`MBUS_*`/`NET_*`/`ETH`/`GET`/`PUT`/`TCP` → 通信；
`SHR`/`TABLE`/`MOV` → 数据运算。只对 V3 与带库的工程有用——纯练习工程的块名就是
`MAIN/SBR_0/INT_0`，兜底也无从下手。

结果：未归类 **15 → 1**，只剩 `咪鼠写的.smart`（名字确实没信息，块名也没有）。

### 34.4 六阶段分布（149 个工程）

| 阶段 | 数量 |
|---|---|
| 阶段1 开关量逻辑 | 50 |
| 阶段2 比较、运算与数据搬运 | 20 |
| 阶段3 中断与高速计数 | 18 |
| 阶段4 高速脉冲与运动控制 | 19 |
| 阶段5 通信（成对核对） | 38 |
| 阶段6 模拟量、PID 与综合 | 3 |
| 未归类 | 1 |

同一阶段内按**块数 → 用户变量数**升序排，简单的在前，符合"从能跑通的开始"的教学顺序。

### 34.5 复现

```bash
python scripts/build_index.py --root D:/PLC/smart200 --update references/project-index.md
python scripts/build_index.py --root D:/PLC/smart200 --check  references/project-index.md   # 0=最新 1=过期
python tests/test_build_index.py    # 27 项
```

---

## 三十五、`COMPILE ret=-1` 是假阴性：写路径的三方证据（5.10.0）

这一条是本包**第一次真正跑通写路径**的记录。用户 2026-11-27 明确授权"可以跑引擎"，
于是把"导 AWL → 编译 → 存盘 → 读回"整条链路在本机 V2.8 上走了一遍。

### 35.1 上游五关在这台机器上判了 FAIL，但程序是好的

被测工程：`D:/PLC/smart200/smart200项目/2s循环闪烁.smart`（8542 B）的**临时副本**。

```
script IMPORTPOU '…in_0_t.awl' ret=0(0x0) out=0
script COMPILE   ret=-1(0xffffffff) out=65535,65535
script EXPORT 'MAIN' … ret=0(0x0)
script SAVE      ret=0(0x0)
上游五关：{'stage1_structure': 'PASS', 'stage2_compile': 'FAIL',
           'stage3_engine_validate': None, 'stage4_roundtrip': None,
           'stage5_persisted': None, 'passed': False}
```

`stage2_compile=FAIL` 之后上游**提前返回**，后三关根本没跑。为了判断到底是谁错了，
另起一次**独立 VALIDATE**（只读、不导入不编译）：

```
独立 VALIDATE（14.4 s）：all_valid=True
  blocks={"MAIN": {"nets": 1, "invalid": [], "error": None}}
```

结论：**程序有效，`COMPILE` 的 `-1` 是假阴性**。`out=65535,65535` 更像"超时/未就绪"的哨兵值，
不是"编译出错"的信号（真实编译错误会带具体网络号）。

这条和 §十一 的"`ret=0` 不等于有效"是一对：**编译返回值两头都不能当唯一判据**。
`ret=0` 可能因为无效网络被标红后排除在编译外；`ret=-1` 也可能只是引擎没准备好。

### 35.2 更要紧的：带符号部署会静默丢符号

对照组（同一份模板、同一份 AWL）：

| 路径 | 引擎耗时 | `IMPORTPOU` | `COMPILE` | 块落盘 | 用户符号落盘 |
|---|---|---|---|---|---|
| 带 `symbols=` | 8.7 s | ret=0 | ret=-1 | ✅ MAIN（1313 B 跨度） | ❌ **空** |
| 不带 `symbols` | 5.7 s | ret=0 | ret=-1 | ✅ MAIN（1313 B） | — |

`SYMSET` 三行都返回 ok（rows 0/1/12），但落盘后离线读回**用户符号表是空的**。
原因不是工具写错，是引擎行为：**`PRJ_Save` 不保存变量表，`SAVEAS` 才保存**；
而 V2.8 的 `SAVEAS` 会崩（上游因此改用 `SAVE`）。所以在这条路径上，
"导入符号"这件事**在当前引擎版本上做不到**，只能明说，不能报成功。

### 35.3 三方交叉：`scripts/deploy_awl.py` 的判定口径

不复用上游五关，改成三条独立证据：

1. **引擎日志**：`IMPORTPOU` / `SAVE` 的 ret，原样照抄，不加工；
2. **独立 VALIDATE**：`POU_IsValidNet` 真值（本机 14.4 s）；
3. **离线读回**：`v2_unpack` / `v3_unpack` 重新解析落盘文件，核对块清单 + 用户符号名
   （必须排除系统符号表，否则每份工程都"多出 279 条"）。

输出把四个判断拆开报：`program_imported` / `program_valid` / `symbols_persisted` / `upstream_passed`。
`upstream_passed=False` 而 `program_valid=True` 时，工具会自己打印：

> 注意：上游五关判 FAIL，但独立 VALIDATE 说程序有效——本机 V2.8 引擎的 `COMPILE ret=-1` 是假阴性，
> 不能当唯一判据。

### 35.4 端到端实测

```
$ python scripts/deploy_awl.py /tmp/t.awl --project "…/2s循环闪烁.smart" --out /tmp/gen.smart
模板：…\2s循环闪烁.smart（8542 B，未被改动：True）
AWL：1 个，块：MAIN
判定：程序导入=True  程序有效=True  符号落盘=None
已写出：…\gen.smart（20.4s，引擎实例 2 次）
exit=0
```

`--project` 只当模板：全程改的是 `tempfile.mkdtemp()` 里的副本，模板字节数与 mtime 都没变
（`test_deploy_awl.py` 里对这条有断言）。

### 35.5 收尾：不按名杀进程

引擎实例退出后 `commL8Host.exe` 会留在后台（父进程变 svchost），所以每次调用都走
`quiet_engine.run()`：前后 PID 差集，只清**本次新增**的那几个。
绝不按进程名批量杀——用户可能正开着 MicroWIN 或 TIA。

### 35.6 复现

```bash
# 离线部分（不启动引擎，可进 CI）
python tests/test_deploy_awl.py            # 28 项

# 引擎部分（人工按需，约 20 秒、2 个实例，跑完自动清宿主）
python scripts/deploy_awl.py main.awl --project 底座.smart --out 生成.smart --json
```

### 35.7 仍未验证

- 只在 **V2.8** 引擎上测过；V3 引擎的 `COMPILE` 返回值是否也假阴性，未知。
- V3 走 `SAVEAS` 能不能真把符号写进去，本机没有可用 V3 底座做这条实验，**待确认**。
- 判定只到"工程文件层面"：导进去了、结构有效，**不证明逻辑对**，也不连 PLC、不做下载。

---

## 三十六、往工程里写符号表：先证明"能逐字节重建"，再谈修改（5.11.0）

用户问"点表在 Excel 里改好了，怎么灌进工程"。西门子官方问答区自己建议的路径是
"变量表导出 CSV → Excel 批量编辑 → 重新导入"，但同一站点上用户实测反馈
**V3.1 连复制粘贴符号表都不行、也没有导入导出**。所以只能另想办法：直接改工程文件。

### 36.1 为什么敢直接改二进制：先做证明题

改文件之前先回答一个问题：**我们对条目布局的理解，是不是精确到字节？**
做法是"重建比对"——把每条条目按解析出来的字段重新编码，与文件里的原始字节逐字节比。

```
147 个 V2 工程 / 43076 条符号条目 / 重建不一致 0 条
```

这条过了才有资格写。它同时把"字段猜错了但读得出来"这种隐蔽错误堵死了：
只要有一个字段的取值规律理解错，重建就会在某个字节上对不上。

### 36.2 条目布局（`v2_unpack._parse_entries` 的完整版）

```
index u16 | 0x0002 | name(u16+GBK) | b0 | kind | b2 | val_kind | size | area
  kind=01 内存地址: sub u16 | 00 | offset u32 | 00000000 | tail 4B | 00
  kind=00 常量:     value 4B | [strlen 1B + 内容] | 00000000 | tail 4B | 00
  kind=03 空行:     00000000 | 00
comment(u16+GBK) | 0200 | bad(u16+GBK) | flags u16
```

两个"不明字段"：
- `tail`（4 B）实测是 `(area, sub, size)` 的**纯函数**——43076 条里每个组合只有一种取值，
  15 个组合全覆盖，没有例外。所以可以查表合成，但**只收录观察到的组合**。
- `flags`（u16）：正常行是 0，空行是 42/44。

### 36.3 尺寸码是字节数，不是位宽（踩过的坑）

`0x01 位 / 0x02 字节 / 0x04 字 / 0x08 双字 / 0x10 字符串`。
一开始按"位宽"理解，`VW100` 被写成 `size=2`，读回来是 `VB100 BYTE`。
这类错误不会报错、不会崩，只是地址悄悄降了一档——**必须靠双向编码测试钉住**。

### 36.4 文件头不能按 0x70 硬切（第二个坑）

第一版写回时用 `head[:0x70] + 新zlib流`，结果新文件里同时存在旧压缩流和新压缩流，
`decompressobj` 只认第一个，解压出来的还是旧 body——于是"写后校验"报
`表头段一致=False / 后续段一致=False / 声明长度=False`，但工具本身没报错。
正确做法是按 `meta["zlib_offset"]` 取（R02 是 `0x70`、R01 是 `0x50`），
只把「声明长度」那 4 字节（`0x6C`）改成新 body 的长度。

### 36.5 写回后的自校验：只许目标段变

`apply` 写完立刻重新解包，比对三件事：
1. `body[:count_at] == 原body[:count_at]`（表头段，排除被主动改的 2 字节条目数）；
2. `body[新条目之后:] == 原body[旧条目之后:]`（后续段，含 POU Symbols / 数据块 / 状态图）；
3. 声明长度 == 实际 body 长度，且条目数 == 预期。

三条全过才 `exit 0`，否则明确打印"不要用这个文件"。

### 36.6 引擎交叉验证：软件真的能打开

写回两个工程后各跑一次独立 `VALIDATE`（只读，不导入不编译，每次约 15 s、1 个引擎实例）：

| 工程 | 改动 | 引擎结果 |
|---|---|---|
| `2s循环闪烁.smart` | 新增 3 条（I0.0 / I0.1 / VW100） | `MAIN nets=21 invalid=[] all_valid=True` |
| `实践项目2貌似完成版.smart`（原有 49 条命名符号） | 改 1 条地址（M2.2→I0.1）+ 新增 1 条 | `MAIN nets=24 invalid=[] all_valid=True` |

`nets` 数量与改动前一致、`invalid` 为空——说明软件成功加载了改过的符号表并照常解析程序。
跑完 `commL8Host.exe` 零残留（PID 差集清理，已 tasklist 核对）。

注意这条证据的**射程**：只证明"文件能打开、结构有效"，不证明梯级显示无误、
不证明改地址后程序里的旧引用跟着变了（软件里改也不会自动跟着改）。

### 36.7 拒绝清单（都是明确报错，不猜）

V3 `.smartV3`（AES-GCM 外壳，写回要重解 zip + 重算 tag）· 带口令工程（文件头有 SHA-512 摘要，
改一个字节口令就对不上）· 系统符号表（279 条内置表，改了没意义还容易错）· 表不存在 ·
`--out` 等于 `--project` · **没实测过的地址类型**（本机 149 个工程没有一个 AI/AQ 符号样本，
那 4 字节推不出来，所以 `AIW0` 会被拒）· 地址缺尺寸字母（`V100` 到底是 VB 还是 VW，不替用户决定）。

### 36.8 复现

```bash
python scripts/symbol_import.py check D:/PLC/smart200        # 只读，43076 条重建比对
python scripts/symbol_import.py plan 底座.smart 点表.csv      # 只算增/改/删
python scripts/symbol_import.py apply 底座.smart 点表.csv --out 生成.smart
python tests/test_symbol_import.py                            # 100 项，纯离线
```

---

## 三十七、往 V3 工程里写符号表：描述符不能猜，zip 不能重写（5.12.0）

V3 `.smartV3` 与 V2 完全不是一回事：256 B 明文头 + AES-256-GCM 密文，解开后是个 zip。
所以 §三十六 那套"改二进制条目"的办法一点用不上，只能改 zip 里的 `m_mGlbVarTables.xml` 明文，
再原样加密回去。这一节记两条**必须先证明、否则一定翻车**的事。

### 37.1 第一道：`ExtendedDataType` 不能猜

V3 的每个 `<Member>` 带一个 4 字节 `ExtendedDataType`。它**不是**数据类型的固定编码，
而是**按类型 + 存储区 + 所在的表**三个维度变：

| 类型 | 所在表 | `ExtendedDataType` |
|---|---|---|
| BOOL | `I/O 变量`（`TableType="IOS"`） | `3758096386` |
| BOOL | `系统变量表`（`SDVT`） | `1610612738` |
| BYTE | `变量表 1`（`VT`） | `262148` |
| WORD | `变量表 1` | `72` |
| DINT / DWORD | `变量表 1` | `144` |
| REAL | `变量表 1` | `4096` |
| TIMER / COUNTER | — | 本机无样本，**拒绝写** |

同一个 BOOL 在两个表里差了一倍多，说明它里面混了"表类型/存储区"的位，不是单纯类型码。
所以工具的做法是：**只从同表、同类型、同存储区的已有条目里继承**，找不到先例就拒绝，
并在报错里指名"哪张表有这个先例、最省事的办法是先在软件里手工建一条样板"。
实测样本 `项目 1.smartV3` 的 `变量表 1` 里已有两条 REAL（`当前位置 VD16`、`当前速度 VD20`，
都是 `4096`），新增 `测试速度 VD24` 直接继承，写回后软件读回也是 REAL。

顺带一个选表的坑：V3 把 I/Q 点放在**独立的 `I/O 变量` 表**，不是 `变量表 1`。
不按地址区域选表，写 `I0.0` 就会在 `变量表 1` 里找不到 BOOL/I 区先例而被拒——
这不是工具保守，是它真的推不出来。

### 37.2 第二道：zip 绝不能交给 `zipfile` 重写

第一版是这么写的：`zf.read()` 拿 XML、改文本、`zipfile.writestr()` 把整个 zip 重新写一遍。
结果**改完的工程软件打不开**——引擎等主窗口标题 90 s 等不到工程名，报"工程可能没打开成功"，
而同一份工程**没动过**的副本 `nets=25` 秒开。

把"解密后的明文 zip"和"zipfile 重写后的明文 zip"逐字段比对，差异有五处：

| 项 | 原 zip | `zipfile` 重写后 |
|---|---|---|
| 条目名编码 | GBK 原始字节 | 转成 UTF-8，并置通用标志位 `0x800` |
| 路径分隔符 | `\`（反斜杠） | `/` |
| `create_version` | 原值 | 被改写 |
| 数据描述符 | 无 | 部分条目被插入 |
| 条目顺序/额外字段 | 原样 | 重新排列 |

V3 读 zip 的代码显然认死了 GBK + 反斜杠。所以最后改成**字节级手术**：
解析中央目录拿到每个条目的本地头偏移，其它条目整段原样搬，只把目标条目的压缩数据换掉、
回填本地头与中央目录里的 CRC/压缩长度/原始长度，EOCD 重算。
改完再加密，同一个工程秒开。

一个容易漏的细节：目标条目**必须统一按 deflate 重写**，所以本地头和中央目录里的
`method` 要一起改成 8、`flag` 只保留 UTF-8 名字位（`0x0800`）。留着源条目的 `method=0`（STORED）
却塞进压缩流，读的时候就是 `BadZipFile: Bad CRC-32`——测试夹具里就是这么炸的。

### 37.3 实测

`项目 1.smartV3`（运动控制，8 个块、463 条符号，`CPU ST40`）。写回 1 条后，
原件与改后件各跑一次独立 `VALIDATE`（只读，不导入、不编译、不保存）：

| 文件 | 改动 | 结果 |
|---|---|---|
| 原件（对照） | — | `MAIN nets=25, invalid=[], all_valid=True` |
| 写回后 | 新增 `测试速度 VD24 REAL` | `MAIN nets=25, invalid=[], all_valid=True` |

写后自校验：条目 463（预期 463）、表头段与后续段逐字节不变、其它 zip 条目逐字节一致、
模板未被改动。结论只说"软件能打开且程序段仍有效"，**不说**梯级显示与符号在界面里的排版。

### 37.4 顺带揪出引擎侧两个"假失败"

这两条都不属于 `symbol_import`，但都是这次跑 V3 时被同一个报错误导出来的，都会让人以为工程坏了。

1. **开错软件**。上游 `smart200_mcp.paths._scan_install()` 的注释写得很清楚：
   "优先 V2.8 的 `MWSmart.exe`（本机现状），其次 `MWSmartV3.exe`"。于是 `.smartV3` 被丢给 V2.8，
   V2.8 打不开，弹一个空窗口、标题只有 `STEP 7-Micro/WIN SMART`（不带工程名），
   引擎 `wait_ready` 等 90 s 超时，报"工程可能没打开成功"。
   现在 `smart200ctl` 按扩展名钉软件，报告里 `engine.exe` 写明实际用的是哪个；
   环境变量 `SMART200_EXE` 被指错时覆盖并记进 `warnings`。
2. **临时副本改名**。`check` 以前把工程复制成 `work.smartV3` 再打开。V3 的主窗口标题取的是
   工程**内部设备名**（`.smartprojs` 里的 `devName`，实测等于文件名主干），改叫 `work`
   就永远等不到，`check` 在 V3 上 100% 假失败。现在沿用原文件名。

### 37.5 边界

仍然拒绝：带口令工程（头里有口令校验）· `--replace`（删行会牵动程序里的引用，先只做增/改）·
`--out` 等于 `--project` · 系统变量表 · 没有先例的类型/区域组合 · 推不出类型的地址（要写 `VB100` 不是 `V100`）。
另外 V3 大工程走 `smart200ctl check` 全量导出会超过默认 180 s 上限（8 块的运动控制工程就超了），
要放宽 `SMART200_SCRIPT_TIMEOUT`；只想确认"能不能打开"就用最小 `VALIDATE`，一次一条命令。

### 37.6 复现

```bash
python scripts/symbol_import.py apply 项目\ 1.smartV3 点表.csv --out 改后.smartV3   # V3 写回
python tests/test_symbol_import.py        # 100 项（V2 + V3），纯离线
python tests/test_engine_pick.py          # 19 项，验按格式选软件、副本不改名，纯离线
SMART200_SCRIPT_TIMEOUT=900 python scripts/smart200ctl.py check 改后.smartV3 -o out --target-version v3
```

---

## 三十八、"导出 → 改 → 写回"的闭环：三处静默丢数据的地方（5.13.0）

`symbol_import.py` 能写符号表之后，用户的自然流程是：**从工程导出点表 → Excel 里改 → 写回去**。
这条路有三处缝，都不报错、都不显眼，但都会丢东西。这一节记的是怎么把它们找出来的。

### 38.1 怎么找的：给这条路做个离线替身

新加 `roundtrip` 子命令：导出点表 → **原样**写回副本 → 再导出 → 逐字段比对。
"原样"是关键——不做任何修改，所以任何差异都只能是工具自己的问题，不可能是用户改出来的。
不需要 Excel，也不需要引擎，149 个工程跑完几十秒。

第一版跑出来 149 个工程 **149 个不一致**，三处缝全露出来了。

### 38.2 缝一：`Retain` 被硬写成 0

V3 改一个已有符号的地址或注释时，`_v3_member()` 里 `Retain="0"` 是写死的。
后果：用户把 `VD20` 改成 `VD24`，那条原本"断电保持"的变量就变成不保持了。
**软件里看不出来，跑起来也正常，只在断电重启后数据没了。**

改法：从原 `<Member>` 的 `Retain` 属性继承；只有 CSV 明确写「否」才写 0。
另外把 `Retain` 也纳入"这条到底改没改"的判定——否则 CSV 要求把保持改成否，会被判成"无变化"直接跳过。

### 38.3 缝二：「保持」列根本没人读

`io_table.py` 一直在导出 `保持` 列（V3 从 `Retain` 读，V2 恒为空），但 `symbol_import.py` 的
列名别名表里**没有**这一项，`csv.DictReader` 读到就丢了。

更要紧的是**空值语义**：导出的表里，不保持的行这一列是空字符串。如果把它当成"否"，
那么一次"导出→写回"就会把原本保持的变量全部改成不保持——正好是缝一的另一种表现形式。
所以这一列必须是**三态**：

| CSV 里写的 | 含义 | 写回行为 |
|---|---|---|
| `是` / `1` / `true` | 要保持 | 写 `Retain="1"` |
| `否` / `0` / `false` | 不要保持 | 写 `Retain="0"` |
| **空** | **这行没提** | **沿用原值，不动** |

V2 的符号表里没有这个字段（本机 147 工程 1413 条用户符号的 `flags` 全为 0），
所以 V2 收到「保持=是」必须**当场拒绝**——写不进去又不报错，是最坏的一种"成功"。

### 38.4 缝三：一条写不回去的行打断整批

`io_table.py` 导出的整表里混着三类写不回去的行：

- **FB 实例**（`FB实例表`）：有的没有绝对地址，有的地址在 DB 区（描述符推不出来）；
- **常量行**：V2 里 `kind=0` 的常量符号，地址列是 `常量(正数)` 这种文字；
- **系统表**：`系统变量表` / `系统符号`。

以前 `apply` 遇到第一条就 `Refuse("行缺名称或地址")`，整批失败，而且用户看不出是哪一条、
也不知道该拿这些行怎么办。现在拆成两步：先 `_split_writable()` 分类，再只写能写的。
跳过项**逐条带名字和原因**进报告，`render` 里也打出来。

判据用形状而不是白名单：绝对地址必须长成 `I0.0` / `VB100` / `VW2` / `VD16` / `SM0.0` / `T37` / `AIW0`，
`^[A-Za-z]{1,3}\d+(?:\.\d+)?$`。不是这个形状的（常量文字、被写坏的地址）跳过并报出来——
比"整批失败"和"静默丢弃"都好：用户看得见，也改得动。

### 38.5 顺带：V3 多表分派

整表导出必然同时含 `变量表 1`（V 区）和 `I/O 变量`（I/Q）的行。以前 `_apply_v3` 只按一张表写，
I/Q 那些行会因为"本表没有 BOOL/I 区先例"被拒——而用户的流程恰恰是整表来回。
现在按 CSV 的 `表名` 列分派，每张表各自做一次 XML 手术；没写表名的行才走自动挑表。
**别删表名那一列**，删了就只能按地址猜表。

### 38.6 实测

往返（纯离线，`roundtrip D:/PLC/smart200`）：

| 项 | 数 |
|---|---|
| 工程 | 149（147 V2 + 2 V3） |
| 导出行 | 1523 |
| 可写行 | 1439 |
| 跳过行 | 69（全是 FB 实例/常量/系统表） |
| **逐字段不一致** | **0** |
| 整体跳过 | 1（`时钟.smart` 带口令，本来就不该写） |

多表写回的引擎交叉验证（V3.2，一次 VALIDATE）：
`项目 1.smartV3` 同时改两张表 → `MAIN nets=25, invalid=[], all_valid=True`，与原件一致；
条目数 464（预期 464，新增两条是占用各表的空占位行，不是追加）。

### 38.7 复现

```bash
python scripts/symbol_import.py roundtrip D:/PLC/smart200        # 全库往返自证
python scripts/symbol_import.py roundtrip 某工程.smart --json     # 单工程细节
python tests/test_symbol_import.py                               # 114 项，纯离线
```

---

## 三十九、上一轮写进去的「保持」，差点成了错误的答案（5.14.0）

5.13.0 给点表加了「保持」列，能读能写，往返还专门保证它不丢。看起来很完整——
但**没人问过一个问题：这一列到底管不管用？** 这一节记的是补上这一问之后的结果。

### 39.1 官方口径：断电保持是系统块的事

来源：西门子下载中心《数据保持设置》（2025-11-13 更新）。

原文要点（照抄）：

- 保持范围在 **系统块 → 保持范围** 组态，按「存储区（V/M/T/C）+ 偏移量 + 元素数目」，
  **"默认情况下，CPU 中并未定义保持区域"**。
- **"对于 V2.7 及以下版本最大为 10K，对于 V2.8 版本最大为 12K，对于 V3.0 版本最大为 40K"**。
- 上电流程：**"CPU 先将 V、M、C 和 T 存储器清零，将所有初始值都从数据块复制到 V 存储器，
  然后将保存的保持值从永久存储器复制到 RAM"**。
- **"对于定时器，只能保持保持性定时器 (TONR)，而对于定时器和计数器，只能保持当前值
  （每次上电时都将定时器和计数器位清零）"**。
- 超级电容**只**用于保持实时钟（"一般上电 24 小时后通常保持 7 天"），不负责保持区数据。

两个数字特别容易被人混着用，所以单独记一笔：

| | 数值 | 容易混淆成 |
|---|---|---|
| 保持区上限（V3.0） | 40 KB | 被当成 V 区大小 |
| V 区大小（V3.0 ST40/SR40） | `VB0–VB81919`（约 80 KB） | 被当成能保持这么多 |

### 39.2 那符号表里的 `Retain` 算什么

本机两个 V3 工程，480 / 500 条 `<Member>`，**全是 `Retain="0"`，一条 `Retain="1"` 都没有**。
所以：

- 能读、能写，格式上确定是合法属性（写进去软件能打开，5.12.0 已用 V3 引擎 VALIDATE 验过）；
- 但它与系统块保持范围之间是什么关系（纯标记？参与组态？软件里"保持性"列的镜像？）**没有样本，无法验证**。

结论就一句话：**不许把它当断电保持的开关讲**。改了列就说"断电不丢了"，是拿未验证的东西当结论。

### 39.3 落到代码上的三条约束

1. 写 `Retain="1"` 时报告必须带警示（"这只是符号表标记，保持要在系统块里组态；本机无样本未验证"）；
2. `render()` 必须把 `warnings` 打出来——只塞进 JSON 等于没人看见；
3. 任何工具都不许声称"这个工程设了多大保持区"。**离线读不到**：`.smart` 的 zlib 明文里没有该字段，
   V3 的 `m_cSystemBlockData.bin`（本机样本 711 B）未逆向。要确认只能开软件看系统块，或在线读（需真机）。

### 39.4 这轮的教训

上一轮那三处"缝"都是**工具内部的一致性**问题（读写口径对不上），跑往返就能自己发现。
这一轮的问题是另一类：**工具内部一致，但它描述的语义和硬件行为不一致**。
这类问题跑多少遍往返都测不出来，只能去查官方文档、并且承认"没样本 = 未验证"。

判断标准记在这里：凡是**改变了用户对设备行为的预期**的字段（保持、初值、掉电、时钟、扫描周期），
写进工具之前先去官方文档确认它到底管什么；查不到就写"未验证"，不许用"我们往返不丢"来顶替。

---

## 四十、真机在线层：两条被实测推翻的结论，和一条藏了四轮的解析 bug（5.15.0）

### 40.1 被推翻的第一条："本机只有 PLCSIM，没有真机"

用户贴出 Micro/WIN「通信」对话框截图，CPU **能搜到**：`192.168.2.1` / `plc200smart` /
MAC `10-D6-57-AA-87-87` / 子网 `255.255.255.0`。

我上一轮为什么判"只有 PLCSIM"：只扫了 `192.168.0.x`，而 PLC 在 `192.168.2.x`。
更糟的是本机 `s7oiehsx64.exe` 在 `0.0.0.0:102` 监听，扫本机网段会解析出一个**假 PLC**，
让"扫到了"这个结果本身不可信——两个错误叠加，得出一个"证据充分"的错误结论。

教训：**扫网段的结果必须先排除自己**。判据两条，任一成立就是自己：
目标 IP 属本机网卡，或目标 MAC 等于本机网卡 MAC。这条已写进 `online_diag.py` 的 `self_target`。

### 40.2 被推翻的第二条："S7-200 SMART 不回 ICMP"

这个说法流传很广，我上一轮也照抄了。实测：

```
ping 192.168.2.1 → 回复: 字节=32 时间=1ms TTL=255   （2/2 收到，0% 丢失）
```

**ping 是通的**，TTL=255 说明是 CPU 自己的协议栈回的，不是网关代答。

但**不能因此把 ping 反过来当判据**：ICMP 可以被 PC 防火墙、交换机 ACL、CPU 的 IP 过滤单独拦掉，
而 TCP 102 照样能建。所以现在的口径是：ping 通是有效链路证据，ping 不通**不构成故障**，
判定看 TCP 102。这条在测试里钉死了（`ping=False` 单独输入必须不产生 `fault`）。

### 40.3 被推翻的第三条（现场最常被误用的归因）："10054 = Micro/WIN 占用了连接"

`WinError 10054`（远程主机强迫关闭连接）确实可能是 PG 资源被占——CPU 有 25 个连接资源，
但**只有 1 个 PG 资源**给 Micro/WIN（官方同页第 4 条）。但这个归因本轮被证伪：

> 关掉 Micro/WIN SMART 后立刻重试，**依然 10054**。

所以"关软件再试"做了没用，就该换判据，而不是反复开关软件。

### 40.4 真正的证据链（可以照着复现）

| 步骤 | 观测 | 排除了什么 |
|---|---|---|
| ARP | `10-D6-57-AA-87-87`，非本机网卡 | 排除"假 PLC"、排除网段错误 |
| ping | 通，`TTL=255`，1–2 ms | 三层正常 |
| TCP 102 | 建连成功，2–32 ms | 排除网线、路由、防火墙 |
| 原始 COTP CR（`dst-tsap=0x0201`） | 拿到 CC：`11 d0 00 01 00 03 00 c0 01 0a c1 02 01 00 c2 02 02 01` | 排除 TSAP、机架槽位 |
| 7 组 TSAP 全扫 | 全 ~15 ms RST | 确认不是连接类型组合问题 |
| S7 Setup（PDU 240/480/960） | COTP 全 CC，**Setup 全 RST** | 问题在应用层 |
| 二分：空 DT 帧 / 垃圾 1 字节 | **无应答，不被拒** | 不是"见包就断" |
| 二分：合法 S7 Setup / S7 Read SZL | **6 ms 内 RST** | **只拒 S7 协议报文** |

决定性判据：**任何以 `0x32`（S7 协议头）开头的报文必被拒，非 S7 内容不被拒**
→ CPU 在主动拒绝 S7 服务。

官方根因（《S7 通信常见问题》2026-04-10 第 8 条）：**V3.0 及以后固件作为 S7 服务器，
必须勾选「启用 Put/Get 服务」，否则无法建立通信。**

### 40.5 本轮抓到的解析 bug：请求侧偏移套到应答上

写 `online_diag.py` 时，S7 Setup 应答的解析我照抄了请求的偏移：

```python
result = data[10]              # ✗ 这是请求里 PDU 引用的位置
f.pdu = int.from_bytes(data[17:19], "big")   # ✗ 这是请求里功能码的位置
```

应答（Ack_Data）的真实布局是 `17`=错误类、`18`=错误码、`23..24`=协商到的 PDU。

**为什么四轮没暴露**：这条分支一次都没执行过——每次都在 `s7setup = rst` 就返回了。
如果 Put/Get 一开，它会报"`ok`"却给出一个垃圾 PDU 值，看着通、实际数字全错。

抓它的是新写的测试，不是真机：`test_online_diag.py` 直接断言 `s7_setup(480)[-2:] == 00 01 e0`、
`su[17] == 0xF0`、`int.from_bytes(su[13:15],'big') == 8`。三个偏移一次全抓出来。

**这类 bug 的性质**：不是逻辑错，是**"从没跑过的路径"**。写"探测 + 判定"类工具时，
判定分支必须有离线测试覆盖，否则等于没写——因为现场只会走到第一个失败分支。

### 40.6 这一轮的方法论收获

前几轮的坑都是"工具内部不一致"（导出→写回对不上），跑往返就能自证。
这一轮的坑是"**工具描述的世界和设备真实行为不一致**"：ping 通不通、`10054` 什么意思、
102 上到底是谁——这些跑多少遍往返都测不出来，只能分层取证 + 查官方口径 + 承认"我没测过"。

判断标准：凡是**用户会拿去做现场动作**的结论（勾哪个选项、下载、改组态、换线），
必须自己采到证据再讲；讲的时候把"已排除什么"一起讲出来，让对方能自己复核。

---

## 四十一、我上一轮把「Put/Get」的位置指错了（5.16.0）

### 41.1 错在哪

5.15.0 我写的是「系统块 → 通信 → 勾选启用 Put/Get 服务」。这个说法**来自二手文章**，
我没查官方原文就发出去了。

官方《S7-200 SMART V3.0 PLC 安全设置》（2025-11-28）写得很清楚：

> **Put/Get 服务器**：可通过以太网连接启用或禁用 S7-200 SMART CPU 之间的 PLC 通信。
> • 此 PLC 用作服务器时，如果启用此通信，则其可由其他客户端访问；如果禁用此通信，
> 则其他客户端将无法进行访问。
> • 此 PLC 用作客户端时，此设置不会影响其操作。
> **Put/Get 服务器默认禁用。**

位置是 **工具 → 安全 → 「PLC 安全设置」**（或项目树「安全」→ 双击）面板的
**通信设置**区。**不在系统块里。**

### 41.2 为什么这个错代价高

用户按我给的路径去翻系统块，翻不到 → 会得出"这个版本没有这个选项"或"我勾了但没生效"，
然后回头怀疑网线、怀疑库。**一个指错位置的指引，比一句"我不知道"更浪费现场时间。**

更要紧的是：同一面板里还有 **「使用安全通信」**，勾着时 CPU 只认安全通信，
官方要求跟不支持安全通信的设备（HMI < V5、第三方 S7 库）通信时取消勾选。
如果只勾 Put/Get 不处理这一项，很可能**依然 RST**，而我原来的文档里根本没提这一项——
用户会把"勾了还是不通"理解成"这方法无效"。

### 41.3 同一轮还查清了「打开工程就弹登录」

V3 的 PLC 访问控制 + 用户管理。工程里存这份配置：本机 `项目 1.smartV3` 的
`m_cUserData.bin`（211 B）明文可见：

- 头部 `01 01 02`（启用标志 + 用户数）
- 偏移 3 起 32 字节：`Admin` + 补齐的 0
- 偏移 35 起 32 字节：口令散列
- 偏移 97 起 GBK 字符串：`Admin 是预置的管理员用户，无法被删除。`

官方给的默认密码是 **`Changeme_123`**。彻底去掉的开关是
**「禁用 PLC 访问控制」**——但那是回到旧版完全访问，**必须同时讲风险**。

### 41.4 教训（比上一轮那条更硬）

40.6 我写过"凡是用户会拿去做现场动作的结论，必须自己采到证据再讲"。
这一轮犯的是同一个错的变体：**我采到了现象证据（RST 是实测的），但把"怎么修"交给了二手文章。**

补一条规矩：**"根因"可以靠实测推出来，"操作路径"必须查官方原文。**
两者证据等级不同——前者是观察，后者是别人产品的界面，猜不得。
而且查官方时要把**同一面板的相邻选项一起看完**，因为它们经常互相抵消
（勾了 A 不处理 B 就等于没勾）。
