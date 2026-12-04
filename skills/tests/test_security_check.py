#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_security_check.py — 系统块「安全」核对的回归。

钉九类事：

1. **十五项操作 × 四级的权限表与官方一致**：整张表逐格比对，重点是三个
   「不允许」格子（上传、程序状态、项目比较在 4 级）与两个「3 级就受限」
   的格子（上传、程序状态）。
2. **「受限」与「不允许」不能混**：2 级上传是「允许」、3 级是「受限」、
   4 级才是「不允许」——差一级结论就变，测试逐级钉住。
3. **密码强度**：10 与 63 放行、9 与 64 报错；缺任意一类报错；四类齐放行；
   长度 0 表示不设密码，不算强度问题。
4. **没填 ≠ 不合格**：四类字符没填的进盲区、不报 G1（不能拿缺失当证据）。
5. **4 级两个锁死**：有程序时报 G3；无程序时不报；无备份时报 G4、
   有备份时降成 G5。
6. **通信写入限制**：区间比对含边界（正好贴边放行、越 1 字节报错）；
   0 字节报 G7。
7. **11 个码逐条可达**（G0~G10），DEMO 表能全触发。
8. **四种退出码**，且**干净表退 0**：永远成立的边界说明不算盲区（第十八次钉这条）。
9. **参考页与源码一致**：权限表、密码规则、锁死规则、inferred 标记。

跑法：python tests/test_security_check.py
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
import io
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import security_check as sc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "security.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "security_check.py").read_text(encoding="utf-8")

HEADER = sc.HEADER


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def entry(level: str = "1", pwd: str = "0", cls: tuple[str, str, str, str] =
          ("否", "否", "否", "否"), prog: str = "", backup: str = "",
          limit: str = "", lim_start: str = "", lim_len: str = "",
          serial: str = "", wr_start: str = "", wr_len: str = "",
          ops: str = "", cpu: str = "C1", line: int = 2) -> dict:
    return sc.build_entry(line, cpu, level, pwd, cls[0], cls[1], cls[2],
                          cls[3], prog, backup, limit, lim_start, lim_len,
                          serial, wr_start, wr_len, ops)


def codes(entries: list[dict]) -> list[str]:
    fs, _ = sc.judge(entries)
    out = [f["code"] for f in fs]
    for c in out:
        SEEN.add(c)
    return out


def run(*argv: str) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = sc.main(list(argv))
    return code, buf.getvalue()


def write_tmp(text: str) -> Path:
    d = Path(tempfile.mkdtemp())
    p = d / "sec.csv"
    p.write_text(text, encoding="utf-8")
    return p


