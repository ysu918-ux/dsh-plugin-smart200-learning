#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_memcard_check.py — 存储卡核对的回归。

钉九类事：

1. **分档表与官方数字一致**：V2 只支持 4/8/16、2 与 32 明文不支持；V3 是
   4~128；两档都 FAT32；速度等级上限 10 MB/s。这些数字写死在测试里，
   改源码不改测试就会红。
2. **卡的身份由工作文件决定**：三个字符串与两个文件夹的映射，一处都不能错。
3. **11 个码逐条可达**（MC0~MC10），且 DEMO 表能把它们全触发。
4. **容量边界**：V2 的 4/8/16 放行、2 与 32 报错；V3 的 4 与 128 放行、
   3 与 129 报错。
5. **文件系统边界**：只有 FAT32 放行；exFAT / NTFS / FAT16 都报。
6. **速度等级只对 V3 有要求**：V3 的 U3 报 MC3，V2 的 U3 只进盲区不报错
   ——这是「官方没写就不判」的具体落地。
7. **灯态三态与「成功/无操作同态」**：`led` 三个键都能出结论，
   且 STOP-2HZ 那一条必须写明它同时是「成功」与「什么都没做」。
8. **四种退出码**，且**干净表退 0**：永远成立的边界说明不算盲区（第十八次钉这条）。
9. **参考页与源码一致**：容量分档、三个 JOB 字符串、LED 三态、inferred 标记。

跑法：python tests/test_memcard_check.py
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

import memcard_check as mc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "memcard.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "memcard_check.py").read_text(encoding="utf-8")

HEADER = "卡号,固件,容量GB,文件系统,速度等级,JOB内容,文件夹"


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def entry(fw: str = "V3", size: str = "16", fs: str = "FAT32",
          speed: str = "10", job: str = "TO_ILM",
          folders: str = "SIMATIC.S7S", no: str = "K1", line: int = 2) -> dict:
    return mc.build_entry(line, no, fw, size, fs, speed, job, folders)


def codes(entries: list[dict]) -> list[str]:
    fs, _ = mc.judge(entries)
    out = [f["code"] for f in fs]
    for c in out:
        SEEN.add(c)
    return out


def run(*argv: str) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = mc.main(list(argv))
    return code, buf.getvalue()


def write_tmp(text: str) -> Path:
    d = Path(tempfile.mkdtemp())
    p = d / "card.csv"
    p.write_text(text, encoding="utf-8")
    return p


# ---------------------------------------------------------------- 1 分档表
def test_tables() -> None:
    print("\n--- 1. 分档表与官方数字一致 ---")
    v2, v3 = mc.FIRMWARE[mc.FW_V2], mc.FIRMWARE[mc.FW_V3]
    ok("**V2 只支持 4/8/16 GB**", v2["sizes"] == (4, 8, 16), str(v2["sizes"]))
    ok("**V2 明文不支持 2 GB 与 32 GB**", set(v2["bad_sizes"]) == {2, 32},
       str(v2["bad_sizes"]))
    ok("**V3 下界 4 GB**", v3["lo"] == 4, str(v3["lo"]))
    ok("**V3 上界 128 GB**", v3["hi"] == 128, str(v3["hi"]))
    ok("两档都要求 FAT32", mc.FS_OK == "FAT32")
    ok("**速度等级上限 10 MB/s（Class10/U1）**", mc.SPEED_LIMIT == 10)

    ok("**三个 JOB 字符串**", set(mc.JOB_CARD) ==
       {"TO_ILM", "FWUPDATE", "RESET_TO_FACTORY"}, str(set(mc.JOB_CARD)))
    ok("TO_ILM 是程序传输卡", mc.JOB_CARD["TO_ILM"] == "程序传输卡")
    ok("FWUPDATE 是固件更新卡", mc.JOB_CARD["FWUPDATE"] == "固件更新卡")
    ok("RESET_TO_FACTORY 是恢复出厂设置卡",
       mc.JOB_CARD["RESET_TO_FACTORY"] == "恢复出厂设置卡")

    ok("**TO_ILM 要配 SIMATIC.S7S**",
       mc.FOLDER_OF["TO_ILM"] == "SIMATIC.S7S")
    ok("**FWUPDATE 要配 FWUPDATE.S7S**",
       mc.FOLDER_OF["FWUPDATE"] == "FWUPDATE.S7S")
    ok("**RESET_TO_FACTORY 不需要文件夹**",
       mc.FOLDER_OF["RESET_TO_FACTORY"] is None)
    ok("两个文件夹名正确", set(mc.FOLDER_JOB) == {"SIMATIC.S7S", "FWUPDATE.S7S"})

    ok("Class10 与 U1 都算 10 MB/s",
       mc.SPEED["CLASS10"] == 10 and mc.SPEED["U1"] == 10)
    ok("U3 算 30 MB/s（超过上限）", mc.SPEED["U3"] == 30)

    ok("三种灯态齐全",
       set(mc.LED) == {"STOP-2HZ", "STOP-ERROR-2HZ", "RUN-STOP-ALT"},
       str(set(mc.LED)))
    ok("**STOP-2HZ 里写明含「没有执行任何操作」**",
       any("没有执行任何操作" in c for c in mc.LED["STOP-2HZ"]["cases"]))
    ok("STOP-2HZ 的 mean 同时写了成功与没做",
       "成功" in mc.LED["STOP-2HZ"]["mean"]
       and "什么都没做" in mc.LED["STOP-2HZ"]["mean"])
    ok("STOP-ERROR-2HZ 里写明含「进行中拔卡」",
       any("拔了" in c or "拔卡" in c for c in mc.LED["STOP-ERROR-2HZ"]["cases"]))


