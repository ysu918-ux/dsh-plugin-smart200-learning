#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_hsc_freq_check.py —— HSC 频率模式的窗口、型号×模式、方向中断（纯离线）。

钉九类事：

1. 常量：六条码 FR0~FR5 且只有 FR4 是 WARN、三档窗口与顺序、宽/窄两个型号组、
   模式 0/3/6/9、HSC 号范围、CSV 表头。
2. 解析 HSC 号：HSC0 / hsc3 / 0 / HSC7 / HSC8 / HSC12 / 空 / 乱写。
3. 解析窗口：10ms / 10 ms / 10毫秒 / 0.01s / 1s / 1秒 / 100ms / 20ms / 1us / 空。
4. 解析模式、频率、中断：模式 0/9/「模式9」/「三」；250 / 250Hz / 0.25kHz / 0 /
   负 / 「很快」；方向类三种写法 → ok、计数类 → bad、空 → 空、乱写 → 认不出。
5. 表与换算：modes_of 六个号、resolution 三档、fmt_hz、fmt_sec。
6. 逐码：FR0~FR5 每条单独命中一次，并核对文案引的官方原话与数字。
7. 组合：FR1+FR5、FR2+FR3+FR5 可叠、FR0 命中后不再往下判（含 FR5）、
   同一行码号从小到大、两行各报各的。
8. 判不了与不误伤：计数类型进盲区、HSC6/HSC7 进盲区、干净表退 0、
   只有盲区退 2、有问题退 1、文件不存在退 3、空文件与只有表头退 2、
   读不出来的编码进盲区；参数打错退 3 且不喷 Traceback。
9. 输出与 demo：汇总行、`--json`、`--map`、gbk、`map`/`paths`/`demo`、
   `calc` 五种用法、`calc --selfcheck` 八组全对；demo 十五行九问题两判不了、
   六码全覆盖、WARN 只有 FR4。文档与编码：参考页引官方原话、有六条码表、
   有来源、有「不判什么」、写明频率值地址不猜；脚本纯 LF，参考页 CRLF。

跑法：python tests/test_hsc_freq_check.py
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
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import hsc_freq_check as hf  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOCB = (ROOT / "references" / "hsc-freq.md").read_bytes()
DOC = DOCB.decode("utf-8")
SRCB = (ROOT / "scripts" / "hsc_freq_check.py").read_bytes()
SRC = SRCB.decode("utf-8")
TMP = Path(tempfile.mkdtemp(prefix="hffreq_"))
_n = [0]

HEAD = "设备,HSC号,类型,窗口,模式,中断,目标频率,结论,备注"


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


def write(text: str, enc: str = "utf-8") -> Path:
    p = TMP / f"t{_n[0]}.csv"
    _n[0] += 1
    p.write_bytes(text.encode(enc))
    return p


def write_raw(data: bytes) -> Path:
    p = TMP / f"t{_n[0]}.csv"
    _n[0] += 1
    p.write_bytes(data)
    return p


def R(dev="1号机", hsc="HSC0", kind="频率", win="10ms", mode="0",
      intr="方向更改", freq="250", verdict=""):
    # 默认是一行「全对」的：HSC0 模式 0、10 ms 窗口、250 Hz（> 100 Hz）、方向中断
    return (dev, hsc, kind, win, mode, intr, freq, verdict, "")


def csv_of(rows, head: str = HEAD) -> str:
    return head + "\n" + "\n".join(",".join(r) for r in rows) + "\n"


def run(rows, head: str = HEAD):
    p = write(csv_of(rows, head))
    return hf.run_check(p)


def codes(rows) -> list[str]:
    _, f, _ = run(rows)
    for x in f:
        SEEN.add(x["code"])
    return [x["code"] for x in f]


def texts(rows) -> str:
    _, f, _ = run(rows)
    return " | ".join(x["msg"] for x in f)