# ---------------------------------------------------------------- 1 权限表
def test_perm_table() -> None:
    print("\n--- 1. 十五项操作 × 四级的权限表 ---")
    ok("**十五项操作**", len(sc.PERM) == 15, str(len(sc.PERM)))
    for op, row in sc.PERM.items():
        ok(f"{op} 四级齐全", set(row) == {1, 2, 3, 4}, str(set(row)))
        ok(f"{op} 取值只有三种",
           set(row.values()) <= {sc.ALLOW, sc.NEED, sc.DENY}, str(row.values()))

    ok("四级名称与官方一致",
       [sc.LEVELS[i] for i in (1, 2, 3, 4)]
       == ["完全权限", "读取权限", "最低权限", "不允许上传"], str(sc.LEVELS))

    # 三个「不允许」格子
    ok("**上传在 4 级是「不允许」**", sc.PERM["上传"][4] == sc.DENY)
    ok("**程序状态在 4 级是「不允许」**", sc.PERM["程序状态"][4] == sc.DENY)
    ok("**项目比较在 4 级是「不允许」**", sc.PERM["项目比较"][4] == sc.DENY)
    ok("只有这三项在 4 级是不允许",
       [op for op in sc.PERM if sc.PERM[op][4] == sc.DENY]
       == ["上传", "程序状态", "项目比较"],
       str([op for op in sc.PERM if sc.PERM[op][4] == sc.DENY]))

    # 上传的三级递变
    ok("**上传：2 级允许**", sc.PERM["上传"][2] == sc.ALLOW)
    ok("**上传：3 级受限**", sc.PERM["上传"][3] == sc.NEED)
    ok("**上传：4 级不允许**", sc.PERM["上传"][4] == sc.DENY)
    ok("程序状态：2 级受限", sc.PERM["程序状态"][2] == sc.NEED)
    ok("程序状态：3 级受限", sc.PERM["程序状态"][3] == sc.NEED)
    ok("项目比较：2 级允许", sc.PERM["项目比较"][2] == sc.ALLOW)
    ok("项目比较：3 级受限", sc.PERM["项目比较"][3] == sc.NEED)

    ok("读写数据四级全允许",
       all(sc.PERM["读写数据"][lv] == sc.ALLOW for lv in (1, 2, 3, 4)))
    ok("读时钟四级全允许",
       all(sc.PERM["读时钟"][lv] == sc.ALLOW for lv in (1, 2, 3, 4)))
    ok("启停在 2/3/4 级都受限",
       all(sc.PERM["启停"][lv] == sc.NEED for lv in (2, 3, 4)))
    ok("写时钟在 2/3/4 级都受限",
       all(sc.PERM["写时钟"][lv] == sc.NEED for lv in (2, 3, 4)))
    ok("1 级全部允许",
       all(sc.PERM[op][1] == sc.ALLOW for op in sc.PERM))
    ok("2 级只放行读写数据、读时钟、上传、项目比较，其余 11 项受限",
       sum(1 for op in sc.PERM if sc.PERM[op][2] == sc.NEED) == 11,
       str(sum(1 for op in sc.PERM if sc.PERM[op][2] == sc.NEED)))
    ok("2 级没有任何「不允许」",
       not any(sc.PERM[op][2] == sc.DENY for op in sc.PERM))

    ok("**密码长度 10~63**", (sc.PWD_MIN, sc.PWD_MAX) == (10, 63))
    ok("**四类字符**", set(sc.PWD_CLASSES) == {"小写", "大写", "数字", "特殊"},
       str(sc.PWD_CLASSES))


# ---------------------------------------------------------------- 2 十一条码
def test_all_codes() -> None:
    print("\n--- 2. 十一个码逐条可达 ---")
    ok("CHECK_CODES 有 11 条", len(sc.CHECK_CODES) == 11, str(sc.CHECK_CODES))
    ok("码是 G0~G10 连续",
       sc.CHECK_CODES == [f"G{i}" for i in range(11)], str(sc.CHECK_CODES))

    p = write_tmp(sc.DEMO)
    code, out = run("check", str(p))
    got = set(re.findall(r"^\s+(G\d+)\s+(?:ERROR|WARN|INFO)", out, re.M))
    SEEN.update(got)
    ok("**DEMO 表触发全部 11 个码**", got == set(sc.CHECK_CODES),
       f"缺 {sorted(set(sc.CHECK_CODES) - got)}")
    ok("DEMO 表退出码是 1", code == 1, str(code))
    ok("DEMO 每行 16 列", all(len(r.split(",")) == 16
                              for r in sc.DEMO.strip().splitlines()), "列数不对")
    ok("demo 子命令输出与 DEMO 一致", run("demo")[1].strip() == sc.DEMO.strip())
    ok("codes 子命令列出 11 条",
       all(c in run("codes")[1] for c in sc.CHECK_CODES))
    ok("map 子命令列出四级名称",
       all(n in run("map")[1] for n in sc.LEVELS.values()))


