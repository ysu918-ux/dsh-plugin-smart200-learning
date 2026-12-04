# `--json` 的最小契约：码、级别、一句人话

包内 107 个工具带 `check` 子命令，全都支持 `--json`。但把它们的输出摆在一起看，**顶层键 23 种组合、findings 条目 6 种形状**——写一个跨工具的看板，得按工具名写六套取值逻辑。开工时还量到**三个真缺陷**：`analog_cfg_check.py` 的 `--json` 直接崩（退 4），最近写的三个工具的条目里连 `severity` 都没有，`modbus_map.py` 退 2 说「判不了」却在 JSON 里一个字都没写。

这一篇只钉最小的三条，配套工具 `scripts/json_contract_check.py`。

## 一、为什么单做这一篇

`exit-contract.md` 管「退出码对不对」，`doc-number.md` 管「文档里的数字对不对」，**两篇都不管 `--json` 里长什么样**。

而 `--json` 是唯一能被别的程序吃进去的形态：外部脚本、CI、看板都靠它。它一旦各长各的，下游只有两条路：

- 按工具名分支取值（一百个分支，加一个工具改一处）；
- 或者干脆不看 `findings`，只读退出码——那 `--json` 就白给了。

统一不是为了输出好看，是为了让「把所有工具的问题汇总成一张表」这件事只写一次。

## 二、量到的现状

先跑一遍 `scan`（真跑每个工具的 `demo` 再喂给 `check --json`），把每个工具的输出结构记下来。

带 `check` 且带 `--json` 的脚本 **107 个**，其中 **5 个**没有 `demo` 子命令，造不出样本表，判不了（是哪五个、各是什么理由，见第七节，不在这里再列一遍）。

顶层键 **23 种组合**，前八种占 83 个：

| 个数 | 顶层键 |
|---|---|
| 33 | blind / boundary / codes / findings / rows |
| 14 | blind / findings |
| 10 | blind / findings / rows |
| 9 | blind / boundary / findings / rows |
| 8 | blind / boundary / codes / findings / rows / stats |
| 4 | blind / findings / stats |
| 3 | blind / boundary / codes / cpu / findings / fw / rows |
| 2 | blind / boundary / codes / findings / rows / v_size |

其余 15 种各 1 个（`alarms`、`logs`、`modules`、`blocks`、`tolerance_s`、`scan_ms`、`symbols`… 各工具自己的业务字段）。共同点只有一个：**`findings` 人人都有**（98/98），`blind` 有 96 个，`rows` 有 73 个。

findings 条目 **6 种形状**，加起来正好 97（`modbus_map` 这条 demo 一条问题都没报，所以分母是 98、形状数还是 97）：

| 个数 | 条目键 |
|---|---|
| 52 | code / severity / text / where |
| 18 | action / basis / code / confidence / msg / severity / subject |
| 9 | code / row / severity / text / where |
| 7 | code / hint / msg / severity |
| 7 | action / code / msg / severity / subject |
| 4 | code / msg / severity |

读法：`52` 那一行是早期工具的写法（`text` + `where`），`18` 那一行是中期写得最全的（`msg` + `subject` + `action` + `basis` + `confidence`），`4` 那一行是最近三个版本自己写的（只有 `code` + `msg`，`severity` 是本版补上的）。

## 三、只钉三条

| 字段 | 要求 | 为什么是它 |
|---|---|---|
| `code` | 必须有，非空 | 没有码就没法查表、没法引用参考页 |
| `severity` | 必须是 `ERROR` / `WARN` / `INFO` 之一 | 汇总时要排序、要按级别过滤；写 `warning`、`high`、`致命` 都得再翻译一遍 |
| 人话 | `msg` / `text` / `hint` 三者有一个且非空 | 三个名字都有人用，强推一个要改 100 个文件，收益抵不上风险 |