def blinds(rows) -> list[str]:
    _, _, b = run(rows)
    return b


def run_main(args: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        try:
            rc = hf.main(args)
        except SystemExit as e:
            rc = int(e.code or 0)
    return rc, buf.getvalue() + err.getvalue()


def check_file(rows, enc: str = "utf-8", head: str = HEAD) -> tuple[int, str]:
    p = write(csv_of(rows, head), enc)
    return run_main(["check", str(p)])


def rendered(rows) -> str:
    p = write(csv_of(rows))
    stats, f, b = hf.run_check(p)
    return hf._render(f, b, stats)


def cli(*args: str) -> tuple[int, str]:
    """真跑一遍子进程，专门看 __main__ 那段兜底把退出码改成什么。"""
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "hsc_freq_check.py"), *args],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


# ---------------------------------------------------------------- 1 常量
print("== 1 常量 ==")
check("六条码", len(hf.CHECK_CODES) == 6 and hf.CHECK_CODES[0] == "FR0"
      and hf.CHECK_CODES[-1] == "FR5")
check("码号连续", hf.CHECK_CODES == tuple(f"FR{i}" for i in range(6)))
check("只有 FR4 是 WARN",
      [c for c in hf.CHECK_CODES if hf.SEVERITY[c] == "WARN"] == ["FR4"])
check("其余是 ERROR",
      all(hf.SEVERITY[c] == "ERROR" for c in hf.CHECK_CODES if c != "FR4"))
check("三档窗口", set(hf.WINDOWS) == {"10ms", "100ms", "1s"})
check("窗口由短到长", hf.WINDOW_ORDER == ("10ms", "100ms", "1s"))
check("10ms 是 0.01 s", hf.WINDOWS["10ms"] == 0.01)
check("100ms 是 0.1 s", hf.WINDOWS["100ms"] == 0.1)
check("1s 是 1.0 s", hf.WINDOWS["1s"] == 1.0)
check("宽的四个号", hf.HSC_WIDE == (0, 2, 4, 5))
check("窄的两个号", hf.HSC_ONLY0 == (1, 3))
check("宽组模式 0/3/6/9", hf.MODES_WIDE == (0, 3, 6, 9))
check("窄组只有 0", hf.MODES_ONLY0 == (0,))
check("HSC 号 0~7", hf.HSC_RANGE == (0, 7))
check("表头九列", hf.CSV_HEADER.split(",") == ["设备", "HSC号", "类型", "窗口",
                                              "模式", "中断", "目标频率", "结论", "备注"])

# ---------------------------------------------------------------- 2 HSC 号
print("== 2 HSC 号 ==")
check("HSC0", hf.parse_hsc("HSC0") == 0)
check("hsc3 小写", hf.parse_hsc("hsc3") == 3)
check("HSC 5 带空格", hf.parse_hsc("HSC 5") == 5)
check("裸数字 2", hf.parse_hsc("2") == 2)
check("HSC7 在范围内", hf.parse_hsc("HSC7") == 7)
check("HSC8 越界", hf.parse_hsc("HSC8") is None)
check("HSC12 越界", hf.parse_hsc("HSC12") is None)
check("空着", hf.parse_hsc("") is None)
check("乱写", hf.parse_hsc("三号") is None)

# ---------------------------------------------------------------- 3 窗口
print("== 3 窗口 ==")
check("10ms", hf.parse_window("10ms") == "10ms")
check("10 ms 带空格", hf.parse_window("10 ms") == "10ms")
check("10毫秒", hf.parse_window("10毫秒") == "10ms")
check("0.01s 折成 10ms", hf.parse_window("0.01s") == "10ms")
check("100ms", hf.parse_window("100ms") == "100ms")
check("100 MS 大写", hf.parse_window("100 MS") == "100ms")
check("1s", hf.parse_window("1s") == "1s")
check("1秒", hf.parse_window("1秒") == "1s")
check("20ms 不是三档", hf.parse_window("20ms") is None)
check("1us 不是三档", hf.parse_window("1us") is None)
check("2s 不是三档", hf.parse_window("2s") is None)
check("空着", hf.parse_window("") is None)
check("乱写", hf.parse_window("一小会儿") is None)

