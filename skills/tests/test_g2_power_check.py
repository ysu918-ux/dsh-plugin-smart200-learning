#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_power_check.py —— 轴使能与 MC_Power 使用要求的回归（纯离线）。

钉十一类事：

1. **常量**：四种轴类型、三种 Enable 写法、三种用途、五个驱动器状态、十条码与
   七 ERROR 三 WARN 的分布、九条 BOUNDARY、十五列别名齐全。
2. **解析**：轴类型（含「脉冲轴」）、Enable 写法（含「SM0.0」「一直导通」）、
   用途三种、结论三种、数字多数字报错、布尔与留空的区别。
3. **逐码**：PW0~PW9 每条单独命中一次，并核对文案引的官方原话。
4. **两条前置条件只对 IRT 轴**：PTO 与虚轴填「没组态 / 没到 Drive Ready」都不报。
5. **「0 与空不是一回事」**：`已做 MC_Reset` 填「否」才报 PW5，留空落盲区。
6. **填「不确定」落盲区**：轴类型 / 用途 / 结论三列，不许靠写「不确定」拿干净结论。
7. **判定顺序** PW0 → PW1 → PW2 → PW3 → PW4 → PW5 → PW8 → PW6 → PW7 → PW9，
   一行只报第一处；PW8 与 PW6 互斥时以 PW8 为准（不拿打架的 Status 当依据）。
8. **输出**：干净表退 0、边界段逐条列、ERROR 排在 WARN 前、行号按数字排、
   `--json` 与 `--map` 可用。
9. **demo 23 行**覆盖全部十个码并有六条盲区；`states` 打出 S1~S5 与三个输出。
10. **读表**：空文件 / 只有表头 / 缺列点名中文 / gbk / BOM / 别名列名 / 文件不存在。
11. **文档一致**：十一个二级标题、PW 表十行、官方原话、判定顺序、退出码四档、
    两页编号 5643 与 5642、CRLF；源码只读不写、不联网、不碰设备、纯 LF。