**为什么允许三个名字**：`text` 是早期工具的叫法（配 `where`），`msg` 是中期（配 `subject`），`hint` 是 `diag_reg_check.py` 那一路（提示就是正文）。名字不统一不影响机器读，只要知道「按这个顺序找第一个非空的」就行——`normalize` 就是干这个的。

**为什么不统一 `where`**：位置字段的语义本来就不同。`pwm_check.py` 的 `where` 是「第 2 行（2号机）」，`hsc_check.py` 的 `subject` 是通道名，`io_map.py` 的 `row` 是组态表行号，`epos_check.py` 的 `subject` 是轴号。硬塞进一个字段，等于让下游再猜一次它是行号还是对象名。所以位置字段继续各带各的，`normalize` 只做「有就填、没有就留空」。

## 四、顶层必须有 findings

哪怕一条问题都没有，也要给 `findings: []`。理由很实际：`d.get("findings", [])` 和 `d["findings"]` 在「没查出来」和「这个工具根本不报问题」两种情况下长得一样，下游分不清是干净还是没实现。

`blind`（判不了的条目）不要求人人都有——98 个里有 96 个带，`alarm_check` 与 `hmi_tag_check` 没有，它们这条 demo 路径也判不了什么，不算错。**但只要退出码是 2，`blind` 就必须非空**。

理由和 `findings` 一样，只是方向相反：退 2 是「我看了，但看不出来」，终端里总会印一句为什么；JSON 里如果只有一个空 `findings`，机器读到的是「一切正常」，而退出码说的是「判不了」——**两个信号打架，下游只能信一个，通常信错的那个**。

`modbus_map.py` 就是这个毛病：不带 `--v-size` 时退 2，终端印「（没给 V 区大小，M3 越界检查未做）」，而 `--json` 的顶层只有 `findings`（空）、`mapping`、`points`、`stats`——判不了的理由一个字都没进去。这一版补了 `blind`，并新增 JC6 守住。

`blind` 的条目要求只有一条：**一句人话，非空**。字符串数组最省事，带 `blind` 的工具都是这么写的。

## 五、七条码 JC0–JC6

| 码 | 判什么 | 典型触发 |
|---|---|---|
| `JC0` | 认不出 | 台账缺列、`scripts/` 下没有这个工具、文件读不了、`--json` 顶层不是对象 |
| `JC1` | 顶层没有 `findings`，或 `findings` 不是列表 | 只给了 `rows`、`stats` |
| `JC2` | 条目不是对象，或没有 `code` | 条目只写了 `severity` + `msg` |
| `JC3` | 条目缺 `severity`，或不在三档里 | 写 `"warning"`、`"ERROR "`（带空格）、`null` |
| `JC4` | 条目没有可读文本 | `msg` / `text` / `hint` 三个都没有，或都是空串 |
| `JC5` | `--json` 的输出不是合法 JSON | 前面混了一行人话、工具自己崩了、输出被截断 |
| `JC6` | 退 2（判不了）但 JSON 里读不出为什么 | 没有 `blind`、`blind` 是空的、`blind` 里有空白条目 |

JC0 与 JC5 的区别：JC0 是「看懂了但认不出这个东西」，JC5 是「根本没给出能读的东西」。工具崩溃退 4 落在 JC5——因为它连 JSON 都没印出来。

JC6 只在 `scan` 里判：它要看退出码，而台账（`check`）记的是形状声明、不记这一次跑了几。所以「七条码」里只有六条能在台账上判，JC6 必须真跑。

`check` 只判台账（形状声明），`scan` 才真跑。两条路用的是同一套码。

## 六、子命令不能靠字面量认

这一版最有价值的发现不是 JSON，是**怎么判断一个工具「有没有 check 子命令」**。

`scan` 原来的写法是搜源码里的字面量：

```python
if 'add_parser("check"' not in t:
    continue
```

`modbus_map.py` 的子命令是循环注册的：

```python
for name, help_text in (("map", "只出映射表"), ("check", "映射 + 核对")):
    p = sub.add_parser(name, help=help_text)
```