# ---------------------------------------------------------------- 3 密码
def test_pwd() -> None:
    print("\n--- 3. 密码强度 ---")
    full = ("是", "是", "是", "是")
    ok("**长度 10 放行**", "G1" not in codes([entry("2", "10", full)]))
    ok("**长度 9 报 G1**", "G1" in codes([entry("2", "9", full)]))
    ok("**长度 63 放行**", "G1" not in codes([entry("2", "63", full)]))
    ok("**长度 64 报 G1**", "G1" in codes([entry("2", "64", full)]))
    ok("长度 0 不报 G1（不设密码）",
       "G1" not in codes([entry("1", "0", ("否", "否", "否", "否"))]))

    for i, name in enumerate(("小写", "大写", "数字", "特殊")):
        cls = list(full)
        cls[i] = "否"
        ok(f"**缺{name}报 G1**", "G1" in codes([entry("2", "12", tuple(cls))]))

    fs, _ = sc.judge([entry("2", "8", full)])
    msg = [f["msg"] for f in fs if f["code"] == "G1"][0]
    ok("G1 报文写出实际长度", "8" in msg, msg)
    ok("G1 报文写出要求范围", "10~63" in msg, msg)
    hint = [f["hint"] for f in fs if f["code"] == "G1"][0]
    ok("G1 的 hint 写明四类必须同时具备", "四类" in hint, hint)

    # 没填 ≠ 不合格
    fs, blind = sc.judge([entry("2", "12", ("是", "", "", ""))])
    ok("**四类没填时不报 G1**", "G1" not in {f["code"] for f in fs},
       str([f["code"] for f in fs]))
    ok("**四类没填时进盲区**", any("四类字符" in b for b in blind), str(blind))
    fs, blind = sc.judge([entry("2", "12", full)])
    ok("四类填齐时不进这条盲区",
       not any("四类字符" in b for b in blind), str(blind))

    code, out = run("pwd", "--len", "12", "--lower", "是", "--upper", "是",
                    "--digit", "是", "--special", "否")
    ok("pwd 子命令指出缺哪类", "缺特殊" in out, out)
    ok("pwd 子命令退出 0（只是判定）", code == 0, str(code))
    ok("pwd 不给 --len → 3", run("pwd")[0] == 3)


# ---------------------------------------------------------------- 4 锁死
def test_lockout() -> None:
    print("\n--- 4. 4 级的两个锁死 ---")
    full = ("是", "是", "是", "是")
    ok("**4 级 + 有程序 报 G3**",
       "G3" in codes([entry("4", "12", full, "是", "是")]))
    ok("4 级 + 无程序 不报 G3",
       "G3" not in codes([entry("4", "12", full, "否", "是")]))
    ok("3 级 + 有程序 不报 G3",
       "G3" not in codes([entry("3", "12", full, "是", "是")]))

    ok("**4 级 + 有程序 + 无备份 报 G4**",
       "G4" in codes([entry("4", "12", full, "是", "否")]))
    ok("4 级 + 有程序 + 有备份 不报 G4",
       "G4" not in codes([entry("4", "12", full, "是", "是")]))
    ok("**4 级 + 有程序 + 有备份 报 G5**",
       "G5" in codes([entry("4", "12", full, "是", "是")]))
    ok("4 级 + 无程序 + 无备份 报 G4（WARN 版）",
       "G4" in codes([entry("4", "12", full, "否", "否")]))
    fs, _ = sc.judge([entry("4", "12", full, "否", "否")])
    sev = [f["severity"] for f in fs if f["code"] == "G4"][0]
    ok("无程序时 G4 降成 WARN", sev == "WARN", sev)

    fs, _ = sc.judge([entry("4", "12", full, "是", "否")])
    hint = [f["hint"] for f in fs if f["code"] == "G3"][0]
    ok("G3 的 hint 引用官方两句明文",
       "只有在 CPU 没有用户程序时才能更改权限级别" in hint
       and "存在有效用户程序时无法通过新的密码级别下载新的系统块" in hint, hint)
    hint4 = [f["hint"] for f in fs if f["code"] == "G4"][0]
    ok("G4 的 hint 写明密码已知也传不上来", "密码已知也传不上来" in hint4, hint4)


# ---------------------------------------------------------------- 5 级别与密码
def test_level_pwd() -> None:
    print("\n--- 5. 级别与密码的搭配 ---")
    full = ("是", "是", "是", "是")
    for lv in ("2", "3", "4"):
        ok(f"**{lv} 级 + 密码长度 0 报 G2**",
           "G2" in codes([entry(lv, "0", full)]))
    ok("1 级 + 密码长度 0 不报 G2",
       "G2" not in codes([entry("1", "0", full)]))
    fs, _ = sc.judge([entry("3", "0", full)])
    hint = [f["hint"] for f in fs if f["code"] == "G2"][0]
    ok("G2 的 hint 写明「没密码就是 1 级」", "1 级" in hint, hint)

    ok("级别写中文也认", "G2" in codes([entry("最低权限", "0", full)]))
    ok("级别写「禁止上传」也认",
       "G3" in codes([entry("禁止上传", "12", full, "是", "是")]))