# ---------------------------------------------------------------- 4 模式/频率/中断
print("== 4 模式、频率、中断 ==")
check("模式 0", hf.parse_mode("0") == 0)
check("模式 9", hf.parse_mode("9") == 9)
check("「模式9」也认", hf.parse_mode("模式9") == 9)
check("「模式 3」带空格", hf.parse_mode("模式 3") == 3)
check("空着", hf.parse_mode("") is None)
check("「三」不是数字", hf.parse_mode("三") is None)

check("250", hf.parse_freq("250") == 250.0)
check("250Hz", hf.parse_freq("250Hz") == 250.0)
check("0.25kHz 折成 250", hf.parse_freq("0.25kHz") == 250.0)
check("250 赫兹", hf.parse_freq("250 赫兹") == 250.0)
check("0 不算正数", hf.parse_freq("0") is None)
check("负数认不出", hf.parse_freq("-5") is None)
check("空着", hf.parse_freq("") is None)
check("「很快」认不出", hf.parse_freq("很快") is None)

check("方向更改 → ok", hf.parse_intr("方向更改") == "ok")
check("方向 → ok", hf.parse_intr("方向") == "ok")
check("方向输入更改 → ok", hf.parse_intr("方向输入更改") == "ok")
check("计数到预置值 → bad", hf.parse_intr("计数到预置值") == "bad")
check("外部复位 → bad", hf.parse_intr("外部复位") == "bad")
check("预置中断 → bad", hf.parse_intr("预置中断") == "bad")
check("空着 → 空", hf.parse_intr("") == "空")
check("乱写 → 认不出", hf.parse_intr("随便配的") == "认不出")

# ---------------------------------------------------------------- 5 表与换算
print("== 5 表与换算 ==")
check("HSC0 宽", hf.modes_of(0) == (0, 3, 6, 9))
check("HSC1 窄", hf.modes_of(1) == (0,))
check("HSC2 宽", hf.modes_of(2) == (0, 3, 6, 9))
check("HSC3 窄", hf.modes_of(3) == (0,))
check("HSC4 宽", hf.modes_of(4) == (0, 3, 6, 9))
check("HSC5 宽", hf.modes_of(5) == (0, 3, 6, 9))
check("10ms 分辨率 100 Hz", hf.resolution("10ms") == 100.0)
check("100ms 分辨率 10 Hz", hf.resolution("100ms") == 10.0)
check("1s 分辨率 1 Hz", hf.resolution("1s") == 1.0)
check("fmt_hz 100", hf.fmt_hz(100.0) == "100 Hz")
check("fmt_hz 0.5", hf.fmt_hz(0.5) == "0.5 Hz")
check("fmt_hz 2000 折 kHz", hf.fmt_hz(2000.0) == "2 kHz")
check("fmt_sec 0.01", hf.fmt_sec(0.01) == "10 ms")
check("fmt_sec 0.1", hf.fmt_sec(0.1) == "100 ms")
check("fmt_sec 1", hf.fmt_sec(1.0) == "1 s")

# ---------------------------------------------------------------- 6 逐码
print("== 6 逐码 ==")
check("干净行不报", codes([R()]) == [])
check("干净行退 0", check_file([R()])[0] == 0)

check("FR0 设备空", codes([R(dev="")]) == ["FR0"])
check("FR0 设备空文案", "设备空着" in texts([R(dev="")]))
check("FR0 HSC 号越界", codes([R(hsc="HSC9")]) == ["FR0"])
check("FR0 HSC 号文案带原文", "「HSC9」" in texts([R(hsc="HSC9")]))
check("FR0 窗口不是三档", codes([R(win="20ms")]) == ["FR0"])
check("FR0 窗口文案列三档",
      "10ms / 100ms / 1s" in texts([R(win="20ms")]))