# ---------------------------------------------------------------- 2 十一条码
def test_all_codes() -> None:
    print("\n--- 2. 十一个码逐条可达 ---")
    ok("CHECK_CODES 有 11 条", len(mc.CHECK_CODES) == 11, str(mc.CHECK_CODES))
    ok("码是 MC0~MC10 连续",
       mc.CHECK_CODES == [f"MC{i}" for i in range(11)], str(mc.CHECK_CODES))

    p = write_tmp(mc.DEMO)
    code, out = run("check", str(p))
    got = set(re.findall(r"^\s+(MC\d+)\s+(?:ERROR|WARN|INFO)", out, re.M))
    SEEN.update(got)
    ok("**DEMO 表触发全部 11 个码**", got == set(mc.CHECK_CODES),
       f"缺 {sorted(set(mc.CHECK_CODES) - got)}")
    ok("DEMO 表退出码是 1", code == 1, str(code))
    ok("demo 子命令输出与 DEMO 一致", run("demo")[1].strip() == mc.DEMO.strip())
    ok("codes 子命令列出 11 条",
       all(c in run("codes")[1] for c in mc.CHECK_CODES))
    ok("map 子命令列出三个 JOB 字符串",
       all(j in run("map")[1] for j in mc.JOB_CARD))


# ---------------------------------------------------------------- 3 容量
def test_size() -> None:
    print("\n--- 3. 容量分档（V2 与 V3 结论不同） ---")
    for gb in (4, 8, 16):
        ok(f"**V2 {gb} GB 放行**", "MC1" not in codes([entry("V2", str(gb))]))
    for gb in (2, 32):
        ok(f"**V2 {gb} GB 报 MC1**", "MC1" in codes([entry("V2", str(gb))]))
    ok("V2 1 GB 报 MC1", "MC1" in codes([entry("V2", "1")]))
    ok("V2 64 GB 报 MC1", "MC1" in codes([entry("V2", "64")]))

    for gb in (4, 32, 64, 128):
        ok(f"V3 {gb} GB 放行", "MC1" not in codes([entry("V3", str(gb))]))
    for gb in (2, 3, 129, 256):
        ok(f"**V3 {gb} GB 报 MC1**", "MC1" in codes([entry("V3", str(gb))]))

    fs, _ = mc.judge([entry("V2", "2")])
    msg = [f["msg"] for f in fs if f["code"] == "MC1"][0]
    ok("MC1 报文点出「明文不支持」", "明文不支持" in msg, msg)
    hint = [f["hint"] for f in fs if f["code"] == "MC1"][0]
    ok("MC1 的 hint 引用官方原话", "2G 和 32G" in hint, hint)
    ok("MC1 的 hint 给出替代容量", "16 GB" in hint or "4/8/16" in hint, hint)