# ---------------------------------------------------------------- 6 通信限制
def test_limit() -> None:
    print("\n--- 6. 通信写入限制 ---")
    full = ("是", "是", "是", "是")
    ok("限制范围覆盖要写范围 → 不报 G6",
       "G6" not in codes([entry("2", "12", full, limit="是", lim_start="100",
                                lim_len="100", wr_start="150", wr_len="2")]))
    ok("**正好贴左边界放行**",
       "G6" not in codes([entry("2", "12", full, limit="是", lim_start="100",
                                lim_len="100", wr_start="100", wr_len="2")]))
    ok("**正好贴右边界放行**",
       "G6" not in codes([entry("2", "12", full, limit="是", lim_start="100",
                                lim_len="100", wr_start="198", wr_len="2")]))
    ok("**右边界越 1 字节报 G6**",
       "G6" in codes([entry("2", "12", full, limit="是", lim_start="100",
                            lim_len="100", wr_start="199", wr_len="2")]))
    ok("**左边界越 1 字节报 G6**",
       "G6" in codes([entry("2", "12", full, limit="是", lim_start="100",
                            lim_len="100", wr_start="99", wr_len="1")]))
    ok("没勾限制时不报 G6",
       "G6" not in codes([entry("2", "12", full, limit="否", wr_start="9999",
                                wr_len="2")]))

    fs, _ = sc.judge([entry("2", "12", full, limit="是", lim_start="100",
                            lim_len="20", wr_start="300", wr_len="2")])
    msg = [f["msg"] for f in fs if f["code"] == "G6"][0]
    ok("G6 报文写出两个区间", "V300~V301" in msg and "V100~V119" in msg, msg)
    hint = [f["hint"] for f in fs if f["code"] == "G6"][0]
    ok("G6 的 hint 写明「不限制程序写入」", "不限制用户程序写入" in hint, hint)
    ok("G6 的 hint 写明不报错", "不报错" in hint, hint)

    ok("**限制 0 字节报 G7**",
       "G7" in codes([entry("2", "12", full, limit="是", lim_start="100",
                            lim_len="0")]))
    ok("限制非 0 不报 G7",
       "G7" not in codes([entry("2", "12", full, limit="是", lim_start="100",
                                lim_len="1")]))
    fs, _ = sc.judge([entry("2", "12", full, limit="是", lim_start="100",
                            lim_len="0")])
    hint = [f["hint"] for f in fs if f["code"] == "G7"][0]
    ok("G7 的 hint 建议取消勾选而不是填 0", "取消勾选" in hint, hint)