字面量一个都搜不到。于是它被当成「没有 check 的工具」：`json_contract_check.py scan` 从来没扫过它，`exit_contract_check.py` 把它算进「工具类 23 个」（当时）。上一版报告里写的「100 个工具全部合规」，实际是**99 个 + 一个从没被看过**。

修法是把「有没有这个子命令」交给 AST，而不是字符串：

- 遍历所有 `*.add_parser(...)` 调用，第一个参数是常量就直接收；
- 是变量名，就去同文件的 `for 变量, ... in (("a", …), ("b", …))` 里把元组第一元素收进来。

实测：字面量匹配 **100** 个，真跑 `--help` 解析子命令集合 **101** 个，差的正好是 `modbus_map`。

**教训不是「正则写得不够好」，是「用源码的写法代替程序的行为」**。子命令是 argparse 的行为，`--help` 里的 `{map,check,demo}` 才是它的真身；源码里怎么写是自由。同一类错误还有 `add_parser('check')`（单引号）、`add_parser( name )`（空格）、别名注册——每一种都能让字符串匹配失手，而 AST 一次全收。

这一条在 `exit_contract_check.py` 里同样存在，一并改了。

## 七、开工时量到的三个真缺陷

**① `analog_cfg_check.py check --json` 直接崩。**

```
TypeError: Object of type set is not JSON serializable
```

原因：`check` 解析出的行里有 `set`（同一格写了多个值，比如 `超上限` 与另一个告警同时出现），`json.dumps` 认不出集合。它退 4（工具自身出错），下游看到的是「工具坏了」，而不是「有两行模拟量配置不对」。

修法是不改数据结构，只给 `json.dumps` 一个兜底：

```python
default=lambda o: sorted(o) if isinstance(o, set) else str(o)
```

修完实测：`check EXIT=1`，顶层 `['blind','findings','rows']`，25 行，`alarm` 字段变成 `[['超上限'], '']`。用列表而不是字符串，是因为下游可能要按告警名过滤。

**② 最近三个版本的工具有 `code` + `msg`，没有 `severity`。**

`doc_number_check`（5.117.0）、`exit_contract_check`（5.115.0）、`hsc_freq_check`（5.116.0）都是同一个毛病：渲染函数自己查表拿级别（`SEVERITY[code]`），就没往条目里写。人看终端输出没问题，机器读 JSON 拿不到级别。

三处都补上了 `severity`，`doc_number_check` 是四处（`check_rows` 一处 + `judge_test_output` 三处）。

**③ `modbus_map.py` 退 2 却说不出为什么。**

不带 `--v-size` 时它退 2（判不了），终端印「（没给 V 区大小，M3 越界检查未做——用 --v-size 打开）」，而 `--json` 的顶层只有 `points` / `mapping` / `findings` / `stats`——**判不了的理由一个字都没进去**。

它一直没被发现，因为它压根没被扫过（见上一节）。补 `blind` 的时候顺手把「终端印什么」和「JSON 给什么」收进同一个函数：

```python
def blind_of(v_size_kb, library) -> list[str]:
    out = []
    if v_size_kb is None:
        out.append("没给 V 区大小（--v-size），M3 越界没查")
    if library is None:
        out.append("没给库数据区起始地址（--library），M4 库区重叠没查")
    return out
```

两处都从它取，免得终端说两件事、JSON 说一件事。

这三个缺陷都是「跑一遍就能看见」的，但没人跑——因为**每个工具单看都正常**。只有把 98 个输出摆在一起，才看得出「有的有级别、有的没有」「退 2 的没给理由」。

## 八、六个子命令，`scan` 怎么喂多段 demo