check("FR0 模式不是数字", codes([R(mode="三")]) == ["FR0"])
check("FR0 中断认不出", codes([R(intr="随便配的")]) == ["FR0"])
check("FR0 频率不是正数", codes([R(freq="很快")]) == ["FR0"])
check("FR0 频率文案带原文", "「很快」" in texts([R(freq="很快")]))
check("FR0 一次报多条", len(codes([R(dev="", win="20ms", mode="三")])) == 3)

check("FR1 10ms 配 80 Hz", codes([R(freq="80")]) == ["FR1"])
check("FR1 1s 配 0.5 Hz", codes([R(win="1s", freq="0.5")]) == ["FR1"])
check("FR1 引 10ms 分辨率 100 Hz",
      "分辨率是 100 Hz" in texts([R(freq="80")]))
check("FR1 说多半读到 0 Hz", "多半读到 0 Hz" in texts([R(freq="80")]))
check("FR1 边界 99 Hz 仍报", codes([R(freq="99")]) == ["FR1"])
check("100ms 配 9.9 Hz 报 FR1", codes([R(win="100ms", freq="9.9")]) == ["FR1"])
check("100ms 配 10.1 Hz 不报", codes([R(win="100ms", freq="10.1")]) == [])

check("FR2 HSC1 模式 3", codes([R(hsc="HSC1", win="100ms", mode="3", freq="25")])
      == ["FR2"])
check("FR2 文案说只有 0",
      "频率模式只有 0" in texts([R(hsc="HSC1", win="100ms", mode="3", freq="25")]))
check("FR2 HSC3 模式 9", codes([R(hsc="HSC3", win="1s", mode="9", freq="5")]) == ["FR2"])
check("FR2 HSC1 模式 0 不报",
      codes([R(hsc="HSC1", win="100ms", mode="0", freq="25")]) == [])
check("FR2 HSC0 模式 3 不报", codes([R(mode="3")]) == [])
check("FR2 HSC5 模式 6 不报", codes([R(hsc="HSC5", win="100ms", mode="6", freq="20")]) == [])

check("FR3 计数到预置值", codes([R(win="100ms", intr="计数到预置值", freq="25")])
      == ["FR3"])
check("FR3 文案说这一类不会来", "这一类不会来" in
      texts([R(win="100ms", intr="计数到预置值", freq="25")]))
check("FR3 外部复位", codes([R(win="100ms", intr="外部复位", freq="25")]) == ["FR3"])
check("FR3 方向更改不报", codes([R(win="100ms", freq="25")]) == [])

check("FR4 10ms 配 100 Hz", codes([R(freq="100")]) == ["FR4"])
check("FR4 是 WARN",
      hf.SEVERITY[run([R(freq="100")])[1][0]["code"]] == "WARN")
check("FR4 100ms 配 10 Hz", codes([R(win="100ms", freq="10")]) == ["FR4"])
check("FR4 1s 配 1 Hz", codes([R(win="1s", freq="1")]) == ["FR4"])
check("FR4 文案说「大于」不是「大于等于」",
      "「大于」不是「大于等于」" in texts([R(freq="100")]))
check("FR4 说抖动一格就是 0 或两倍",
      "0 或两倍" in texts([R(freq="100")]))
check("FR4 100.1 Hz 就不报了", codes([R(freq="100.1")]) == [])

check("FR5 结论写正常却有 FR1", codes([R(freq="80", verdict="正常")])
      == ["FR1", "FR5"])
check("FR5 文案说结论写正常", "结论写「正常」" in texts([R(freq="80", verdict="正常")]))
check("FR5 结论写有问题不叠", codes([R(freq="80", verdict="有问题")]) == ["FR1"])
check("FR5 干净行写正常不报", codes([R(verdict="正常")]) == [])

