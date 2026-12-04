# 包内交叉引用与自检覆盖（doc_xref_check.py）

这个包有一百三十多个参考页、一百二十多个脚本、一百三十多个回归，页与页、页与工具之间互相点名
五百多次。点名靠的是人眼和手打，而**打错名字不会报错**——它只会让人按图索骥找不到
东西，而且往往过了很久才被发现。

`package_check.py` 的 C2 只查一件事：`.md` 里点名的 `.py` 在不在包里。裸 `.md`
名字没人管，检查码前缀没人管，孤儿页没人管，回归有没有进 README 也没人管。这一层
把那四类账做成可重复执行的门禁。

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `package_check.py` | 十一项发布自检（zip 顶层目录、点名 `.py` 在不在、绝对路径、版本一致、资产清单、行尾与 BOM） | C2 只管 `.py`；裸 `.md` 名字、码前缀、孤儿页、回归登记都不在它范围内 |
| `version_check.py` | 订货号 × 固件的能力查询 | 查的是版本矩阵，不查文档之间对不对得上 |
| 各 `*_check.py` | 各自领域的判据 | 每个只管自己那一块，谁也不管「别人引用我时名字打没打对」 |
| `tests/run_golden.py` | 生成物与 golden 的一致性 | 只管夹具输出，不管文档账 |

## 一、这一层管什么

四件事，全部离线、全部只读：

1. **引用能不能落地**——文档里点了名，东西得真的在包里；
2. **检查码前缀会不会撞车**——两个工具都用 `ST0`，现场拿着 `ST3` 去查文档会对不上号；
3. **自检覆盖有没有漏**——参考页没人引用（孤儿页）、有判据的工具没有回归、回归没
   进 `references/tool-catalog.md` 的测试表；
4. **长页有没有目录**——超过 300 行的参考页要先能扫一眼章节，否则只能整篇翻。

它不判内容对不对。内容对不对归各页自己的回归；这一层只判「账对不对得上」。

## 二、扫哪些文件，为什么排除 CHANGELOG

扫三处：`SKILL.md`、`scripts/README.md`、`references/` 下的全部页。

`CHANGELOG.md` 明确排除。它是历史文本，里面写的旧文件名（当年确实叫那个名字、
后来改名了）是当年的真实情况。拿今天的包去对账，必然满屏误报，而误报会训练人忽略
告警。历史靠 CHANGELOG 追溯，门禁只管当下还在用的页与工具。

另外三页单独处理：`evidence-ledger.md`、`static-check-prototype.md`、
`headless-cli.md`。这三页是台账与原型记录，里面提到的一次性脚本（建索引、扫目录、
导符号这类）用完即删，本来就不该在包里。它们的引用判成 `historical`，不报断链与近名，
但**仍参与孤儿页检查**——一页没人引用，还是找不到。

## 三、三类账各判什么

**引用**分两种形态：

- 带路径的（`references/…`、`scripts/…`、`tests/…`、`evals/…` 加真实文件名，
  后缀认 `.md` / `.py` / `.json` / `.jsonl`）严格查，不存在就是
  断链；
- 裸名字（只写 `xxx.md`，不带目录）只查「像不像打错」，见下一节。

同一个文件里同一条引用只报一次（去重），但一个文件可以有多条问题。

**码前缀**靠 import 每个 `*check.py` 读它的 `CHECK_CODES`，取每条码的字母部分做前缀。
只用正则从源码里抠字符串是不够的——有的脚本码表是拼出来的。读不到 `CHECK_CODES`
的脚本进盲区，不猜。

**自检覆盖**三问：这个参考页在 `SKILL.md` 里被提到过吗？这个有判据的工具在 `tests/`
里被任何测试引用过吗？这个测试在 `references/tool-catalog.md` 的测试表里有行吗？

「有判据」的定义是收窄的：只有 `*_check.py` 与 `version_check.py` 算。一次性脚本
（扫目录、建索引、导符号）与 MCP 桥不产出判据，不要求有回归。`package_check.py`
是门禁自身，豁免。