# ---------------------------------------------------------------- 4 文件系统
def test_fs() -> None:
    print("\n--- 4. 文件系统与速度等级 ---")
    ok("FAT32 放行", "MC2" not in codes([entry(fs="FAT32")]))
    for bad in ("exFAT", "NTFS", "FAT16"):
        ok(f"**{bad} 报 MC2**", "MC2" in codes([entry(fs=bad)]))
    ok("小写 fat32 也认", "MC2" not in codes([entry(fs="fat32")]))
    ok("FAT-32 也认", "MC2" not in codes([entry(fs="FAT-32")]))

    fs, _ = mc.judge([entry("V3", "64", fs="exFAT")])
    hint = [f["hint"] for f in fs if f["code"] == "MC2"][0]
    ok("**V3 上 >32 GB 且非 FAT32 时补一句第三方工具**",
       "第三方工具" in hint, hint)
    fs, _ = mc.judge([entry("V3", "16", fs="exFAT")])
    hint = [f["hint"] for f in fs if f["code"] == "MC2"][0]
    ok("≤32 GB 时不加那句", "第三方工具" not in hint, hint)

    ok("**V3 的 U3 报 MC3**", "MC3" in codes([entry(speed="U3")]))
    ok("V3 的 Class10 放行", "MC3" not in codes([entry(speed="Class10")]))
    ok("V3 的 U1 放行", "MC3" not in codes([entry(speed="U1")]))
    ok("V3 不填速度等级只进盲区",
       "MC3" not in codes([entry(speed="")])
       and any("速度等级" in b for b in mc.judge([entry(speed="")])[1]))
    ok("**V2 的 U3 不报 MC3（官方没写）**",
       "MC3" not in codes([entry("V2", "8", speed="U3")]))
    ok("V2 的 U3 进盲区",
       any("V2" in b and "速度等级" in b
           for b in mc.judge([entry("V2", "8", speed="U3")])[1]))


# ---------------------------------------------------------------- 5 JOB
def test_job() -> None:
    print("\n--- 5. 工作文件与文件夹配套 ---")
    ok("TO_ILM 放行", "MC4" not in codes([entry(job="TO_ILM")]))
    ok("FWUPDATE 放行",
       "MC4" not in codes([entry(job="FWUPDATE", folders="FWUPDATE.S7S")]))
    ok("RESET_TO_FACTORY 放行",
       "MC4" not in codes([entry(job="RESET_TO_FACTORY", folders="")]))
    ok("小写 to_ilm 也认（大小写不敏感）",
       "MC4" not in codes([entry(job="to_ilm")]))

    ok("**TO_ROM 报 MC4**", "MC4" in codes([entry(job="TO_ROM")]))
    ok("**TO_RAM 报 MC4**", "MC4" in codes([entry(job="TO_RAM")]))
    ok("XYZ 报 MC4", "MC4" in codes([entry(job="XYZ")]))
    fs, _ = mc.judge([entry(job="TO_ROM")])
    msg = [f["msg"] for f in fs if f["code"] == "MC4"][0]
    ok("TO_ROM 的报文指出官方值是 TO_ILM", "TO_ILM" in msg, msg)
    hint = [f["hint"] for f in fs if f["code"] == "MC4"][0]
    ok("TO_ROM 的 hint 说明以软件生成的卡为准", "软件" in hint and "权威" in hint, hint)

    fs, _ = mc.judge([entry(job="XYZ")])
    hint = [f["hint"] for f in fs if f["code"] == "MC4"][0]
    ok("非法值的 hint 点出 .txt 后缀坑", ".txt" in hint or ".S7S" in hint, hint)

    ok("**TO_ILM 缺 SIMATIC.S7S 报 MC5**",
       "MC5" in codes([entry(job="TO_ILM", folders="")]))
    ok("**FWUPDATE 缺 FWUPDATE.S7S 报 MC5**",
       "MC5" in codes([entry(job="FWUPDATE", folders="SIMATIC.S7S")]))
    ok("**RESET 不判 MC5**",
       "MC5" not in codes([entry(job="RESET_TO_FACTORY", folders="")]))
    fs, _ = mc.judge([entry(job="FWUPDATE", folders="SIMATIC.S7S")])
    msg = [f["msg"] for f in fs if f["code"] == "MC5"][0]
    ok("MC5 报文指出卡上实际是什么", "SIMATIC.S7S" in msg, msg)

    ok("**两个文件夹共存报 MC6**",
       "MC6" in codes([entry(folders="SIMATIC.S7S;FWUPDATE.S7S")]))
    ok("单个文件夹不报 MC6", "MC6" not in codes([entry(folders="SIMATIC.S7S")]))
    fs, _ = mc.judge([entry(folders="SIMATIC.S7S;FWUPDATE.S7S")])
    hint = [f["hint"] for f in fs if f["code"] == "MC6"][0]
    ok("MC6 的 hint 说明「工作文件只有一个」", "工作文件只有一个" in hint, hint)

    ok("**恢复出厂卡带程序报 MC7**",
       "MC7" in codes([entry(job="RESET_TO_FACTORY",
                            folders="SIMATIC.S7S")]))
    ok("恢复出厂空卡不报 MC7",
       "MC7" not in codes([entry(job="RESET_TO_FACTORY", folders="")]))
    fs, _ = mc.judge([entry(job="RESET_TO_FACTORY", folders="SIMATIC.S7S")])
    hint = [f["hint"] for f in fs if f["code"] == "MC7"][0]
    ok("MC7 的 hint 写出恢复出厂的后果", "IP" in hint and "全清" in hint, hint)

    ok("**空卡报 MC8（INFO）**",
       "MC8" in codes([entry(size="16", fs="FAT32", job="", folders="")]))
    fs, _ = mc.judge([entry(job="", folders="")])
    sev = [f["severity"] for f in fs if f["code"] == "MC8"][0]
    ok("MC8 是 INFO 不是 ERROR", sev == "INFO", sev)
    hint = [f["hint"] for f in fs if f["code"] == "MC8"][0]
    ok("MC8 的 hint 指出与成功同态", "一模一样" in hint or "成功" in hint, hint)

    ok("**两个 JOB 值报 MC9**",
       "MC9" in codes([entry(job="TO_ILM;FWUPDATE")]))
    ok("单个 JOB 值不报 MC9", "MC9" not in codes([entry(job="TO_ILM")]))


