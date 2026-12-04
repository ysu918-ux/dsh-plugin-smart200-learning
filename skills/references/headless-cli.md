# 无界面 / 纯 CLI 边界与 `smart200ctl` 使用说明（5.1.0）

本页回答一类高频问题：**"能不能不用打开 Micro/WIN SMART，就把 `.smart` 工程导成 AWL / 检查一遍 / 校验程序段？"** 结论必须按能力矩阵分层说，不能笼统说"能"或"不能"。

## 一、能力矩阵（先按这张表回答）

| 诉求 | 能否纯 CLI | 实际路径 |
|---|---:|---|
| 对 `.awl/.stl` 文本跑静态检查 | **能，真纯 CLI** | `smart200ctl lint xxx.stl`，只读文本、不启动任何 Siemens 进程 |
| 探测本机 MCP/引擎/模板是否齐全 | **能，真纯 CLI** | `scripts/check_smart_mcp.py`、`smart200ctl selftest --json` |
| 从 `.smart` 导出 AWL 明文 | **不能纯 CLI** | `smart200ctl export`：CLI 外观，底层启动隔离 `MWSmart.exe` 实例并注入引擎脚本 |
| 导出 + lint + `VALIDATE` 全流水线 | **不能纯 CLI** | `smart200ctl check`，报告写 `pure_cli=false` |
| 零闪现（连一帧窗口都不出现） | **当前做不到** | 启动瞬间仍可能闪一帧；见 §三 |

**用词纪律**：`export/check` 只能说"无可见窗口的自动化流水线"或"CLI 外观 + 引擎自动化内核"。禁止说"无 GUI 进程""无头运行""纯 CLI 导出"。`lint` 才是真纯 CLI。

## 二、为什么工程类命令不能纯 CLI（本机实测边界）

- Micro/WIN SMART 没有官方命令行、COM 或 Openness 等价导出接口；本机的 `smart200_mcp` 引擎依赖真实软件进程，脚本注入按 PID 进行。
- V2 `.smart` 可离线 zlib 解包（`container.py`），但解出的是**二进制指令流**，不是可 lint 的 AWL 明文；V3 `.smartV3` 的外壳能离线解（`scripts/v3_unpack.py`，见 `mcp-and-binary.md` §二.5），但块内指令逻辑仍在 `.poubin` 里未逆向，**拿 AWL 还是得走引擎**。
- `COMPILE` 通道本机不可用（空白模板也 `ret=-1`，日志 `compile=00000000`）；程序段有效性以 `VALIDATE` + `POU_IsValidNet` 为真值，不用编译返回码冒充。

因此：**要拿 AWL 文本必须经引擎导出进程**。这一条是工具链事实，不是实现偷懒。

## 三、无可见窗口的三条实测路径（结论不要记反）

| 方案 | 实测结果 |
|---|---|
| `SW_HIDE` + `CREATE_NO_WINDOW` | 启动仍短暂出现窗口，不可靠 |
| 私有桌面 `STARTUPINFO.lpDesktop` | 对 MWSmart **无效**：窗口仍建在用户桌面（`tests/debug_desktop.py` 留证） |
| WinEvent `CREATE/SHOW` 钩子 + 10 ms 轮询 `ShowWindow(SW_HIDE)` | **采用**：运行期窗口隐藏、报告最终可见窗口 0，但启动瞬间可能闪一帧 |

`tests/test_hidden_ui.py` 功能性回归 5/5 通过，并如实记录 `startup_flash_detected=true`。零闪现需要进程内 CBT/ShowWindow 钩子 DLL，属更深的逆向注入，版本与合规风险更高，**本技能不做**。

## 三.5、为什么会连开一排实例（5.1.0 修）

**每次引擎调用 = 启动一个 `MWSmartV3.exe` 实例**，没有常驻、没有连接池。批量操作时实例数会线性叠加，任务栏能刷出一排图标，机器也会卡。

5.1.0 之前还有个真 bug：`smart_mcp_cli.py` 新加的 `overview`/`export-all`/`xref`/`validate` 直接调上游 `server` 函数，**没装本包的隐藏启动补丁**，那条路径走的是裸 `subprocess.Popen`，窗口是**可见**的。`smart200ctl` 的 `export/check` 有补丁，所以以前不闪，新命令才闪。

现在的规矩：

| 规矩 | 说明 |
|---|---|
| 引擎侧调用必须先 `ctl.install_launch_patch(engine, paths, visible=False)` | `smart_mcp_cli.py` 与 `xref_audit.py` 已内置 `_install_quiet()` |
| 能一次拿全就别调两次 | `xref_audit` 的"未调用块/引用缺失块"改由 `smart_xref` 的 `calls`/`attaches` 推导，引擎调用从 2 次降到 **1 次** |
| 批量体检默认关闭 | `sweep_projects.py --audit` 才做跨块体检，每个工程多约 18 秒、多一次实例 |
| 不主动跑引擎类操作 | 用户没要求"读工程/导 AWL/体检"时，只用离线能力（lint、V3 解包、点表） |
| 跑完必须清场 | `MWSmartV3.exe` 退出后，Siemens 通信宿主 `commL8Host.exe` 会留在后台（父进程变 svchost，按父 PID 追不到）。`scripts/quiet_engine.py` 用**调用前后 PID 差集**精确清掉本次新增的那些；**绝不按进程名批量杀**，否则会误伤用户自己开着的 MicroWIN/TIA |

即便补丁全装上，**启动瞬间仍可能闪一帧**（`startup_flash_detected=true` 是实测记录）。TIA 能静默是因为有 Openness/COM 接口、三菱有 MX Component/命令行，都不需要起 GUI 进程；MicroWIN SMART 没有等价接口，唯一入口就是起 exe 再注入 DLL，所以只能"起了立刻藏"，做不到零进程零闪现。

## 四、命令速查

工具随技能包发布在 `scripts/`：`smart200ctl.py` 需要同目录的 `lint.py` + `rules.json`，三者不要拆开。

```bash
python scripts/check_smart_mcp.py                 # 依赖闸：只读探测，缺件退出 3
python scripts/smart200ctl.py selftest --json     # 引擎/DLL/模板/窗口能力自检
python scripts/smart200ctl.py lint tests/valid.stl          # 真纯 CLI
python scripts/smart200ctl.py export work.smart -o ./out    # 导出 AWL（隐藏窗口）
python scripts/smart200ctl.py check work.smart -o ./out --json report.json --md report.md
```

Windows 可用 `smart200ctl.cmd`。换机后若默认 Python 不对，设 `SMART200_PY` 指向装有 `smart200_mcp` 的解释器（例如 MCP 专用 Python），`.cmd` 会优先用它。详细能力登记见 `references/static-check-prototype.md` §七。

## 五、安全规则（任何情况下不得绕过）

1. 只注入**本工具自己启动并登记白名单**的 PID；用户正在编辑的实例一律不碰。
2. 工程只读：扫描用副本，不改原工程、不连 PLC、不下载、不强制任何寄存器。
3. 报告必须如实给出 `pure_cli`、`visible_windows_detected`、`startup_flash_detected`；不得因想要"通过"而改写观测值。
4. 依赖缺失时以退出码 3 明确降级，并给出官方获取方式，不假装已挂载 MCP。

详细原始证据链见 `references/evidence-ledger.md` §17；治理与能力标签规则见 `references/ai-agent-governance.md`。