## 四、裸名字怎么判（三种）

去掉 `-` 与 `_`、统一小写之后比较：

| 情况 | 判定 | 例子 |
|---|---|---|
| 字面就在包里 | ok | `g2-stop.md` |
| 归一后与某页同名、字面不同 | 打错了（DX2） | 把 `g2-restart.md` 的连字符打成下划线 |
| 归一后也对不上任何页 | 外部引用，不判 | `API.md`、`LICENSE.md` |

第三种是有意的盲区：包外的文档（上游仓库的 `API.md`、许可证文件）本来就该出现在
正文里，全判成断链会把真问题淹掉。代价是「外部引用写错名字」这里查不出来——这条
写在边界里，不藏。

## 五、DX 九条

| 码 | 级别 | 判据 |
|---|---|---|
| DX0 | ERROR | 包根目录结构不对（缺 `SKILL.md` / `references` / `scripts` / `tests`） |
| DX1 | ERROR | 带路径的引用断链 |
| DX2 | ERROR | 裸名字像打错（归一后同名，字面不同） |
| DX3 | ERROR | 检查码前缀撞车（两个工具用同一个前缀） |
| DX4 | WARN | 孤儿参考页（`SKILL.md` 一次都没提到） |
| DX5 | WARN | 有判据的工具没有回归（没有任何测试引用它） |
| DX6 | WARN | 回归没进 `references/tool-catalog.md` 的测试表 |
| DX7 | ERROR | 超过 300 行的参考页没有「## 目录」 |
| DX8 | ERROR | 写了「## 目录」的页，条目与正文的 `## ` 章节对不上 |

六条 ERROR 三条 WARN。DX0 一旦成立就直接返回，不再往下判——目录都不像包，后面
每一条都会跟着报，报出来的是噪音不是信息。

DX7 的来处是官方 skill 规范那句「For large reference files (>300 lines), include a
table of contents」。它只问一件事：这么长的页，有没有「## 目录」那一行。

DX8 接着问第二件事：有目录的话，目录里列的是不是正文里的章节。这一条是 5.170.0
补的，起因是 `evidence-ledger.md`——目录停在三十六（5.11.0），正文已经写到四十一
（5.16.0），**读目录的人以为台账就记到 5.11.0**。

**目录烂掉比没有目录更坏**：没有目录时人会往下翻，目录错的时候人以为已经看全了。
所以 DX7 与 DX8 是一对——一个管有没有，一个管对不对。

DX8 只认 `## ` 一级章节（`###` 子节本来就不该进目录），比对前只归一三样：反引号、
星号、空白。**不去标点、不去下划线**——`Put/Get`、`COMPILE ret=-1` 里的符号是名字
的一部分，抹掉之后「抄错一个符号」就查不出来了。代价是目录项少一个标点也算对不上，
这条写进了边界。

## 六、判定先后（不是码号顺序）

扫描顺序是：DX0 → 引用（DX1/DX2）→ DX3 → DX4 → DX5 → DX6 → DX7 → DX8。

理由：结构错了后面全无意义，所以 DX0 最先且独占；引用是这一层的主线，先扫；码前缀
要 import 脚本，比读文本贵，放中间；DX4/DX5/DX6/DX7/DX8 是「覆盖」类，最后统一算。

输出按「严重度 → 码号 → 位置」排序，所以终端上 ERROR 一定在 WARN 前面，同一码内
按文件名排。排序只影响显示，不影响判定。

## 七、白名单十处撞车为什么不改号

先说一件难看的：v5.129.0 之前这一节写的是「两处」，那个数字是假的。DX3 当时只统计
`import` 得到 `CHECK_CODES` 的脚本，而且只扫 `*check.py`。两头都在漏，合起来 14 个
工具对 DX3 不可见：