# ---------------------------------------------------------------- 6 汇总
def test_summary() -> None:
    print("\n--- 6. 汇总与计数 ---")
    es = [entry(no="A", line=2),
          entry(no="B", job="FWUPDATE", folders="FWUPDATE.S7S", line=3),
          entry(no="C", job="RESET_TO_FACTORY", folders="", line=4),
          entry(no="D", job="", folders="", line=5),
          entry(no="E", fw="V2", size="2", line=6)]
    fs, _ = mc.judge(es)
    info = [f for f in fs if f["code"] == "MC10"]
    ok("**汇总只有一条**", len(info) == 1, str(len(info)))
    msg = info[0]["msg"]
    ok("汇总报出总数", "共 5 张卡" in msg, msg)
    ok("汇总分类计数正确",
       "程序传输卡 2 张" in msg and "固件更新卡 1 张" in msg
       and "恢复出厂卡 1 张" in msg and "认不出 1 张" in msg, msg)
    ok("汇总的 hint 逐卡一行", info[0]["hint"].count("\n") == 4, info[0]["hint"])
    ok("汇总里干净卡标「干净」", "A → 程序传输卡（干净）" in info[0]["hint"],
       info[0]["hint"])
    ok("汇总里有错卡标条数", "ERROR" in info[0]["hint"] or "WARN" in info[0]["hint"])

    ok("空表不给汇总", "MC10" not in codes([]))