# ---------------------------------------------------------------- 7 组合
print("== 7 组合 ==")
check("FR2+FR3+FR5 可叠",
      codes([R(hsc="HSC1", win="100ms", mode="3", intr="外部复位",
               freq="25", verdict="正常")]) == ["FR2", "FR3", "FR5"])
check("窄号配模式 0 只报 FR1",
      codes([R(hsc="HSC1", win="10ms", mode="0", freq="5")]) == ["FR1"])
check("FR0 命中后不再往下判",
      codes([R(win="20ms", mode="9", freq="80", verdict="正常")]) == ["FR0"])
check("FR0 不叠 FR5", "FR5" not in codes([R(win="20ms", verdict="正常")]))
check("同一行码号从小到大",
      codes([R(hsc="HSC1", win="100ms", mode="3", intr="外部复位",
               freq="25", verdict="正常")]) == ["FR2", "FR3", "FR5"])
check("两行各报各的", len(codes([R(freq="80"), R(hsc="HSC1", mode="3")])) == 2)
check("FR4 与 FR2 可叠",
      codes([R(hsc="HSC1", win="100ms", mode="3", freq="10")]) == ["FR4", "FR2"])

# ---------------------------------------------------------------- 8 判不了与不误伤
print("== 8 判不了与不误伤 ==")
check("计数类型进盲区", len(blinds([R(kind="计数")])) == 1)
check("计数类型文案指 hsc-check", "hsc-check.md" in blinds([R(kind="计数")])[0])
check("计数类型不报码", codes([R(kind="计数")]) == [])
check("HSC6 进盲区", len(blinds([R(hsc="HSC6")])) == 1)
check("HSC6 文案说 V3.0 起 8 路", "V3.0" in blinds([R(hsc="HSC6")])[0])
check("HSC7 进盲区", len(blinds([R(hsc="HSC7")])) == 1)
check("HSC6 不报码", codes([R(hsc="HSC6")]) == [])
check("类型空着按频率判", codes([R(kind="")]) == [])
check("干净表退 0", check_file([R(), R(win="100ms", freq="25")])[0] == 0)
check("有问题退 1", check_file([R(freq="80")])[0] == 1)
check("只有 WARN 也退 1", check_file([R(freq="100")])[0] == 1)
check("只有盲区退 2", check_file([R(kind="计数")])[0] == 2)
check("问题与盲区都有退 1", check_file([R(freq="80"), R(kind="计数")])[0] == 1)
check("文件不存在退 3", run_main(["check", str(TMP / "nope.csv")])[0] == 3)
check("传目录退 3", run_main(["check", str(TMP)])[0] == 3)
check("传目录文案说不是目录",
      "不是目录" in run_main(["check", str(TMP)])[1])
check("空文件退 2", run_main(["check", str(write(""))])[0] == 2)
check("只有表头退 2", run_main(["check", str(write(HEAD + "\n"))])[0] == 2)
check("读不出来的编码进盲区",
      len(hf.run_check(write_raw(b"\xff\xfe\xff\xfe"))[2]) == 1)
check("读不出来的编码说不是 UTF-8 也不是 GBK",
      "GBK" in hf.run_check(write_raw(b"\xff\xfe\xff\xfe"))[2][0])
rc, out = check_file([R()], head="设备,窗口\n1号机,10ms\n")
check("缺列不崩，缺的那列按认不出报 FR0", rc == 1 and "只有 0~7" in out, out)
check("缺列不喷 Traceback", "Traceback" not in out)
check("不给子命令退 3", run_main([])[0] == 3)
check("参数打错真跑退 3", cli("check", "--nope")[0] == 3)
check("参数打错不喷 Traceback", "Traceback" not in cli("check", "--nope")[1])
check("子命令打错真跑退 3", cli("nope")[0] == 3)