- 12 个发判定码却不声明 `CHECK_CODES`——`io_map.py`、`modbus_map.py`、
  `profinet_map.py`、`symbol_audit.py`、`acq_reconcile.py`、`alarm_check.py`、
  `analog_cfg_check.py`、`clock_check.py`、`datalog_check.py`、`hmi_tag_check.py`、
  `hsc_check.py`、`pid_check.py`；
- 2 个声明了却被文件名挡住——`power_budget.py`、`conn_budget.py`。

两类原因不一样：前者要补声明，后者要放宽 glob。都修完之后，撞车从 2 个变成 10 个。

### 前缀占用表

同一行是同一个前缀，同一个前缀在不同工具里判的是完全不同的东西——`H3` 在
`hmi_tag_check` 里是「地址缺尺寸字母」，在 `io_map` 里是「扩展模块超过 6 个」。

| 前缀 | 工具 | 码范围 | 这个前缀在这个工具里判什么 |
|---|---|---|---|
| `C` | `hsc_check.py` | C0–C13 | 高速计数器组态 |
| `C` | `g2_io_capacity_check.py` | C0–C11 | G2 ST32 扩展点数上限 |
| `D` | `datalog_check.py` | D0–D14 | 数据日志配置 |
| `D` | `dio_cfg_check.py` | D0–D12 | 数字量 I/O 组态 |
| `D` | `hw_diag_check.py` | D0–D8 | 模块 ID 与报警字解码 |
| `G` | `analog_cfg_check.py` | G0–G13 | 模拟量通道组态 |
| `G` | `security_check.py` | G0–G10 | 系统块「安全」 |
| `H` | `analog_cfg_check.py` | H0–H7 | 模拟量报警项与参数节点 |
| `H` | `hmi_tag_check.py` | H0–H14 | HMI 变量表类型与地址 |
| `H` | `io_map.py` | H0–H8 | 硬件组态地址分配 |
| `K` | `clock_check.py` | K0–K12 | 时间戳链路 |
| `K` | `g2_motion_combo_check.py` | K0–K10 | G2 运动控制组态合法性 |
| `M` | `modbus_map.py` | M0–M13 | Modbus 点表映射 |
| `M` | `motion_check.py` | M0–M10 | 运动控制向导轴组态 |
| `P` | `pid_check.py` | P0–P14 | PID 回路组态 |
| `P` | `profinet_map.py` | P1–P16 | PROFINET 站身份与诊断归属 |
| `P` | `pto_check.py` | P0–P15 | PTO 与 PWM 脉冲输出组态 |
| `R` | `acq_reconcile.py` | R0–R11 | 同一信号四条采集路径对账 |
| `R` | `g2_motion_res_check.py` | R0–R10 | G2 V3.2 运动资源预算 |
| `S` | `struct_check.py` | S0–S12 | 程序结构嵌套、跳转、循环、顺控 |
| `S` | `symbol_audit.py` | S1–S6 | 符号表体检 |
| `T` | `timer_check.py` | T0–T11 | 定时器与计数器资源、分辨率 |
| `T` | `trace_cfg_check.py` | T0–T10 | G2 Trace 组态 |

`timer_check.py` 除了 `T` 还用 `Z0–Z3`（计数器），`analog_cfg_check.py` 同时用
`G` 与 `H`——一个脚本占两个前缀是允许的，声明里写全就行。

### 为什么不改号

改号看着干净，实际会打断两样东西：`CHANGELOG.md` 里按码号记的结论，以及用户手里
已经抄下来的码。所以进白名单，只登记不改号，`codes` 子命令里标「撞车（白名单）」，
`map` 里连「各自判什么」一起印出来。

### 码的形态：母码 + 可选的小写子码