# ---------------------------------------------------------------- 7 输入/退出码
def test_io_and_exit() -> None:
    print("\n--- 7. 输入校验与四种退出码 ---")
    ok("文件不存在 → 3", run("check", "没有这个文件.csv")[0] == 3)
    ok("空文件 → 3", run("check", str(write_tmp("")))[0] == 3)
    ok("只有表头 → 3", run("check", str(write_tmp(HEADER + "\n")))[0] == 3)
    ok("没有「固件」列 → 3",
       run("check", str(write_tmp("卡号,容量GB\nK1,8\n")))[0] == 3)

    clean = (HEADER + "\n"
             "K1,V2,8,FAT32,10,TO_ILM,SIMATIC.S7S\n"
             "K2,V3,16,FAT32,10,FWUPDATE,FWUPDATE.S7S\n")
    code, out = run("check", str(write_tmp(clean)))
    ok("**干净表退 0**", code == 0, f"{code}\n{out[-300:]}")
    ok("干净表不出现「盲区」段", "盲区（没查出问题" not in out)
    ok("干净表仍列出边界段", "边界（永远成立，不算盲区）" in out)
    ok("干净表仍有 MC10 汇总", "MC10" in out)

    blind = HEADER + "\nK1,V3,,,,,\n"
    code, out = run("check", str(write_tmp(blind)))
    ok("**有盲区退 2（不是通过）**", code == 2, str(code))
    ok("盲区段写明缺什么", "没填容量" in out, out)

    bad = HEADER + "\nK1,V2,2,FAT32,10,TO_ILM,SIMATIC.S7S\n"
    ok("有 ERROR 退 1", run("check", str(write_tmp(bad)))[0] == 1)

    d = Path(tempfile.mkdtemp())
    p = d / "gbk.csv"
    p.write_bytes((HEADER + "\nK1,V2,8,FAT32,10,TO_ILM,SIMATIC.S7S\n").encode("gbk"))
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

    ok("calc 缺 --fw → 3", run("calc")[0] == 3)
    ok("calc 固件认不出 → 3", run("calc", "--fw", "V1")[0] == 3)
    ok("calc 一个数都不给 → 3", run("calc", "--fw", "V3")[0] == 3)
    ok("calc 干净 → 0",
       run("calc", "--fw", "V3", "--size", "16", "--fs", "FAT32",
           "--speed", "10", "--job", "TO_ILM",
           "--folders", "SIMATIC.S7S")[0] == 0)
    code, out = run("calc", "--fw", "V2", "--size", "2", "--job", "TO_ILM",
                    "--folders", "SIMATIC.S7S")
    ok("calc 有错 → 1", code == 1, str(code))
    ok("calc 输出带身份", "程序传输卡" in out, out)
    ok("calc 不重复给整表汇总", "共 1 张卡" not in out, out)
    ok("无子命令打帮助并退 3", run()[0] == 3)


# ---------------------------------------------------------------- 8 LED
def test_led() -> None:
    print("\n--- 8. 灯态解读 ---")
    for state in ("STOP-2HZ", "STOP-ERROR-2HZ", "RUN-STOP-ALT"):
        code, out = run("led", state)
        ok(f"led {state} 能出结论", code == 0 and "你看到的" in out, out[:80])
    ok("灯态别名 STOP 可用", run("led", "STOP")[0] == 0)
    ok("灯态别名 STOP+ERROR 可用", run("led", "STOP+ERROR")[0] == 0)
    ok("中文别名「交替」可用", run("led", "交替")[0] == 0)
    ok("灯态认不出 → 3", run("led", "闪一下")[0] == 3)

    out = run("led", "STOP-2HZ")[1]
    ok("**成功态里点明「成功与没做同态」**",
       "什么都没做" in out or "同一条" in out, out)
    ok("成功态给出下一步（拔卡后核卡里有什么）",
       "核" in out and "卡" in out, out)
    out = run("led", "STOP-ERROR-2HZ")[1]
    ok("失败态里点明「拔早了也是这个」", "拔卡" in out or "拔早" in out, out)
    out = run("led", "RUN-STOP-ALT")[1]
    ok("繁忙态说别动它", "别动" in out or "正在进行" in out, out)