```bash
python scripts/json_contract_check.py map                 # 最小契约与不判的字段
python scripts/json_contract_check.py paths               # 一百个工具为什么各长各的
python scripts/json_contract_check.py demo                # 出十行形状台账
python scripts/json_contract_check.py scan [--only 名字 ...] [--jobs N] [--json]
python scripts/json_contract_check.py normalize 文件.json ... [--json]
python scripts/json_contract_check.py check 台账.csv [--json]
```

`map` / `paths` / `demo` 是秒回的；`scan` 要跑全包 107 个工具 × 2 次子进程（本机实测串行 33 秒、并发 8 路 8 秒），`--only` 用来只核几个名字，`--jobs N` 调并发（`0` 默认按 CPU 自动、上限 8，`1` 纯串行对拍用）。并发只改「谁先跑」，不改「谁先报」：结果按输入顺序收，输出与串行逐字节一致。

`scan` 的流程是：对每个工具跑 `demo` 拿到样本 CSV → 写进临时目录 → 喂给 `check --json` → 判 JC1–JC5。

`io_map.py` 是个例外：它的 `demo` 先印组态表再印使用点表，两段中间用 `# 组态.csv` / `# 使用点.csv` 分隔，而 `check` 只吃第一个位置参数、第二张表要 `--used`。所以扫描器里有一张 `_FEED` 表：

```python
_FEED = {"io_map": ["--used"]}
```

含义是「第 1 段当位置参数，后面每段配一个 flag」。遇到 demo 分了多段却没登记的工具，`scan` 报「判不了」而不是报 JC5——**喂不进去是我这个扫描器的用法问题，不是人家工具的缺陷**。这一条是踩出来的：第一版把 `io_map` 判成 JC5，实际它带 `--used` 跑得好好的。

四个没有 `demo` 的工具（`smart200ctl` / `symbol_audit` / `symbol_import` / `xref_audit`）同样进「判不了」，理由写的是「没有 demo 子命令，只有真文件才能跑」，而不是「demo 退 3」。

第五个是 v5.172.0 加的 `gate_run.py`，理由不一样，所以单列一句：**它的 `check` 跑的是七道门禁本身**，扫到这里再去跑一次就是递归（`json_contract` → `gate_run` → `json_contract` → …）。「没有 demo」的原因不止一种，用一个理由糊住所有，读的人就不知道到底卡在哪——所以 `NO_DEMO_REASON` 是一张表，`gate_run` 有自己的那句。后两个是 v5.168.0 补了 `check` 子命令之后才被扫到的——在那之前 `scan` 根本不看它们，**「静默不查」比显式的「判不了」更坏**：前者看起来是全绿。

## 九、normalize：把 N 份 JSON 并成一张表

```bash
python scripts/pwm_check.py check 台账.csv --json > pwm.json
python scripts/hsc_check.py check 台账.csv --json > hsc.json
python scripts/json_contract_check.py normalize pwm.json hsc.json
```

输出一张五列的表：`工具,码,级别,位置,说明`。取值规则：

- `工具` 默认取文件名（`pwm.json` → `pwm`），条目里有 `tool` 就用条目里的；
- `码` 取 `code`；
- `级别` 取 `severity`；
- `位置` 按 `where` → `row` → `subject` 顺序取第一个非空的；
- `说明` 按 `msg` → `text` → `hint` 顺序取第一个非空的。

这就是「最小契约」的兑现方式：只要三条齐全，一百个工具的输出能并成同一张表；位置和措辞各带各的，归一的时候抹平。

## 十、不判什么

| 不判 | 理由 |
|---|---|
| `where` / `row` / `subject` | 语义各不相同，硬统一会把轴号、通道名挤变形 |
| `hint` / `action` / `basis` / `confidence` | 建议和依据，有的工具给有的不给，不是错 |
| `codes` / `stats` / `rows` | 工具自己的业务字段，下游要不要是下游的事 |
| 顶层键的组合 | 各工具各长各的，本页不要求收敛。**不写具体几种**——那个数字没有检查守着，v5.127.0 给 42 处 `--json` 补 `boundary` 时它就已经不准了 |
| `blind` 的条数与措辞 | 只要求「退 2 时非空且不空白」，写几条、怎么写各工具自己定 |
| `blind` 是不是字符串数组 | 本包 96 个都是，但对象带 `msg` 也能读，不硬卡 |
| 输出里中文还是英文 | 包内一律中文，但这一条归 `SKILL.md` 的写作约定管 |
| 退出码 | 归 `exit-contract.md` |
| 条目的顺序 | 各工具自己按级别排，本页不要求稳定排序 |