跑法：python tests/test_g2_power_check.py
"""
from __future__ import annotations
import os as _os_utf8
import sys as _sys_utf8
_os_utf8.environ.setdefault("PYTHONIOENCODING", "utf-8")
for _s in (_sys_utf8.stdout, _sys_utf8.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
del _s


import contextlib
import csv
import io
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import g2_power_check as pw  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-power.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_power_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="pwchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "轴类型", "是否已组态", "通信已建立", "已到 Drive Ready",
        "使能实例数", "Enable 写法", "Valid", "Status", "Error",
        "已做 MC_Reset", "有运动指令在跑", "用它做什么", "结论", "备注"]
ORDER = ["seg", "axis", "cfg", "comm", "ready", "inst", "style", "valid",
         "status", "error", "reset", "running", "use", "verdict", "note"]


def row(**kw) -> str:
    m = {k: "" for k in ORDER}
    m.update(kw)
    buf = io.StringIO()
    csv.writer(buf, lineterminator="").writerow([m[k] for k in ORDER])
    return buf.getvalue()


def table(*rows: str) -> str:
    return "\n".join([",".join(COLS), *rows]) + "\n"


def run(text: str, *args: str, enc: str = "utf-8"):
    _n[0] += 1
    p = TMP / f"t{_n[0]}.csv"
    p.write_text(text, encoding=enc)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = pw.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        m = re.match(r"\s*\[(?:ERROR|WARN|INFO)\]\s+(PW\d)\b", line)
        if m:
            got.add(m.group(1))
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = pw.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


BASE = dict(seg="1", axis="IRT", cfg="是", comm="是", ready="是", inst="1",
            style="电平保持", valid="是", status="是", error="否", reset="否",
            running="否", use="使能轴", verdict="正常", note="")


def r(*args: str, **kw):
    """一条使能行。"""
    m = dict(BASE)
    m.update(kw)
    return run(table(row(**m)), *args)


# ---------------------------------------------------------------- 1. 常量
print("--- 1. 常量 ---")
check("四种轴类型",
      pw.AXIS_TYPES == ("IRT", "PTO", "虚轴", "不确定"), str(pw.AXIS_TYPES))
check("三种 Enable 写法",
      pw.ENABLE_STYLES == ("电平保持", "常ON", "脉冲"), str(pw.ENABLE_STYLES))
check("三种用途", pw.USES == ("使能轴", "停轴", "只是禁用"), str(pw.USES))
check("三种结论", pw.VERDICTS == ("正常", "有风险", "不确定"))
check("五个驱动器状态", len(pw.DRIVE_STATES) == 5, str(len(pw.DRIVE_STATES)))
check("驱动器状态是 S1 到 S5",
      [x[0] for x in pw.DRIVE_STATES] == [f"S{i}" for i in range(1, 6)])
check("驱动器状态都有中文名与说明",
      all(len(x[1]) >= 2 and len(x[2]) >= 6 for x in pw.DRIVE_STATES))
check("S1 是禁止上电", pw.DRIVE_STATES[0][1] == "禁止上电")
check("S4 是运行中", pw.DRIVE_STATES[3][1] == "运行中")
check("S5 是正在关断", pw.DRIVE_STATES[4][1] == "正在关断")
check("十条码", len(pw.CHECK_CODES) == 10, str(pw.CHECK_CODES))
check("码是 PW0 到 PW9",
      pw.CHECK_CODES == tuple(f"PW{i}" for i in range(10)))
check("PW0 是 ERROR", pw.SEVERITY["PW0"] == "ERROR")
check("PW1 是 ERROR", pw.SEVERITY["PW1"] == "ERROR")
check("PW2 是 ERROR", pw.SEVERITY["PW2"] == "ERROR")
check("PW3 是 ERROR", pw.SEVERITY["PW3"] == "ERROR")
check("PW4 是 ERROR", pw.SEVERITY["PW4"] == "ERROR")
check("PW5 是 ERROR", pw.SEVERITY["PW5"] == "ERROR")
check("PW6 是 ERROR", pw.SEVERITY["PW6"] == "ERROR")
check("PW7 是 WARN", pw.SEVERITY["PW7"] == "WARN")
check("PW8 是 WARN", pw.SEVERITY["PW8"] == "WARN")
check("PW9 是 WARN", pw.SEVERITY["PW9"] == "WARN")
check("七条 ERROR 三条 WARN",
      sum(1 for c in pw.CHECK_CODES if pw.SEVERITY[c] == "ERROR") == 7)
check("每个码都有说明", all(c in pw._CODE_DESC for c in pw.CHECK_CODES))
check("说明里没有 markdown 粗体",
      not any("**" in v for v in pw._CODE_DESC.values()))
check("说明里没有裸「盲区」",
      not any("盲区" in v for v in pw._CODE_DESC.values()))
check("BOUNDARY 九条", len(pw.BOUNDARY) == 9, str(len(pw.BOUNDARY)))
check("BOUNDARY 里没有裸「盲区」", not any("盲区" in b for b in pw.BOUNDARY))
check("BOUNDARY 里没有 markdown 粗体",
      not any("**" in b for b in pw.BOUNDARY))
check("BOUNDARY 说清五个状态不参与判定",
      any("S1~S5" in b and "不参与判定" in b for b in pw.BOUNDARY))
check("BOUNDARY 把回零指给 g2_home_check.py",
      any("g2_home_check.py" in b for b in pw.BOUNDARY))
check("BOUNDARY 把停轴指给 g2_stop_check.py",
      any("g2_stop_check.py" in b for b in pw.BOUNDARY))
check("BOUNDARY 说清 PTO 与虚轴不判前置条件",
      any("PTO 轴与虚轴" in b for b in pw.BOUNDARY))
check("十五列别名都齐",
      set(pw.COL_ALIAS) == set(ORDER), str(set(pw.COL_ALIAS) ^ set(ORDER)))
check("每列都有中文名", all(len(v) >= 2 for v in pw.COL_ALIAS.values()))
check("结论列带备注", pw.COL_ALIAS["note"][1] == "备注")

# ---------------------------------------------------------------- 2. 解析
print("--- 2. 解析 ---")
check("轴类型：IRT", pw.parse_axis("IRT") == ("IRT", None))
check("轴类型：IRT轴 也认", pw.parse_axis("IRT轴") == ("IRT", None))
check("轴类型：小写也认", pw.parse_axis("irt") == ("IRT", None))
check("轴类型：PN IRT 也认", pw.parse_axis("PN IRT") == ("IRT", None))
check("轴类型：PTO", pw.parse_axis("PTO") == ("PTO", None))
check("轴类型：脉冲轴 也认", pw.parse_axis("脉冲轴") == ("PTO", None))
check("轴类型：虚轴", pw.parse_axis("虚轴") == ("虚轴", None))
check("轴类型：不确定", pw.parse_axis("不确定") == ("不确定", None))
check("轴类型：不知道也当不确定", pw.parse_axis("不知道") == ("不确定", None))
check("轴类型：留空不报", pw.parse_axis("") == (None, None))
check("轴类型：None 也不报", pw.parse_axis(None) == (None, None))
check("轴类型：认不出报错", pw.parse_axis("伺服")[1] is not None)
check("轴类型：报错里点名四种",
      all(x in pw.parse_axis("伺服")[1] for x in ("IRT", "PTO", "虚轴",
                                                 "不确定")))
check("写法：电平保持", pw.parse_style("电平保持") == ("电平保持", None))
check("写法：电平 也认", pw.parse_style("电平") == ("电平保持", None))
check("写法：TRUE 也认", pw.parse_style("TRUE") == ("电平保持", None))
check("写法：SM0.0 是常ON", pw.parse_style("SM0.0") == ("常ON", None))
check("写法：小写 sm0.0 也认", pw.parse_style("sm0.0") == ("常ON", None))
check("写法：一直导通 也认", pw.parse_style("一直导通") == ("常ON", None))
check("写法：常通 也认", pw.parse_style("常通") == ("常ON", None))
check("写法：脉冲", pw.parse_style("脉冲") == ("脉冲", None))
check("写法：上升沿也认", pw.parse_style("上升沿") == ("脉冲", None))
check("写法：一个扫描周期也认",
      pw.parse_style("一个扫描周期") == ("脉冲", None))
check("写法：留空不报", pw.parse_style("") == (None, None))
check("写法：认不出报错", pw.parse_style("看情况")[1] is not None)
check("用途：使能轴", pw.parse_use("使能轴") == ("使能轴", None))
check("用途：只写使能也认", pw.parse_use("使能") == ("使能轴", None))
check("用途：停轴", pw.parse_use("停轴") == ("停轴", None))
check("用途：只写停也认", pw.parse_use("停") == ("停轴", None))
check("用途：只是禁用", pw.parse_use("只是禁用") == ("只是禁用", None))
check("用途：禁用 也认", pw.parse_use("禁用") == ("只是禁用", None))
check("用途：不确定", pw.parse_use("不确定") == ("不确定", None))
check("用途：留空不报", pw.parse_use("") == (None, None))
check("用途：认不出报错", pw.parse_use("看看")[1] is not None)
check("结论：正常", pw.parse_verdict("正常") == ("正常", None))
check("结论：有风险", pw.parse_verdict("有风险") == ("有风险", None))
check("结论：不确定", pw.parse_verdict("不确定") == ("不确定", None))
check("结论：留空不报", pw.parse_verdict("") == (None, None))
check("结论：认不出报错", pw.parse_verdict("大概")[1] is not None)
check("数字：整数", pw.parse_num("1") == (1.0, None))
check("数字：二", pw.parse_num("2") == (2.0, None))
check("数字：零", pw.parse_num("0") == (0.0, None))
check("数字：带单位也认", pw.parse_num("2 个") == (2.0, None))
check("数字：留空不报", pw.parse_num("") == (None, None))
check("数字：非数字报错", pw.parse_num("两个")[1] is not None)
check("数字：多数字报错", pw.parse_num("1~2")[1] is not None)
check("数字：小数多数字也报错", pw.parse_num("0.1 和 0.2")[1] is not None)
check("布尔：是", pw.parse_bool("是") is True)
check("布尔：√", pw.parse_bool("√") is True)
check("布尔：TRUE", pw.parse_bool("TRUE") is True)
check("布尔：否", pw.parse_bool("否") is False)
check("布尔：×", pw.parse_bool("×") is False)
check("布尔：留空", pw.parse_bool("") is None)
check("布尔：认不出", pw.parse_bool("也许") is None)

# ---------------------------------------------------------------- 3. 逐码
print("--- 3. 逐码 ---")
code, out = r()
check("干净行退 0", code == 0, str(code))
check("干净行没有码", codes(out) == set(), str(codes(out)))
check("干净行说自洽", "使能前提与输出关系自洽" in out)

code, out = r(axis="伺服")
check("PW0 退 1", code == 1, str(code))
check("PW0 报出（轴类型）", codes(out) == {"PW0"}, str(codes(out)))
check("PW0 说清只认四种", "只认 IRT / PTO / 虚轴 / 不确定" in out)

code, out = r(inst="两个")
check("PW0 抓实例数写坏", codes(out) == {"PW0"}, str(codes(out)))

code, out = r(use="看看")
check("PW0 抓用途认不出", codes(out) == {"PW0"}, str(codes(out)))

code, out = r(verdict="大概")
check("PW0 抓结论认不出", codes(out) == {"PW0"}, str(codes(out)))

code, out = r(cfg="否")
check("PW1 报出（没组态）", codes(out) == {"PW1"}, str(codes(out)))
check("PW1 说清两条前置条件", "两条前置条件不满足" in out)
check("PW1 点名没组态", "轴没正确组态" in out)
check("PW1 引官方原话", "PN IRT 轴须满足以下条件" in out)

code, out = r(comm="否")
check("PW1 报出（通信没建立）", codes(out) == {"PW1"}, str(codes(out)))
check("PW1 点名通信", "通信没建立" in out)

code, out = r(cfg="否", comm="否")
check("PW1 两条都缺一起说", "轴没正确组态、控制器与驱动器之间通信没建立" in out)

code, out = r(ready="否")
check("PW2 报出", codes(out) == {"PW2"}, str(codes(out)))
check("PW2 说清卡在哪一步", "验证驱动器状态和通信状态" in out)

code, out = r(inst="2")
check("PW3 报出", codes(out) == {"PW3"}, str(codes(out)))
check("PW3 引单实例原话", "每个轴仅允许由一个 MC_Power FB 实例使能" in out)
check("PW3 报出实际用了几个", "用了 2 个" in out)

code, out = r(style="脉冲")
check("PW4 报出", codes(out) == {"PW4"}, str(codes(out)))
check("PW4 引电平原话", "Enable 为电平触发" in out)
check("PW4 说清下一周期回 Disable", "下一周期就回 0" in out)

code, out = r(error="是", reset="否", status="否")
check("PW5 报出", codes(out) == {"PW5"}, str(codes(out)))
check("PW5 引 MC_Reset 原话", "需要使用 MC_Reset 指令" in out)

code, out = r(status="否", running="是")
check("PW6 报出", codes(out) == {"PW6"}, str(codes(out)))
check("PW6 引必要前提原话", "才能正常工作" in out)
check("PW6 引按状态触发原话", "应根据 MC_Power 的状态来触发后续运动指令" in out)

code, out = r(style="常ON")
check("PW7 报出（WARN 也退 1）", code == 1, str(code))
check("PW7 报出", codes(out) == {"PW7"}, str(codes(out)))
check("PW7 带 16#2001", "16#2001" in out)
check("PW7 说清重启后才翻车", "CPU 重启后" in out)

code, out = r(valid="否", status="是")
check("PW8 报出（Valid 比 Status 晚）", codes(out) == {"PW8"}, str(codes(out)))
check("PW8 引时序原话",
      "Valid 输出会变为 TRUE，在轴成功使能后，Status 输出将变为 TRUE" in out)
check("PW8 说清 Valid 不可能晚", "不可能比 Status 晚" in out)

code, out = r(error="是", status="是", reset="是")
check("PW8 报出（Error 与 Status 同真）",
      codes(out) == {"PW8"}, str(codes(out)))
check("PW8 说清两个同真是抄错", "两个同时为 TRUE 说明表抄错了" in out)

code, out = r(use="停轴")
check("PW9 报出", codes(out) == {"PW9"}, str(codes(out)))
check("PW9 引立即中止原话", "会立即中止关联轴的所有运动控制指令" in out)
check("PW9 把减速停指给 Stop 与 Halt",
      "MC_Stop" in out and "MC_Halt" in out)

code, out = r(error="是", reset="是", status="否", running="否")
check("有错但复位过、还没使能是干净的", code == 0, str(code))

code, out = r(status="否", running="否")
check("没使能也没发指令是干净的", code == 0, str(code))

# ---------------------------------------------------------------- 4. 只对 IRT
print("--- 4. 两条前置条件只对 IRT ---")
code, out = r(axis="PTO", cfg="否")
check("PTO 没组态不报 PW1", codes(out) == set(), str(codes(out)))
check("PTO 没组态退 0", code == 0, str(code))

code, out = r(axis="PTO", comm="否")
check("PTO 通信没建立不报 PW1", codes(out) == set(), str(codes(out)))

code, out = r(axis="PTO", ready="否")
check("PTO 没到 Drive Ready 不报 PW2", codes(out) == set(), str(codes(out)))

code, out = r(axis="虚轴", cfg="否", comm="否", ready="否")
check("虚轴三条都不满足也不报", codes(out) == set(), str(codes(out)))

code, out = r(axis="PTO", comm="", ready="")
check("PTO 的通信与就绪留空不落盲区", code == 0, str(code))
check("PTO 留空不出现前置条件盲区", "前置条件判不了" not in out)

code, out = r(axis="PTO", cfg="")
check("PTO 的组态留空仍落盲区", "没填是否已组态" in out)

# ---------------------------------------------------------------- 5. 0 与空
print("--- 5. 0 与空不是一回事 ---")
code, out = r(error="是", reset="否", status="否")
check("复位填「否」才报 PW5", codes(out) == {"PW5"}, str(codes(out)))

code, out = r(error="是", reset="", status="否")
check("复位留空不报 PW5", "PW5" not in codes(out), str(codes(out)))
check("复位留空退 2", code == 2, str(code))
check("复位留空是盲区", "没填有没有做 MC_Reset" in out)

code, out = r(error="是", reset="是", status="否")
check("复位填「是」不报也不盲", code == 0, str(code))

code, out = r(error="否", reset="")
check("没出错时复位留空不落盲区",
      "没填有没有做 MC_Reset" not in out)

# ---------------------------------------------------------------- 6. 不确定
print("--- 6. 填「不确定」落盲区 ---")
code, out = r(axis="不确定")
check("轴类型不确定退 2", code == 2, str(code))
check("轴类型不确定是盲区", "轴类型填了不确定" in out)
check("轴类型不确定不给干净结论", "关系自洽：前置条件到位" not in out)

code, out = r(use="不确定")
check("用途不确定退 2", code == 2, str(code))
check("用途不确定是盲区", "用途填了不确定" in out)

code, out = r(verdict="不确定")
check("结论不确定退 2", code == 2, str(code))
check("结论不确定是盲区", "结论填了不确定" in out)

code, out = r(axis="不确定", cfg="否")
check("轴类型不确定时不报 PW1", codes(out) == set(), str(codes(out)))

# ---------------------------------------------------------------- 7. 顺序
print("--- 7. 顺序 ---")
code, out = r(axis="伺服", cfg="否")
check("认不出时只报 PW0", codes(out) == {"PW0"}, str(codes(out)))

code, out = r(cfg="否", ready="否")
check("PW1 压在 PW2 前面", codes(out) == {"PW1"}, str(codes(out)))

code, out = r(ready="否", inst="2")
check("PW2 压在 PW3 前面", codes(out) == {"PW2"}, str(codes(out)))

code, out = r(inst="2", style="脉冲")
check("PW3 压在 PW4 前面", codes(out) == {"PW3"}, str(codes(out)))

code, out = r(style="脉冲", error="是", reset="否", status="否")
check("PW4 压在 PW5 前面", codes(out) == {"PW4"}, str(codes(out)))

code, out = r(error="是", reset="否", status="是")
check("PW5 压在 PW8 前面", codes(out) == {"PW5"}, str(codes(out)))

code, out = r(valid="否", status="是", running="是")
check("PW8 压在 PW6 前面（不拿打架的 Status 当依据）",
      codes(out) == {"PW8"}, str(codes(out)))

code, out = r(error="是", status="是", reset="是", running="是")
check("PW8 与 PW6 互斥时只报 PW8", codes(out) == {"PW8"}, str(codes(out)))

code, out = r(status="否", running="是", style="常ON")
check("PW6 压在 PW7 前面", codes(out) == {"PW6"}, str(codes(out)))

code, out = r(style="常ON", use="停轴")
check("PW7 压在 PW9 前面", codes(out) == {"PW7"}, str(codes(out)))

check("顺序声明与实现一致",
      "PW0 → PW1 → PW2 → PW3 → PW4 → PW5 → PW8 → PW6 → PW7 → PW9" in DOC)
check("map 里也写了码表", all(c in pw._map_text() for c in pw.CHECK_CODES))
check("一行只报一条", len(re.findall(r"\[(?:ERROR|WARN)\]", out)) <= 1)

# ---------------------------------------------------------------- 8. 盲区
print("--- 8. 盲区 ---")
code, out = r(axis="")
check("没填轴类型退 2", code == 2, str(code))
check("没填轴类型是盲区", "没填轴类型" in out)

code, out = r(cfg="")
check("没填是否已组态是盲区", "没填是否已组态" in out)

code, out = r(ready="")
check("没填 Drive Ready 是盲区", "没填已到 Drive Ready" in out)

code, out = r(cfg="", ready="")
check("两条一起缺合并成一条",
      out.count("IRT 轴那两条前置条件判不了") == 1, out)

code, out = r(status="")
check("没填 Status 是盲区", "没填 Status" in out)

code, out = r(use="")
check("没填用途是盲区", "没填用它做什么" in out)

code, out = r(verdict="")
check("没填结论是盲区", "没填结论" in out)

code, out = r(style="脉冲", verdict="")
check("有真问题时退 1 而不是 2", code == 1, str(code))

code, out = r(inst="")
check("没填实例数不落盲区", code == 0, str(code))
check("没填实例数不说没填实例数", "使能实例数" not in out.split("边界：")[0])

code, out = r(valid="", error="")
check("Valid 与 Error 留空不落盲区", code == 0, str(code))

check("盲区段的标题写明不是通过", "不是通过" in pw.render([], ["x"], [{}]))
check("盲区段逐条带圆点", "  · 第 1 行" in pw.render([], ["第 1 行：x"], [{}]))

# ---------------------------------------------------------------- 9. 输出
print("--- 9. 输出 ---")
code, out = r()
check("干净表有边界段", "边界：" in out)
check("边界段逐条列出", all(b in out for b in pw.BOUNDARY))
check("边界段不算问题条", "问题 0 条" in out, out.splitlines()[0])
check("干净表首行三档计数",
      "核对 1 行，问题 0 条，没查出问题但有盲区 0 条" in out, out.splitlines()[0])

code, out = r(style="脉冲")
check("有问题的表也带边界", "边界：" in out)
check("首行报出问题条数", "问题 1 条" in out.splitlines()[0],
      out.splitlines()[0])

warn_first = dict(BASE, seg="1", style="常ON")
err_last = dict(BASE, seg="2", axis="伺服")
code, out = run(table(row(**warn_first), row(**err_last)))
check("WARN 行在前也把 ERROR 排前面",
      out.index("[ERROR]") < out.index("[WARN]"), out)

code, out = run(table(row(**dict(BASE, seg="12", axis="伺服")),
                      row(**dict(BASE, seg="3", axis="伺服"))))
check("行号按数字排（3 在 12 前）",
      out.index("第 3 行") < out.index("第 12 行"), out)

_n[0] += 1
p = TMP / f"mix{_n[0]}.csv"
p.write_text(table(row(**BASE),
                   row(**dict(BASE, seg="2", style="脉冲")),
                   row(**dict(BASE, seg="3", axis=""))), encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    mcode = pw.main(["check", str(p)])
mout = buf.getvalue()
check("混合表退 1", mcode == 1, str(mcode))
check("首行计数同时报问题与盲区",
      "问题 1 条" in mout.splitlines()[0]
      and "盲区 1 条" in mout.splitlines()[0], mout.splitlines()[0])

code, out = r("--json")
data = json.loads(out)
check("--json 能解析", isinstance(data, dict))
check("--json 有 rows", data["rows"] == 1, str(data.get("rows")))
check("--json 有 findings", isinstance(data["findings"], list))
check("--json 有 blind", isinstance(data["blind"], list))
check("--json 有 boundary", data["boundary"] == pw.BOUNDARY)
check("--json 有 codes 十条", len(data["codes"]) == 10, str(data.get("codes")))
check("--json 的严重度与常量一致",
      data["codes"] == {c: pw.SEVERITY[c] for c in pw.CHECK_CODES})

code, out = r("--json", style="脉冲")
data = json.loads(out)
check("--json 报出 PW4",
      [f["code"] for f in data["findings"]] == ["PW4"],
      str([f["code"] for f in data["findings"]]))
check("--json 每条带严重度",
      all("severity" in f for f in data["findings"]))
check("--json 每条带行号", all("where" in f for f in data["findings"]))

code, out = r("--map")
check("--map 附上说明", "G2 轴使能与 MC_Power 使用要求" in out)
check("--map 之后仍有核对结果", "边界：" in out)

code, out = r("--json", "--map")
check("--json 与 --map 同时给也只出 JSON",
      isinstance(json.loads(out), dict))

# ---------------------------------------------------------------- 10. states
print("--- 10. states ---")
code, out = call("states")
check("states 退出 0", code == 0, str(code))
check("states 打出 S1", "S1" in out)
check("states 打出 S5", "S5" in out)
check("states 打出禁止上电", "禁止上电" in out)
check("states 打出正在关断", "正在关断" in out)
check("states 打出 Disabled", "Disabled" in out)
check("states 打出 Standstill", "Standstill" in out)
check("states 说清 Stopping 不是使能状态", "不是使能状态" in out)
check("states 说清 Valid 先亮", "先亮" in out)
check("states 说清 Status 后亮", "后亮" in out)
check("states 说清一有错 Status 就掉", "立即落 FALSE" in out)

code, out = call("map")
check("map 退出 0", code == 0, str(code))
check("map 带两页编号",
      "materialaggregation_5643" in out
      and "materialaggregation_5642" in out)
check("map 带 16#2001", "16#2001" in out)
check("map 写清两条前置条件只对 IRT", "只针对 PN IRT 轴" in out)
check("map 写清单实例", "单实例控制" in out)
check("map 写清输出顺序", "Valid 变 TRUE" in out)
check("map 列出五个驱动器状态",
      all(x[0] in out for x in pw.DRIVE_STATES))
check("map 写清退出码四档", "2 没查出问题但有盲区" in out)
check("map 写清不解释 ErrorID", "不解释具体错误码" in out)
check("map 列出相邻四个工具",
      all(x in out for x in ("g2_home_check.py", "g2_motion_combo_check.py",
                             "g2_stop_check.py", "motion_check.py")))

# ---------------------------------------------------------------- 11. demo
print("--- 11. demo ---")
code, csvtext = call("demo")
check("demo 退出 0", code == 0, str(code))
lines = [l for l in csvtext.splitlines() if l.strip()]
check("demo 有表头加二十三行", len(lines) == 24, str(len(lines)))
check("demo 表头十五列", lines[0].split(",") == COLS, lines[0])
check("demo 每行十五列", all(len(l.split(",")) == 15 for l in lines[1:]))

_n[0] += 1
p = TMP / f"demo{_n[0]}.csv"
p.write_text(csvtext, encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    dcode = pw.main(["check", str(p)])
dout = buf.getvalue()
check("demo 退 1", dcode == 1, str(dcode))
check("demo 覆盖全部十个码", codes(dout) == set(pw.CHECK_CODES),
      str(set(pw.CHECK_CODES) - codes(dout)))
check("demo 有盲区", "盲区（不是通过，是判不了）" in dout)
check("demo 首行计数", "核对 23 行，问题 13 条" in dout.splitlines()[0],
      dout.splitlines()[0])

rows = pw._demo_rows()
check("demo 行数 23", len(rows) == 23, str(len(rows)))
check("demo 段号不重复", len({x["seg"] for x in rows}) == 23)
check("demo 段号从 1 连续",
      [x["seg"] for x in rows] == [str(i) for i in range(1, 24)])

findings, blind = pw.check(rows)
check("check 直接调用也出十条码",
      {f["code"] for f in findings} == set(pw.CHECK_CODES),
      str(set(pw.CHECK_CODES) - {f["code"] for f in findings}))
check("check 直接调用有六条盲区", len(blind) == 6, str(len(blind)))

# ---------------------------------------------------------------- 12. 读表
print("--- 12. 读表 ---")
_n[0] += 1
p = TMP / f"empty{_n[0]}.csv"
p.write_bytes(b"")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    ecode = pw.main(["check", str(p)])
check("空文件退 3", ecode == 3, str(ecode))
check("空文件说清没内容", "没有内容" in buf.getvalue())

code, out = run("\n".join([",".join(COLS)]) + "\n")
check("只有表头退 3", code == 3, str(code))
check("只有表头说清没有数据行", "没有数据行" in out)

code, out = run("段号,轴类型\n1,IRT\n")
check("表头缺列退 3", code == 3, str(code))
check("缺列时点名中文", "结论" in out)
check("缺列时指路 map", "map" in out)

code, out = run("轴类型,结论\nIRT,正常\n")
check("缺段号也报出来", "段号" in out)

_n[0] += 1
p = TMP / f"gbk{_n[0]}.csv"
p.write_text(table(row(**BASE)), encoding="gbk")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    gcode = pw.main(["check", str(p)])
check("gbk 编码能读", gcode == 0, buf.getvalue()[:80])

_n[0] += 1
p = TMP / f"bom{_n[0]}.csv"
p.write_text(table(row(**BASE)), encoding="utf-8-sig")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    bcode = pw.main(["check", str(p)])
check("带 BOM 能读", bcode == 0, buf.getvalue()[:80])

spaced = ["段号", "轴类型", "已组态", "通信", "驱动器就绪", "实例数",
          "Enable写法", "实例已绑定", "使能状态", "有错", "已复位",
          "正在运动", "用途", "结论", "说明"]
_n[0] += 1
p = TMP / f"sp{_n[0]}.csv"
p.write_text("\n".join([",".join(spaced),
                        ",".join(BASE[k] for k in ORDER)]) + "\n",
             encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    spcode = pw.main(["check", str(p)])
check("别名列名也能读", spcode == 0, buf.getvalue()[:80])

code, out = run(table(row(**dict(BASE, seg="A1"))))
check("段号可以不是数字", code == 0, out[:80])

code, out = run(table(row(**BASE), row(**BASE)))
check("两行干净也退 0", code == 0, str(code))

_n[0] += 1
p = TMP / f"nofile{_n[0]}.csv"
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    ncode = pw.main(["check", str(p)])
check("文件不存在退 3", ncode == 3, str(ncode))
check("文件不存在说清路径", "文件不存在" in buf.getvalue())

# ---------------------------------------------------------------- 13. 文档
print("--- 13. 文档 ---")
check("文档有十一个二级标题", DOC.count("\n## ") == 11, str(DOC.count("\n## ")))
check("文档有 PW 表十行", all(f"| {c} |" in DOC for c in pw.CHECK_CODES))
check("文档里的码与常量一致",
      set(re.findall(r"\| (PW\d) \|", DOC)) == set(pw.CHECK_CODES),
      str(set(re.findall(r"\| (PW\d) \|", DOC)) ^ set(pw.CHECK_CODES)))
_docsev = dict(re.findall(r"\| (PW\d) \| (ERROR|WARN) \|", DOC))
check("文档里的严重度与常量一致",
      _docsev == {c: pw.SEVERITY[c] for c in pw.CHECK_CODES}, str(_docsev))
check("文档引必要前提原话", "它是所有轴运动操作的必要前提" in DOC)
check("文档引按状态触发原话", "应根据 MC_Power 的状态来触发后续运动指令" in DOC)
check("文档引一直调用原话", "在程序中需要一直调用" in DOC)
check("文档引 Enable 两档", "将轴切换为禁用（Disable）状态" in DOC)
check("文档引 Standstill 档", "将轴切换为工作 (Standstill) 状态" in DOC)
check("文档引时序原话",
      "Valid 输出会变为 TRUE，在轴成功使能后，Status 输出将变为 TRUE" in DOC)
check("文档引两条前置条件", "PN IRT 轴须满足以下条件" in DOC)
check("文档引 Drive Ready", "Drive Ready" in DOC)
check("文档引单实例原话",
      "每个轴仅允许由一个 MC_Power FB 实例使能" in DOC)
check("文档引 FALSE→TRUE 检查",
      "当 Enable 参数从 FALSE 切换为 TRUE 时" in DOC)
check("文档引 16#2001 的 FAQ 原文", "16#2001" in DOC)
check("文档引 SM0.0 一直导通", "如使用 SM0.0 一直导通" in DOC)
check("文档引无法中止原话",
      "运动控制指令无法中止" in DOC)
check("文档引立即中止原话",
      "『Enable』= FALSE）会立即中止关联轴的所有运动控制指令" in DOC)
check("文档引 Status 立即落 FALSE", "Status 输出将变为 FALSE" in DOC)
check("文档引 MC_Reset 原话", "需要使用 MC_Reset" in DOC)
check("文档引诊断路径原话", "结合 Error 和 ErrorID 错误代码" in DOC)
check("文档列出五个驱动器状态",
      all(f"| {x[0]} |" in DOC for x in pw.DRIVE_STATES))
check("文档写清五个状态不猜映射", "不猜" in DOC)
check("文档写清判定顺序",
      "PW0 → PW1 → PW2 → PW3 → PW4 → PW5 → PW8 → PW6 → PW7 → PW9" in DOC)
check("文档写清一行只报第一处", "一行只报第一处" in DOC)
check("文档写清四条顺序理由", DOC.count("**`PW") >= 3)
check("文档写清 0 与空不是一回事", "0 与空不是一回事" in DOC)
check("文档写清填不确定落盲区", "填「不确定」也落盲区" in DOC)
check("文档写清 PW7 是 WARN 的理由", "重启后" in DOC)
check("文档写清退出码四档", "`2` 没查出问题但有盲区" in DOC)
check("文档带两页编号",
      "materialaggregation_5643" in DOC and "materialaggregation_5642" in DOC)
check("文档指向四个相邻工具",
      all(x in DOC for x in ("g2_home_check.py", "g2_motion_combo_check.py",
                             "g2_stop_check.py", "motion_check.py")))
check("文档写清 PTO 与虚轴不判前置条件",
      "PTO 轴与虚轴没有驱动器通信" in DOC)
check("文档行尾是 CRLF",
      (ROOT / "references" / "g2-power.md").read_bytes().count(b"\r\n") > 200)
check("文档没有裸 LF",
      (ROOT / "references" / "g2-power.md").read_bytes()
      .replace(b"\r\n", b"").count(b"\n") == 0)

# ---------------------------------------------------------------- 14. 只读
print("--- 14. 只读 ---")
check("不写文件", ".write_text(" not in SRC and "open(" not in SRC)
check("不联网", not any(x in SRC for x in ("socket", "urllib", "requests",
                                          "http://", "https://")))
check("不连设备", not any(x in SRC for x in ("snap7", "connect_to", "s7client")))
check("不改组态", "写入 PLC" not in SRC and "下载到" not in SRC)
check("源码是纯 LF",
      b"\r\n" not in (ROOT / "scripts" / "g2_power_check.py").read_bytes())
check("没有第三方依赖",
      not any(x in SRC for x in ("import numpy", "import pandas")))
check("只读子命令不含写操作",
      not any(x in SRC for x in ("os.remove", "shutil.", "mkdir")))

# ---------------------------------------------------------------- 汇总
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
check("十个码全部被测试命中过", SEEN == set(pw.CHECK_CODES), str(SEEN))
sys.exit(1 if FAIL else 0)