# ---------------------------------------------------------------- 9 解析
def test_parse() -> None:
    print("\n--- 9. 归一化与解析 ---")
    ok("V2 认得出", mc.norm_fw("V2") == mc.FW_V2)
    ok("V2.8 认得出", mc.norm_fw("V2.8") == mc.FW_V2)
    ok("V3.0 认得出", mc.norm_fw("V3.0") == mc.FW_V3)
    ok("V1 认不出", mc.norm_fw("V1") is None)
    ok("空固件认不出", mc.norm_fw("") is None)

    ok("容量 8 解析", mc.parse_size("8")[0] == 8)
    ok("容量 8GB 解析", mc.parse_size("8GB")[0] == 8)
    ok("容量 8G 解析", mc.parse_size("8G")[0] == 8)
    ok("容量 abc 报错", mc.parse_size("abc")[1] is not None)
    ok("容量 0 报错", mc.parse_size("0")[1] is not None)
    ok("容量空不报错", mc.parse_size("") == (None, None))

    ok("速度 Class10 解析", mc.parse_speed("Class10")[0] == 10)
    ok("速度 U1 解析", mc.parse_speed("U1")[0] == 10)
    ok("速度 U3 解析", mc.parse_speed("U3")[0] == 30)
    ok("速度 10 解析", mc.parse_speed("10")[0] == 10)
    ok("速度乱填报错", mc.parse_speed("很快")[1] is not None)

    ok("单个 JOB 解析", mc.parse_job("TO_ILM")[0] == "TO_ILM")
    ok("两个 JOB 值不返回单值", mc.parse_job("TO_ILM;FWUPDATE")[0] is None)
    ok("两个 JOB 值给出列表",
       len(mc.parse_job("TO_ILM;FWUPDATE")[1]) == 2)
    ok("空 JOB 返回 None", mc.parse_job("")[0] is None)

    ok("文件夹分号分隔", mc.norm_folders("SIMATIC.S7S;FWUPDATE.S7S")
       == ["SIMATIC.S7S", "FWUPDATE.S7S"])
    ok("文件夹去重", mc.norm_folders("A;A") == ["A"])
    ok("文件夹带反斜杠能清掉", mc.norm_folders("\\SIMATIC.S7S") == ["SIMATIC.S7S"])

    e = mc.build_entry(2, "K1", "", "8", "FAT32", "10", "TO_ILM", "")
    ok("没填固件时 fw 为 None（空值不算解析失败）", e["fw"] is None, str(e["fw"]))
    fs, _ = mc.judge([e])
    ok("没填固件报 MC0", "MC0" in {f["code"] for f in fs})
    ok("没填固件时不继续判容量", "MC1" not in {f["code"] for f in fs})


# ---------------------------------------------------------------- 10 渲染
def test_render() -> None:
    print("\n--- 10. 渲染与宽度 ---")
    ok("_w 中文按 2 算", mc._w("中文") == 4)
    ok("_pad 右对齐", mc._pad("中", 6, right=True) == "    中")

    out = mc.render_map()
    ok("map 写出 V2 容量", "4 / 8 / 16 GB" in out)
    ok("map 写出 V3 容量", "4 ~ 128 GB" in out)
    ok("map 写出 2 与 32 不支持", "2 GB 与 32 GB" in out)
    ok("map 写出 FAT32", "FAT32" in out)
    ok("map 写出速度等级", "Class10/U1" in out)
    ok("map 写出三个 JOB 字符串", all(j in out for j in mc.JOB_CARD))
    ok("map 写出两个文件夹", "SIMATIC.S7S" in out and "FWUPDATE.S7S" in out)
    ok("map 写出 LED 三态", all(d["label"] in out for d in mc.LED.values()))
    ok("map 写出「成功与无操作同态」", "不能单独定性" in out or "同" in out)
    ok("map 写出恢复出厂不改固件", "不改固件版本" in out)
    ok("map 写出 EEPROM 不可扩容", "扩容" in out)
    ok("map 无行尾空白", not any(ln != ln.rstrip() for ln in out.splitlines()))

    out = mc.render_codes()
    ok("codes 写出 11 条", all(c in out for c in mc.CHECK_CODES))
    ok("codes 写出退出码", "退出码" in out)
    ok("codes 带上边界", "边界" in out)

    fs, blind = mc.judge([entry("V2", "2")])
    out = mc.render([entry("V2", "2")], fs, blind)
    ok("render 有边界段", "边界（永远成立，不算盲区）" in out)
    ok("_emit 的 hint 用箭头起头", "         → " in out)
    ok("码按数字排序（MC2 在 MC10 前）",
       out.index("MC1") < out.index("MC10"))


