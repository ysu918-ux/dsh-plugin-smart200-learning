#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_sys_symbols.py — 系统符号（SM 区）速查/比对/合并的回归（自造夹具）。

`sys_symbols.py` 的价值在于"离线答 SM0.1 是什么"，最容易翻车的两处都不是解析：

  1. **排序**：必须按地址数值排（SM2.0 在 SMB10 之前），按字符串排会得到 SM10 < SM2；
  2. **表格渲染**：系统符号的说明是**多行**的，换行不压平会把一行表格拆成两行，
     整张表直接废掉；说明里出现 `|` 也要转义。

另外要守住"系统符号表按表名识别"——不能把用户的 `表格 1` 混进 SM 速查里。

用法：python tests/test_sys_symbols.py
退出码：0 全通过；1 有失败。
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


import io
import json
import struct
import sys
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import sys_symbols as ss        # noqa: E402
import test_v2_unpack as fx     # noqa: E402


def v2_with_system(path: Path, sys_entries: list[bytes]) -> Path:
    """最小 V2 工程，系统符号表内容可定制（用户表固定两条，用来验"不被混进来"）。"""
    body = bytes([0x1C])
    body += struct.pack("<HHHH", 208, 201, 102, 1)
    body += b"\x03"
    body += struct.pack("<I", 2) + bytes([192, 168, 0, 1]) + b"\x00"
    body += fx.gbk("V02.08.02.01_00.03.00.01") + b"\x00"
    body += fx.gbk("夹具工程") + b"\x00"
    body += b"\x00" + b"\x00" * 3
    body += fx.pou(0x03E8, 0, "MAIN")
    body += b"\x06" + struct.pack("<H", 2)
    body += fx.symbol_table("表格 1", 0, [
        fx.mem_entry(0, "用户变量甲", 0x10, 0x04, 100),      # VW100，不该出现在 SM 速查里
        fx.mem_entry(1, "用户变量乙", 0x01, 0x01, 0),
    ])
    body += fx.symbol_table("系统符号", 1, sys_entries)
    raw = b"SH3\x00" + b"R02.04.00.00" + b"\x00" * 26
    raw += b"\x00\x00" + b"\x00" * 64 + struct.pack("<I", len(body))
    raw += zlib.compress(body, 6)
    path.write_bytes(raw)
    return path


def sm(idx: int, name: str, offset: int, size: int = 0x01, comment: str = "") -> bytes:
    """SM 区条目：area=0x00 + sub=0x0002。`idx` 必须从 0 连续递增，否则整表解析中断。"""
    return fx.mem_entry(idx, name, 0x00, size, offset, sub=0x0002, comment=comment)