# ---------------------------------------------------------------- 9 输出与 demo
print("== 9 输出与 demo ==")
rc, out = check_file([R(), R(freq="80")])
check("汇总行有行数", "核对 2 行" in out)
check("汇总行分频率与其它", "频率 2 行" in out and "计数或其它 0 行" in out)
check("汇总行有问题数", "问题 1 条" in out)
rc, out = check_file([R(kind="计数")])
check("汇总行报判不了数", "判不了 1 条" in out)
check("汇总行说不是通过", "不是通过" in out)
check("渲染干净表说没发现问题", "没发现问题" in rendered([R()]))
check("渲染 ERROR 排在 WARN 前",
      rendered([R(freq="100"), R(freq="80")]).index("FR1")
      < rendered([R(freq="100"), R(freq="80")]).index("FR4"))
check("gbk 也能读", check_file([R()], enc="gbk")[0] == 0)

p = write(csv_of([R(freq="80")]))
rc, out = run_main(["check", str(p), "--json"])
d = json.loads(out)
check("--json 有 findings", len(d["findings"]) == 1)
check("--json 有 stats", d["stats"]["rows"] == 1 and d["stats"]["freq"] == 1)
check("--json 有 blind", d["blind"] == [])
rc, out = run_main(["map"])
check("map 退 0", rc == 0)
check("map 有三档窗口", all(w in out for w in ("10 ms", "100 ms", "1 s")))
check("map 有官方建议频率", "理论频率应大于 100 Hz" in out)
check("map 有六个号", all(f"HSC{i}" in out for i in range(6)))
check("map 说 HSC6/7 是 V3.0 起", "HSC6 / HSC7" in out)
check("map 有六条码", all(c in out for c in hf.CHECK_CODES))
rc, out = run_main(["paths"])
check("paths 退 0", rc == 0)
check("paths 五步", all(k in out for k in ("①", "②", "③", "④", "⑤")))
check("paths 指回 hsc-check 的 C6/C11", "C6" in out and "C11" in out)

rc, out = run_main(["calc", "--freq", "250"])
check("calc 250 Hz 建议 10 ms", "建议窗口：10 ms" in out)
check("calc 说读数只按分辨率跳", "整数倍" in out)
rc, out = run_main(["calc", "--freq", "50"])
check("calc 50 Hz 建议 100 ms", "建议窗口：100 ms" in out)
rc, out = run_main(["calc", "--freq", "100"])
check("calc 100 Hz 不给 10 ms（卡线不算够）", "建议窗口：100 ms" in out)
check("calc 100 Hz 说 10 ms 读数会跳", "不够（读数会跳）" in out)
rc, out = run_main(["calc", "--freq", "101"])
check("calc 101 Hz 才给 10 ms", "建议窗口：10 ms" in out)
rc, out = run_main(["calc", "--freq", "0.5"])
check("calc 0.5 Hz 三档都不够", "三档都不够" in out)
check("calc 三档都不够指路 acq-reconcile", "acq-reconcile.md" in out)
rc, out = run_main(["calc", "--window", "10ms"])
check("calc 窗口 10ms 分辨率 100 Hz", "分辨率 100 Hz" in out)
check("calc 窗口 10ms 更新率 10 ms", "每 10 ms 出一个新值" in out)
rc, out = run_main(["calc", "--freq", "80", "--window", "10ms"])
check("calc 80 配 10ms 判不够", "判：不够" in out)
check("calc 80 配 10ms 指路 100 ms", "改到 100 ms" in out)
rc, out = run_main(["calc", "--freq", "100", "--window", "10ms"])
check("calc 100 配 10ms 判卡线", "正好卡在线上（FR4）" in out)
rc, out = run_main(["calc", "--freq", "250", "--window", "10ms"])
check("calc 250 配 10ms 判够", "判：够" in out)
check("calc 250 配 10ms 说余量 2.5 倍", "2.50 倍" in out)
rc, out = run_main(["calc"])
check("calc 不给参数退 0", rc == 0)
check("calc 不给参数说怎么用", "要么给 --freq" in out)
check("calc 频率认不出退 3", run_main(["calc", "--freq", "很快"])[0] == 3)
check("calc 窗口认不出退 3", run_main(["calc", "--window", "20ms"])[0] == 3)
rc, out = run_main(["calc", "--selfcheck"])
check("selfcheck 八组全对", "自校验 8 / 8" in out, out)
check("selfcheck 无 FAIL", "FAIL" not in out)