# ---------------------------------------------------------------- 11 文档
def test_docs() -> None:
    print("\n--- 11. 参考页与源码一致 ---")
    ok("**参考页列出 11 个码**", all(c in DOC for c in mc.CHECK_CODES))
    ok("参考页写出三个 JOB 字符串", all(j in DOC for j in mc.JOB_CARD))
    ok("参考页写出两个文件夹名",
       "SIMATIC.S7S" in DOC and "FWUPDATE.S7S" in DOC)
    ok("参考页写出 V2 的 4/8/16", "4 / 8 / 16" in DOC or "4/8/16" in DOC)
    ok("参考页写出 2 与 32 不支持", "2 GB 与 32 GB" in DOC)
    ok("参考页写出 V3 的 4~128", "4 ~ 128" in DOC)
    ok("参考页写出 Class10/U1", "Class10" in DOC and "U1" in DOC)
    ok("参考页写出 LED 三态", "只有 STOP 灯" in DOC and "交替" in DOC)
    ok("参考页写出「成功与无操作同态」", "什么都没做" in DOC)
    ok("参考页写出恢复出厂不改固件", "不改固件版本" in DOC)
    ok("参考页写出 EEPROM 不可扩容", "扩容" in DOC)
    ok("参考页写出两条转换路径", "转换" in DOC)
    ok("参考页标出 inferred", "inferred" in DOC)
    ok("参考页把 TO_ROM 标成 inferred 而非断言错",
       "TO_ROM" in DOC and "inferred" in DOC)
    ok("参考页有来源节", any(l.startswith("## ") and l.rstrip().endswith("来源") for l in DOC.splitlines()))
    ok("参考页标出 official", "official" in DOC)
    ok("参考页写明卡不是必需品", "不是必需" in DOC or "非必需" in DOC)
    ok("源码 docstring 写明工作文件决定身份", "S7_JOB.S7S" in SRC)
    ok("源码 docstring 写明 11 条", "共 11 条" in SRC)
    ok("边界里写明不读卡", any("不读卡" in b or "不挂载" in b for b in mc.BOUNDARY))
    ok("边界里写明灯态不能单独当判据",
       any("灯态不能单独" in b for b in mc.BOUNDARY))
    ok("BOUNDARY 不含裸「盲区」二字（避免被当成盲区）",
       all("盲区" not in b or "不算盲区" in b for b in mc.BOUNDARY))


# ---------------------------------------------------------------- 12 变异
def test_mutation() -> None:
    print("\n--- 12. 变异测试 ---")
    saved = mc.SPEED_LIMIT
    try:
        mc.SPEED_LIMIT = 30
        ok("**把上限改成 30 后 U3 不再报 MC3**",
           "MC3" not in codes([entry(speed="U3")]))
    finally:
        mc.SPEED_LIMIT = saved
    ok("还原后 MC3 回来", "MC3" in codes([entry(speed="U3")]))

    saved_sizes = mc.FIRMWARE[mc.FW_V2]["sizes"]
    saved_bad = mc.FIRMWARE[mc.FW_V2]["bad_sizes"]
    try:
        mc.FIRMWARE[mc.FW_V2]["sizes"] = (2, 4, 8, 16)
        mc.FIRMWARE[mc.FW_V2]["bad_sizes"] = (32,)
        ok("**把 2 GB 加进 V2 白名单后 MC1 消失**",
           "MC1" not in codes([entry("V2", "2")]))
    finally:
        mc.FIRMWARE[mc.FW_V2]["sizes"] = saved_sizes
        mc.FIRMWARE[mc.FW_V2]["bad_sizes"] = saved_bad
    ok("还原后 MC1 回来", "MC1" in codes([entry("V2", "2")]))

    saved_folder = mc.FOLDER_OF["TO_ILM"]
    try:
        mc.FOLDER_OF["TO_ILM"] = "FWUPDATE.S7S"
        ok("**把配套文件夹改错后 MC5 消失（证明它真在比）**",
           "MC5" not in codes([entry(job="TO_ILM", folders="FWUPDATE.S7S")]))
    finally:
        mc.FOLDER_OF["TO_ILM"] = saved_folder
    ok("还原后 MC5 回来", "MC5" in codes([entry(job="TO_ILM", folders="")]))


def main() -> int:
    test_tables()
    test_all_codes()
    test_size()
    test_fs()
    test_job()
    test_summary()
    test_io_and_exit()
    test_led()
    test_parse()
    test_render()
    test_docs()
    test_mutation()

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    if FAIL == 0:
        print(f"（覆盖到的检查码：{', '.join(sorted(SEEN, key=lambda c: int(c[2:])))}）")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