def main() -> int:
    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  {detail}" if not cond else ""))
        if not cond:
            failures += 1

    tmp = Path(tempfile.mkdtemp(prefix="sysfix-"))

    # 表 A：SM0.0 / SM2.0 / SMB10（故意让字符串序与数值序不一致）
    a = v2_with_system(tmp / "A.smart", [
        sm(0, "Always_On", 0, comment="始终接通"),
        sm(1, "SMB2", 2, size=0x02, comment="字节 2"),
        sm(2, "SM10_0", 80, comment="位 10.0"),
        sm(3, "SMB10", 10, size=0x02, comment="字节 10"),
    ])
    # 表 B：少了 SMB10、多了 Clock_1s、改了 SM0.0 的说明
    b = v2_with_system(tmp / "B.smart", [
        sm(0, "Always_On", 0, comment="始终接通（改过）"),
        sm(1, "SMB2", 2, size=0x02, comment="字节 2"),
        sm(2, "SM10_0", 80, comment="位 10.0"),
        sm(3, "Clock_1s", 40, comment="1 秒时钟"),
    ])

    # ---------- extract ----------
    rows_a, meta_a = ss.extract(a)
    check("系统符号条数", meta_a["count"] == 4, str(meta_a["count"]))
    check("元信息带格式与版本", meta_a["format"] == "V2" and meta_a["version"] == "R02.04.00.00",
          str(meta_a))
    addrs = [r["addr"] for r in rows_a]
    check("按地址数值排序（SMB2 在 SM10.0 之前，字符串序会反过来）",
          addrs == ["SM0.0", "SMB2", "SM10.0", "SMB10"], str(addrs))
    check("用户表不混进系统符号", all(r["addr"].startswith("SM") for r in rows_a), str(addrs))

    # ---------- show ----------
    def run(argv):
        buf = io.StringIO()
        old = sys.stdout
        sys.stdout = buf
        try:
            return ss.main(argv), buf.getvalue()
        finally:
            sys.stdout = old

    code, out = run(["show", str(a), "--grep", "时钟"])
    # 搜不到不是「判不了」，是「你给的筛子筛不出东西」：2 只留给「解析不了」
    check("按说明搜不到时退出码 3", code == 3, str(code))
    code, out = run(["show", str(a), "--grep", "位 10"])
    check("按说明子串能搜到", code == 0 and "SM10.0" in out and "筛后 1 条" in out, out[:120])
    code, out = run(["show", str(a), "--grep", "Always"])
    check("按名称子串能搜到", code == 0 and "始终接通" in out, out[:80])
    code, out = run(["show", str(a), "--area", "SM"])
    check("--area SM 只剩 SM 区", code == 0 and "SMB10" in out, out[:200])
    code, out = run(["show", str(a), "--json"])
    payload = json.loads(out)
    check("--json 可解析且行数对", len(payload["rows"]) == 4, str(len(payload["rows"])))
    check("--json 带 meta", payload["meta"]["count"] == 4)

    # ---------- diff ----------
    d = ss.diff(*[ss.extract(p)[0] for p in (a, b)])
    check("diff：只在 A 的条目", [x["addr"] for x in d["only_a"]] == ["SMB10"],
          str([x["addr"] for x in d["only_a"]]))
    check("diff：只在 B 的条目", [x["addr"] for x in d["only_b"]] == ["SM5.0"],
          str([x["addr"] for x in d["only_b"]]))
    check("diff：说明改动被识别",
          any(c["addr"] == "SM0.0" and c["field"] == "说明" for c in d["changed"]),
          str(d["changed"]))
    code, _ = run(["diff", str(a), str(b)])
    check("diff 有差异退出码 1", code == 1, str(code))
    code, _ = run(["diff", str(a), str(a)])
    check("diff 自己退出码 0", code == 0, str(code))

    # ---------- union ----------
    t = [ss.extract(a), ss.extract(b)]
    for (rows, meta), lab in zip(t, ["旧版", "新版"]):
        meta["_label"] = lab
    u = ss.union(t)
    check("union 条数是并集", len(u) == 5, str(len(u)))
    by = {r["地址"]: r for r in u}
    check("union 基准条目标旧版", by["SM0.0"]["引入"] == "旧版", by["SM0.0"]["引入"])
    check("union 新增条目标新版", by["SM5.0"]["引入"] == "新版", by["SM5.0"]["引入"])
    check("union 按地址数值排序", [r["地址"] for r in u][:2] == ["SM0.0", "SMB2"],
          str([r["地址"] for r in u][:2]))

    out_file = tmp / "合并.md"
    code, _ = run(["union", str(a), str(b), "--labels", "旧版,新版", "--out", str(out_file)])
    check("union --out 退出码 0", code == 0, str(code))
    text = out_file.read_text(encoding="utf-8")
    check("union 输出含引入列", "| 引入 |" in text, text.splitlines()[0])

    # ---------- 渲染：多行说明与竖线 ----------
    tricky = v2_with_system(tmp / "tricky.smart", [
        sm(0, "Multi_Line", 0, comment="第一行\n第二行"),
        sm(1, "With_Pipe", 8, comment="a|b 竖线"),
    ])
    rows_t, _ = ss.extract(tricky)
    md = ss.render_rows([ss._cells(r) for r in rows_t])
    body_lines = [ln for ln in md.splitlines() if ln.startswith("|")]
    check("多行说明被压平成一行（表格不被打断）", len(body_lines) == 4, str(len(body_lines)))
    check("多行说明内容仍保留", "第一行 第二行" in md, md)
    check("竖线被转义", "a\\|b" in md, md)
    # 转义后的 `\|` 里还有一个字面竖线，统计列数前要先去掉
    check("每行列数一致", all(ln.replace("\\|", "").count("|") == 5 for ln in body_lines),
          str([ln.replace("\\|", "").count("|") for ln in body_lines]))

    # ---------- 错误路径 ----------
    code, _ = run(["show", str(tmp / "没有.smart")])
    check("文件不存在退出码 3", code == 3, str(code))

    print(f"合计 24 项：PASS {24 - failures} / FAIL {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