`CODE_RE` 认的是「1~4 个大写字母 + 1~2 位数字 + 可选一个小写字母」，例如 `B4`、
`R8`、`R8a`。**子码与母码同属一个前缀**，撞车判据按字母部分归并——`R8` 与 `R8a`
都算 `R`。这样拆出来的理由：`g2_motion_res_check` 的「轴组」一条规则里有六种互不
相同的判据（IRT 进组按固件、PTO 与 IRT 同组、PTO 组带辅助轴、轴组超过 2 个、
单组超过 3 轴、两列对不上），全塞进 `R8` 会让现场只看到「轴组有问题」而不知道该
改哪一条。**不许**用三位数字（`R008`）做子码：三位编号是 lint 的规则号，混进来
会平白多出一个前缀。

### 白名单怎么防止悄悄变大

白名单是精确匹配「前缀 + 是哪几个脚本」，不是匹配前缀本身。将来 `D` 被第四个脚本
占用，白名单不命中，照样报 DX3。

另外 `tests/test_code_prefix_decl.py` 钉了三条：① 每个发判定码的脚本必须声明
`CHECK_CODES`，否则 DX3 看不见它；② 白名单里的每个条目必须在这张表里有一模一样的
几行；③ 这张表里的每一行也必须能在白名单里找到。往白名单加一条而不更新本页，
测试红；本页加一行而不加白名单，DX3 红。另外 `BOUNDARY` 里那句「前缀撞车共 N 个（列了哪些前缀）」与第九节的「白名单里的 N 处」都由 `tests/test_output_codes.py` 现算现钉——加一个前缀而这两句不改，测试同样红。

## 八、本包不判什么

- 不判内容对不对——`MC_Reset` 到底把轴带到哪个状态，归 `g2-reset.md` 与它自己的回归；
- 不判外部引用写错名字（见第四节）；
- 不判 `CHANGELOG.md` 与三页台账/原型里的旧名字；
- 不判代码风格、行宽、注释密度；
- 不联网、不连设备、不读工程文件、不改任何文件。

## 九、口径

- 「断链」指带路径的引用在包里找不到；裸名字找不到不叫断链，叫「像打错」或「外部」；
- 「撞车」指两个及以上脚本共用同一前缀；白名单里的 10 处仍算撞车，只是不报；
- 「孤儿页」只以**入口三页**（`SKILL.md` + `references/routing-index.md` +
  `references/tool-index.md`）有没有提到为准——被别的参考页引用但入口没提，仍算孤儿，
  因为用户是从入口进来的。v5.139.0 之前入口只有 `SKILL.md` 一页；`SKILL.md` 瘦身后
  两张索引表各自成页，入口随之变成三页——判据没放松，只是换了承载者；
- 退出码 2 不是通过：它表示「没查出问题，但有判不了的地方」，与退出码 0 必须分开看。

## 十、这次抓到的真实断链与修法

写完工具第一次跑真包，抓到的第一件事就是它自己的存在理由：

`references/g2-stop.md` 第 3 行写的是「回看 `g2-restart.md`」，但连字符被打成了
下划线——包里那一页的真名是 `g2-restart.md`。字面差一个字符，人眼扫十遍也未必看得出，
点进去就是 404。DX2 一次命中，改成真名即可。

同时抓到的还有六处覆盖漏账：五个老测试从来没进 `scripts/README.md` 的测试表
（`test_io_table.py` 七项、`test_symbol_audit.py` 二十六项、`test_unpack_info.py`
二十三项、`test_v2_unpack.py` 二十五项、`test_xref_audit.py` 十四项），加上这一版
新写的 `test_doc_xref_check.py` 自己。六个都补上了行。

## 十一、怎么跑

    python scripts/doc_xref_check.py map       # 判据、白名单、为什么排除 CHANGELOG
    python scripts/doc_xref_check.py refs      # 全部引用与逐条判定
    python scripts/doc_xref_check.py codes     # 检查码前缀占用表
    python scripts/doc_xref_check.py scan      # 全包扫一遍
    python scripts/doc_xref_check.py scan --json
    python scripts/doc_xref_check.py scan --verbose

`scan` 是发布前的第五道门禁（前四道：全量回归、evals、golden、`package_check.py`）。
干净包退 0，一行「这个包的账对得上」；有问题退 1；只有盲区退 2。