# ---------------------------------------------------------------- 7 串口与操作
def test_serial_and_ops() -> None:
    print("\n--- 7. 串口允许位与「要做的事」 ---")
    full = ("是", "是", "是", "是")
    fs, _ = sc.judge([entry("2", "12", full, serial="是")])
    hint = [f["hint"] for f in fs if f["code"] == "G8"][0]
    ok("有密码 + 勾选 → 免密改模式", "不用输密码" in hint, hint)
    ok("有密码 + 勾选 → 点出这是绕过密码的口子", "绕过密码" in hint, hint)
    fs, _ = sc.judge([entry("2", "12", full, serial="否")])
    hint = [f["hint"] for f in fs if f["code"] == "G8"][0]
    ok("有密码 + 不勾 → 改不了", "改不了模式" in hint, hint)
    fs, _ = sc.judge([entry("1", "0", full, serial="是")])
    msg = [f["msg"] for f in fs if f["code"] == "G8"][0]
    ok("无密码 → 勾不勾都一样", "勾不勾都一样" in msg, msg)
    hint = [f["hint"] for f in fs if f["code"] == "G8"][0]
    ok("无密码那一条引官方原话", "无论是否选中复选框" in hint, hint)
    ok("没填串口允许就不出 G8",
       "G8" not in codes([entry("2", "12", full)]))

    ok("**4 级 + 上传 报 G9**",
       "G9" in codes([entry("4", "12", full, prog="否", backup="是",
                            ops="上传")]))
    ok("**4 级 + 程序状态 报 G9**",
       "G9" in codes([entry("4", "12", full, prog="否", backup="是",
                            ops="程序状态")]))
    ok("**4 级 + 项目比较 报 G9**",
       "G9" in codes([entry("4", "12", full, prog="否", backup="是",
                            ops="项目比较")]))
    ok("**3 级 + 上传 不报 G9（只是受限）**",
       "G9" not in codes([entry("3", "12", full, prog="否", backup="是",
                                ops="上传")]))
    ok("**2 级 + 上传 不报 G9（允许）**",
       "G9" not in codes([entry("2", "12", full, prog="否", backup="是",
                                ops="上传")]))
    ok("4 级 + 下载 不报 G9（受限）",
       "G9" not in codes([entry("4", "12", full, prog="否", backup="是",
                                ops="下载")]))
    ok("1 级 + 上传 不报 G9",
       "G9" not in codes([entry("1", "0", full, ops="上传")]))

    fs, _ = sc.judge([entry("4", "12", full, prog="否", backup="是",
                            ops="上传")])
    hint = [f["hint"] for f in fs if f["code"] == "G9"][0]
    ok("G9 的 hint 强调「密码已知也做不了」",
       "密码已知也做不了" in hint, hint)
    ok("G9 的 hint 把「受限」与「不允许」区分开",
       "输密码可以做" in hint, hint)

    ok("操作名别名「上载」也认",
       "G9" in codes([entry("4", "12", full, prog="否", backup="是",
                            ops="上载")]))
    ok("多个操作分号分隔",
       codes([entry("4", "12", full, prog="否", backup="是",
                    ops="上传;程序状态")]).count("G9") == 2)

    fs, blind = sc.judge([entry("2", "12", full)])
    ok("**没填要做的事进盲区**", any("要做的事" in b for b in blind), str(blind))


# ---------------------------------------------------------------- 8 汇总与退出码
def test_summary_and_exit() -> None:
    print("\n--- 8. 汇总与四种退出码 ---")
    full = ("是", "是", "是", "是")
    es = [entry("1", "0", ops="上传", cpu="A", line=2),
          entry("4", "12", full, prog="否", backup="是", ops="上传",
                cpu="B", line=3)]
    fs, _ = sc.judge(es)
    info = [f for f in fs if f["code"] == "G10"]
    ok("**汇总只有一条**", len(info) == 1, str(len(info)))
    msg = info[0]["msg"]
    ok("汇总报出台数", "共 2 台" in msg, msg)
    ok("汇总报出级别分布", "1 级 1 台" in msg and "4 级 1 台" in msg, msg)
    ok("汇总的 hint 逐台一行", info[0]["hint"].count("\n") == 1, info[0]["hint"])
    ok("汇总里 4 级那台列出三类条数", "允许" in info[0]["hint"], info[0]["hint"])

    ok("文件不存在 → 3", run("check", "没有.csv")[0] == 3)
    ok("空文件 → 3", run("check", str(write_tmp("")))[0] == 3)
    ok("只有表头 → 3", run("check", str(write_tmp(HEADER + "\n")))[0] == 3)
    ok("没有「级别」列 → 3",
       run("check", str(write_tmp("CPU,密码长度\nC1,12\n")))[0] == 3)

    clean = (HEADER + "\n"
             "C1,1,0,否,否,否,否,是,否,否,,,,,,上传\n"
             "C2,2,12,是,是,是,是,是,是,否,,,,,,下载\n")
    code, out = run("check", str(write_tmp(clean)))
    ok("**干净表退 0**", code == 0, f"{code}\n{out[-300:]}")
    ok("干净表不出现「盲区」段", "盲区（没查出问题" not in out)
    ok("干净表仍列出边界段", "边界（永远成立，不算盲区）" in out)
    ok("干净表仍有 G10 汇总", "G10" in out)

    blind = HEADER + "\nC1,3,12,是,是,是,是,是,是,否,,,,,,\n"
    code, out = run("check", str(write_tmp(blind)))
    ok("**有盲区退 2（不是通过）**", code == 2, str(code))
    ok("盲区段写明缺什么", "要做的事" in out, out)

    bad = HEADER + "\nC1,4,12,是,是,是,是,是,否,否,,,,,,上传\n"
    ok("有 ERROR 退 1", run("check", str(write_tmp(bad)))[0] == 1)

    d = Path(tempfile.mkdtemp())
    p = d / "gbk.csv"
    p.write_bytes((HEADER + "\nC1,1,0,否,否,否,否,是,否,否,,,,,,上传\n").encode("gbk"))
    ok("GBK 文件也能读", run("check", str(p))[0] in (0, 2))

    code, out = run("check", str(write_tmp(bad)), "--json")
    try:
        data = json.loads(out)
        ok("--json 输出可解析", isinstance(data.get("findings"), list))
        ok("--json 的每条 finding 有 code/severity/msg",
           all({"code", "severity", "msg"} <= set(f) for f in data["findings"]))
        ok("--json 带 blind 字段", "blind" in data)
    except json.JSONDecodeError:
        ok("--json 输出可解析", False, out[:200])

    ok("无子命令打帮助并退 3", run()[0] == 3)