rc, out = run_main(["demo"])
check("demo 退 0", rc == 0)
p = write(out)
stats, f, b = hf.run_check(p)
for x in f:
    SEEN.add(x["code"])
check("demo 十五行", stats["rows"] == 15, str(stats["rows"]))
check("demo 九个问题", len(f) == 9, str(len(f)))
check("demo 两处判不了", len(b) == 2, str(len(b)))
check("demo 六码全覆盖", {x["code"] for x in f} == set(hf.CHECK_CODES),
      str(sorted({x["code"] for x in f})))
check("demo 只有 FR4 是 WARN",
      {x["code"] for x in f if hf.SEVERITY[x["code"]] == "WARN"} == {"FR4"})
check("demo 频率 14 行", stats["freq"] == 14, str(stats["freq"]))
check("demo 计数或其它 1 行", stats["other"] == 1, str(stats["other"]))
check("demo 能自己读回退 1", run_main(["check", str(p)])[0] == 1)
check("demo 读回的渲染与 run_check 一致",
      "问题 9 条" in run_main(["check", str(p)])[1])

# 文档与编码
check("参考页引官方「理论频率应大于 100 Hz」", "理论频率应大于 100 Hz" in DOC)
check("参考页引官方「理论频率应大于 10 Hz」", "理论频率应大于 10 Hz" in DOC)
check("参考页引官方读 0 Hz 原话",
      "如果在时间间隔内未对任何脉冲进行计数，则模块的频率值为0Hz" in DOC)
check("参考页引官方型号矩阵",
      "HSC0、HSC2、HSC4 和 HSC5 支持四种频率测量模式" in DOC)
check("参考页引官方 HSC1/HSC3 只有 0",
      "HSC1 和 HSC3 仅支持一种频率测量模式" in DOC)
check("参考页引官方方向中断原话",
      "频率模式只提供方向输入更改后的中断" in DOC)
check("参考页引官方滤波原话",
      "组态完成后需要根据检测的最大频率修改系统块中 i 点的滤波时间" in DOC)
check("参考页引官方 SM0.1 调用", "SM0.1" in DOC)
check("参考页有六条码表", all(f"`{c}`" in DOC for c in hf.CHECK_CODES))
check("参考页有「不判什么」", "不判什么" in DOC)
check("参考页写明频率值地址不猜", "频率值存在哪个地址" in DOC)
check("参考页有来源节", "## 来源" in DOC)
check("参考页标明 1 s 是推断", "推断" in DOC)
check("参考页 CRLF", DOCB.count(b"\r\n") > 100
      and DOCB.count(b"\n") == DOCB.count(b"\r\n"))
check("脚本纯 LF", SRCB.count(b"\r\n") == 0)
check("脚本不写盘", "write_text" not in SRC and "write_bytes" not in SRC)
check("脚本不联网", "socket" not in SRC and "urllib" not in SRC
      and "requests" not in SRC)
check("脚本声明退出码四档", "退出码：0 查了且干净" in SRC)
check("脚本带 v5.115.0 的尾部兜底", "except SystemExit as _exc" in SRC)

check("六条码都被测到过", set(hf.CHECK_CODES) <= SEEN,
      str(sorted(set(hf.CHECK_CODES) - SEEN)))

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
