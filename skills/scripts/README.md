# 脚本速查（技能包内工具）

所有脚本都在 `<SKILL_DIR>/scripts/`，用系统 Python 直接跑；只有依赖外部引擎的入口需要装有 `smart200_mcp` 的解释器。脚本只做只读探查与文本分析，不下载、不安装、不改原工程。**会连 PLC 的只有两个，且都是只读**：`online_diag.py`（只建连 + 协商 PDU）与 `plc_read.py`（只读值，结构上没有写入路径）。其余脚本一律不碰现场设备。

**完整清单在 `references/tool-catalog.md`**：每行带命令示例、退出码、依赖与边界（129 个脚本 + 138 个回归 + 2 个跑批入口）。这一页只回答三件事——怎么跑起来、退出码怎么读、名字怎么起。

## 怎么跑

- 任何脚本：`python <脚本名> --help`。129 个脚本的 `--help` 由 `help_check.py` 逐个扫过，参数缺说明会报。
- 带判据的脚本统一三个子命令：`map`（判据与边界）、`demo`（构造样本跑一遍）、`check <表>`（核对自己的表）。其余子命令见各自 `--help`。
- 回归：跑 `tests/` 下对应的那个 `test_*.py`。全过退 0，有一项失败退 1，末行固定 `合计 N 项：PASS n / FAIL m`——`doc_number_check.py` 就按这一行对账。
- 全量：`python evals/run_evals.py`（触发粗筛，573 条核心用例 = 405 正例 + 168 负例，另 30 条对抗例）、`python tests/run_golden.py`（12 项构造用例）。

## 退出码

`0` 查了且干净 / `1` 查出问题 / `2` 判不了（**不是通过**）/ `3` 输入错 / `4` 工具自身出错。两个族怎么分、哪 18 个工具类可以用 2 当输入错，见 `references/exit-contract.md`。参数打错一律 3（argparse 默认的 2 会被重映射），这条由 `exit_contract_check.py` 静态扫全包。

## 命名与新增

- `<东西>_check.py` = 有判据、有 `check` 子命令、有回归；`package_check.py` 是门禁自身，豁免。一次性脚本（`build_index.py`、`scan_projects.py`、`symbol_import.py` 等）与 MCP 桥不产出判据，不要求回归。
- 新增一个脚本是四件事：脚本 + `references/<页>.md` + `tests/test_<脚本>.py` + **在 `references/tool-catalog.md` 里加一行**。少最后一行，`doc_number_check` 少核一条、`doc_xref_check` 的 DX6 报一条。

## 两个容易踩的口径

- Windows 上 runner 可选 `smart200ctl.cmd`：用 `SMART200_PY` 指定装有 `smart200_mcp` 的解释器，未设置则回退到 `python`。
- 术语纪律：只有 `lint`、扫描工程名、golden 回归和合规自检是**纯 CLI**；任何 `.smart` 导出/校验都启动了隔离的 `MWSmart.exe`，报告必须写 `pure_cli=false`。启动瞬间可能闪一帧，不宣称零闪现。详细边界见 `references/headless-cli.md` 与 `references/rule-limitations.md`。