# ---------------------------------------------------------------- 9 perm/calc
def test_subcommands() -> None:
    print("\n--- 9. perm 与 calc 子命令 ---")
    code, out = run("perm", "--level", "4", "--op", "上传")
    ok("perm 能判 4 级上传", code == 0 and "不允许" in out, out[:120])
    ok("perm 列出四级对照",
       "1 级 完全权限：允许" in out and "3 级 最低权限：受限" in out, out)
    ok("perm 级别认不出 → 3", run("perm", "--level", "5", "--op", "上传")[0] == 3)
    ok("perm 操作认不出 → 3",
       run("perm", "--level", "4", "--op", "刷机")[0] == 3)

    code, out = run("calc", "--cpu", "C1", "--level", "4", "--pwd-len", "12",
                    "--lower", "是", "--upper", "是", "--digit", "是",
                    "--special", "是", "--prog", "是", "--backup", "否",
                    "--ops", "上传")
    ok("calc 有错退 1", code == 1, str(code))
    ok("calc 输出带级别名", "不允许上传" in out, out)
    ok("calc 不重复给整表汇总", "共 1 台" not in out, out)
    ok("calc 缺 --level → 3", run("calc")[0] == 3)
    ok("calc 级别认不出 → 3", run("calc", "--level", "9")[0] == 3)
    ok("calc 干净 → 0",
       run("calc", "--level", "1", "--pwd-len", "0", "--prog", "是",
           "--ops", "上传")[0] == 0)


# ---------------------------------------------------------------- 10 渲染
def test_render() -> None:
    print("\n--- 10. 渲染 ---")
    ok("_w 中文按 2 算", sc._w("中文") == 4)
    out = sc.render_map()
    ok("map 列出四级名称", all(n in out for n in sc.LEVELS.values()))
    ok("map 列出十五项操作", all(op in out for op in sc.PERM))
    ok("map 写出密码 10~63", "10~63" in out or "10~" in out)
    ok("map 写出四类字符", all(c in out for c in sc.PWD_CLASSES))
    ok("map 写出 4 级两条锁死", "没有用户程序" in out)
    ok("map 写出通信限制只限通信", "不限制用户程序写入" in out)
    ok("map 写出串口真值表", "勾不勾都行" in out)
    ok("map 写出忘记密码无解密", "没有解密的方法" in out)
    ok("map 无行尾空白", not any(ln != ln.rstrip() for ln in out.splitlines()))

    out = sc.render_codes()
    ok("codes 写出 11 条", all(c in out for c in sc.CHECK_CODES))
    ok("codes 写出退出码", "退出码" in out)

    fs, blind = sc.judge([entry("4", "12", ("是", "是", "是", "是"),
                                "是", "否", ops="上传")])
    out = sc.render([entry("4", "12", ("是", "是", "是", "是"), "是", "否",
                           ops="上传")], fs, blind)
    ok("render 有边界段", "边界（永远成立，不算盲区）" in out)
    ok("_emit 的 hint 用箭头起头", "        → " in out)
    ok("码按数字排序（G3 在 G10 前）", out.index("G3") < out.index("G10"))