**`boundary` 不在这张表里**——它不是可选项。有 `BOUNDARY` 的工具，`--json` 的输出
必须带 `boundary`，内容就是那份列表本身。理由很直白：文本输出末尾会打「我到哪儿为止」，
JSON 不打，下游（尤其 agent）拿到的结论就没有范围，会把「没报问题」直接当结论。
v5.127.0 之前 95 个带 `BOUNDARY` 的工具里有 **33 个**的 `--json` 把它丢了。
唯一的例外是 `--json` 直接 dump 一个数组的子命令（`json_contract_check scan`）：
那种输出加 `boundary` 就得把数组改成对象，是破坏性变更，所以只要求结论对象带。

上面这几条，`scripts/json_contract_check.py map` 的输出末尾也有一份精简版（`BOUNDARY`）——终端里翻不到这一页时，看那里就知道到哪儿为止。

## 十一、为什么不进打包门禁

`package_check.py` 里没有 `scan`。两个理由：

1. `scan` 要真跑全包 107 个工具 × 2 次子进程，本机实测 26 秒；打包门禁是每次改动都要跑的，加进去太慢。
2. `scan` 的输入是 `demo` 的输出，不是发布产物——它验的是「工具之间一致不一致」，不是「这个包能不能用」。

所以它跟 `exit-contract` 一样，属于「改完代码顺手跑一次」的检查，不进门禁。`check`（判台账）也一样：台账是给人看的文档，不是发布产物。

## 十二、与 exit-contract / doc-number 的分工

| 工具 | 管什么 | 不管什么 |
|---|---|---|
| `exit_contract_check.py` | 退出码是不是 0/1/2/3/4，尾部有没有兜底 | JSON 里有什么字段 |
| `doc_number_check.py` | 文档写的项数、行数、汇总行格式对不对 | 工具输出的结构 |
| `json_contract_check.py` | `--json` 的条目有没有码、级别、人话 | 退出码、文档数字 |

三者都用 `check` 子命令判台账，都只读，都不进打包门禁。合起来覆盖「机器能读的三种东西」：退出码、文档数字、JSON 结构。

## 十三、来源分级

| 结论 | 依据 | 级别 |
|---|---|---|
| 全包 107 个工具带 `check` + `--json` | `scan` 实测统计（AST 认子命令） | 实测 |
| 字面量匹配漏掉 `modbus_map` | 字面 100 / 真跑 `--help` 101（当时），差集只有它 | 实测 |
| 除 5 个没 demo 的外都能跑出 JSON | `scan` 实测 | 实测 |
| 顶层键 23 种、条目 6 种 | 本页第二节，`measure` 脚本统计 | 实测 |
| `analog_cfg_check` 的 set 崩溃 | 修前跑出的 `TypeError` 原文 | 实测 |
| 三个工具缺 `severity` | 修前的条目键（`code` + `msg`） | 实测 |
| `modbus_map` 退 2 没有 blind | 修前 `check --json` 的顶层键（无 `blind`）、rc=2 | 实测 |
| 多数工具的 JSON 里有 `blind`，少数没有 | 数不了：`scan` 只在退 2 时要求 `blind` 非空，不统计谁有 | 推断 |
| 三条最小契约够用 | 全包 107 个工具归一成一张表，无缺失列 | 实测（反证：少一条就有工具填不出来） |
| 「统一字段能减少下游分支」 | 常识推理，本包没有下游代码可验 | 推断 |