# ---------------------------------------------------------------- 11 文档
def test_docs() -> None:
    print("\n--- 11. 参考页与源码一致 ---")
    ok("**参考页列出 11 个码**", all(c in DOC for c in sc.CHECK_CODES))
    ok("参考页列出四级名称", all(n in DOC for n in sc.LEVELS.values()))
    ok("参考页列出十五项操作", all(op in DOC for op in sc.PERM))
    ok("参考页写出密码 10~63", "10~63" in DOC or "10 到 63" in DOC)
    ok("参考页写出四类字符", "小写" in DOC and "特殊字符" in DOC)
    ok("参考页写出 4 级两条锁死",
       "只有在 CPU 没有用户程序时才能更改权限级别" in DOC)
    ok("参考页写出「即使密码已知」", "即使密码已知" in DOC)
    ok("参考页写出通信限制只限通信", "不限制用户程序写入" in DOC)
    ok("参考页写出 I/Q/AQ/M 全禁", "I、Q、AQ、M" in DOC)
    ok("参考页写出串口三种组合", "勾或不勾" in DOC or "勾不勾" in DOC)
    ok("参考页写出忘记密码无解密", "没有解密的方法" in DOC)
    ok("参考页写出授权保持一分钟", "一分钟" in DOC)
    ok("参考页标出 inferred", "inferred" in DOC)
    ok("参考页有来源节", any(l.startswith("## ") and l.rstrip().endswith("来源") for l in DOC.splitlines()))
    ok("参考页标出 official", "official" in DOC)
    ok("参考页写明不试密码", "不试密码" in DOC)
    ok("参考页指向存储卡那一篇", "memcard.md" in DOC)
    ok("源码 docstring 写明 11 条", "共 11 条" in SRC)
    ok("源码 docstring 写明不要真密码", "不要真密码" in SRC)
    ok("边界里写明不试密码", any("不试密码" in b for b in sc.BOUNDARY))
    ok("BOUNDARY 不含裸「盲区」二字",
       all("盲区" not in b or "不算盲区" in b for b in sc.BOUNDARY))


# ---------------------------------------------------------------- 12 变异
def test_mutation() -> None:
    print("\n--- 12. 变异测试 ---")
    full = ("是", "是", "是", "是")
    saved = sc.PERM["上传"][4]
    try:
        sc.PERM["上传"][4] = sc.NEED
        ok("**把 4 级上传改成「受限」后 G9 消失**",
           "G9" not in codes([entry("4", "12", full, prog="否", backup="是",
                                    ops="上传")]))
    finally:
        sc.PERM["上传"][4] = saved
    ok("还原后 G9 回来",
       "G9" in codes([entry("4", "12", full, prog="否", backup="是",
                            ops="上传")]))

    saved_min = sc.PWD_MIN
    try:
        sc.PWD_MIN = 8
        ok("**把最短长度改成 8 后长度 9 不再报 G1**",
           "G1" not in codes([entry("2", "9", full)]))
    finally:
        sc.PWD_MIN = saved_min
    ok("还原后 G1 回来", "G1" in codes([entry("2", "9", full)]))

    saved_cls = sc.PWD_CLASSES
    try:
        sc.PWD_CLASSES = ("小写", "大写", "数字")
        ok("**把「特殊」移出要求后缺特殊不再报 G1**",
           "G1" not in codes([entry("2", "12", ("是", "是", "是", "否"))]))
    finally:
        sc.PWD_CLASSES = saved_cls
    ok("还原后 G1 回来",
       "G1" in codes([entry("2", "12", ("是", "是", "是", "否"))]))


def main() -> int:
    test_perm_table()
    test_all_codes()
    test_pwd()
    test_lockout()
    test_level_pwd()
    test_limit()
    test_serial_and_ops()
    test_summary_and_exit()
    test_subcommands()
    test_render()
    test_docs()
    test_mutation()

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    if FAIL == 0:
        print(f"（覆盖到的检查码：{', '.join(sorted(SEEN, key=lambda c: int(c[1:])))}）")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
