#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_dio_cfg_check.py —— 数字量 I/O 组态核对回归（纯离线）。

钉九类事：

1. **官方硬数字**：默认滤波 6.4 ms、扩展设置 0.2~12.8 ms（或 μs）各七档、
   限定设置只有 6.4/12.8/不过滤。
2. **扩展设置的输入点范围**：V2 前 14 个（I0.0-I0.7 + I1.0-I1.5）、V3 前 16 个、
   SR20 全部；`I1.6` 在 V2 上必须判 D2，在 V3 上不判。
3. **脉冲捕捉点数逐型号**：V2 的 ST20 是 12（14），ST30/40/60 是 14（16）；
   V3 的 ST40/ST60 是 16（20）；V3 的 ST20/ST30 官方没写 → 只报盲区不猜。
4. **脉宽 < 滤波 = 一定抓不到**（D5），开不开脉冲捕捉都一样——
   这是官方「脉冲捕捉在滤波之后动作」的直接推论，也是本工具最核心的一条。
5. **STOP 输出二选一**：勾冻结又填替换值报 D10；要「保持」却没勾冻结报 D11；
   都没设按默认 OFF 报 D12。
6. **浮点档位容差**：`6400us` 与 `6.4e-3` 在浮点上不相等，必须靠容差判等，
   否则合法行会被误判成「不在档位上」。
7. **频率预算**：`1/(2×滤波)` 与 hsc_check.py 同一个公式，100 kHz 配 6.4 ms 报 D9。
8. **demo 覆盖 D0-D12 全部代码**（v5.36.0 的教训：demo 覆盖不全是缺陷）。
9. **干净表退 0**：永远成立的边界说明不算盲区（第九次钉这条）。

跑法：python tests/test_dio_cfg_check.py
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
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import dio_cfg_check as dc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "dio-cfg.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "dio_cfg_check.py").read_text(encoding="utf-8")

COLS = ["型号", "固件", "点", "用途", "滤波时间", "脉冲捕捉",
        "最短脉宽", "目标频率", "STOP冻结", "替换值", "停机要求"]
HEADER = ",".join(COLS)
KEY = {"model": "型号", "fw": "固件", "point": "点", "role": "用途",
       "filter": "滤波时间", "pc": "脉冲捕捉", "pulse": "最短脉宽",
       "hz": "目标频率", "hold": "STOP冻结", "val": "替换值", "req": "停机要求"}


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def codes(findings: list[dict]) -> set[str]:
    SEEN.update(f["code"] for f in findings)
    return {f["code"] for f in findings}


def msgs(findings: list[dict], code: str) -> str:
    """把 msg 与 action 拼起来查——结论在 msg、怎么改在 action，
    只查 msg 会漏掉一半文案。"""
    return " / ".join(f["msg"] + " " + (f.get("action") or "")
                      for f in findings if f["code"] == code)


def line(**kw) -> str:
    vals = {c: "" for c in COLS}
    for k, v in kw.items():
        vals[KEY[k]] = str(v)
    return ",".join(vals[c] for c in COLS)


def load(tmp: Path, *rows: str, model: str | None = None, fw: str | None = None):
    p = tmp / "t.csv"
    p.write_text(HEADER + "\n" + "\n".join(rows) + "\n", encoding="utf-8-sig")
    data, err = dc.load_rows(p, model, fw)
    assert not err, err
    return data


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = dc.main(argv)
    return rc, buf.getvalue()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="diotest_"))

    # ---- 1. 时间解析 -------------------------------------------------- #
    print("== 1. 时间解析 ==")
    check("6.4ms → 0.0064 s", abs(dc.parse_time("6.4ms")[0] - 0.0064) < 1e-15)
    check("6.4 ms 带空格也认", abs(dc.parse_time("6.4 ms")[0] - 0.0064) < 1e-15)
    check("12.8us → 1.28e-5 s", abs(dc.parse_time("12.8us")[0] - 1.28e-5) < 1e-15)
    check("μs 这个字符也认", abs(dc.parse_time("12.8μs")[0] - 1.28e-5) < 1e-15)
    check("微秒汉字也认", abs(dc.parse_time("400微秒")[0] - 4e-4) < 1e-15)
    check("不带单位按 ms", abs(dc.parse_time("6.4")[0] - 0.0064) < 1e-15)
    check("不过滤 → 0.0", dc.parse_time("不过滤")[0] == 0.0)
    check("无 → 0.0", dc.parse_time("无")[0] == 0.0)
    check("空串 → None", dc.parse_time("")[0] is None)
    check("乱写 → None", dc.parse_time("很快")[0] is None)
    check("单位标记 us 正确", dc.parse_time("400us")[1] == "us")
    check("单位标记 ms 正确", dc.parse_time("6.4ms")[1] == "ms")

    # ---- 2. 点地址解析 ------------------------------------------------ #
    print("== 2. 点地址解析 ==")
    check("I0.0 → ('I', 0)", dc.parse_point("I0.0") == ("I", 0))
    check("I0.7 → ('I', 7)", dc.parse_point("I0.7") == ("I", 7))
    check("I1.0 → ('I', 8)", dc.parse_point("I1.0") == ("I", 8))
    check("I1.6 → ('I', 14)（V2 的分界线）", dc.parse_point("I1.6") == ("I", 14))
    check("I1.7 → ('I', 15)（V3 的分界线）", dc.parse_point("I1.7") == ("I", 15))
    check("Q0.1 → ('Q', 1)", dc.parse_point("Q0.1") == ("Q", 1))
    check("小写 i0.3 也认", dc.parse_point("i0.3") == ("I", 3))
    check("中间带空格也认", dc.parse_point("I 0 . 3") == ("I", 3))
    check("全角点号也认", dc.parse_point("I0．3") == ("I", 3))
    check("I9.9 认不出（位号只有 0-7）", dc.parse_point("I9.9") is None)
    check("M0.0 认不出", dc.parse_point("M0.0") is None)
    check("空串认不出", dc.parse_point("") is None)

    # ---- 3. 其它归一化 ------------------------------------------------ #
    print("== 3. 其它归一化 ==")
    for t in ("是", "Y", "1", "true", "√", "勾选"):
        check(f"布尔 {t!r} → True", dc.norm_bool(t) is True)
    for t in ("否", "N", "0", "false", "×"):
        check(f"布尔 {t!r} → False", dc.norm_bool(t) is False)
    check("布尔空 → None", dc.norm_bool("") is None)
    check("型号 ST60 认得出", dc.norm_model("CPU ST60") == "ST60")
    check("型号 SR20 认得出", dc.norm_model("sr20") == "SR20")
    check("型号乱写 → None", dc.norm_model("S7-1200") is None)
    check("固件 V2", dc.norm_fw("V2") == "V2")
    check("固件 V3.3 归到 V3", dc.norm_fw("V3.3") == "V3")
    check("固件空 → None", dc.norm_fw("") is None)
    check("fmt 0.0064 → '6.4 ms'", dc.fmt_time(0.0064) == "6.4 ms")
    check("fmt 1.28e-5 → '12.8 μs'", dc.fmt_time(1.28e-5) == "12.8 μs")
    check("fmt 0 → '不过滤'", dc.fmt_time(0.0) == "不过滤")
    check("fmt None → '—'", dc.fmt_time(None) == "—")

    # ---- 4. 频率公式与档位容差 ---------------------------------------- #
    print("== 4. 频率公式与档位容差 ==")
    check("6.4 ms → 78.125 Hz", abs(dc.hz_from_filter(0.0064) - 78.125) < 1e-9)
    check("0.2 ms → 2500 Hz", abs(dc.hz_from_filter(2e-4) - 2500) < 1e-9)
    check("不过滤 → None", dc.hz_from_filter(0.0) is None)
    check("12.8 μs → 39062.5 Hz", abs(dc.hz_from_filter(1.28e-5) - 39062.5) < 1e-6)
    # 浮点陷阱：6400*1e-6 与 6.4e-3 在 Python 里并不相等
    check("确认浮点陷阱真实存在：6400*1e-6 != 6.4e-3",
          6400 * 1e-6 != 6.4e-3)
    check("容差匹配让 6400us 落进 ms 七档",
          dc.in_tiers(6400 * 1e-6, dc.MS_TIERS_S))
    check("容差匹配让 200us 落进 ms 七档（0.2 ms）",
          dc.in_tiers(200 * 1e-6, dc.MS_TIERS_S))
    check("容差匹配让 3.2us 落进 μs 七档",
          dc.in_tiers(3.2 * 1e-6, dc.US_TIERS_S))
    check("3.2us 用 3200ns 写法也认（另一种浮点路径）",
          dc.in_tiers(3200 * 1e-9, dc.US_TIERS_S))
    check("0.5 ms 不在任何档位上", not dc.in_tiers(5e-4, dc.MS_TIERS_S)
          and not dc.in_tiers(5e-4, dc.US_TIERS_S))
    check("ms 七档首尾是 0.2 与 12.8",
          abs(dc.MS_TIERS_S[0] - 2e-4) < 1e-15 and abs(dc.MS_TIERS_S[-1] - 0.0128) < 1e-15)
    check("ms 七档正好 7 个", len(dc.MS_TIERS_S) == 7)
    check("μs 七档正好 7 个", len(dc.US_TIERS_S) == 7)
    check("默认滤波是 6.4 ms", dc.DEFAULT_FILTER_S == 6.4e-3)
    check("限定设置只有三项", len(dc.LIMITED_SET_S) == 3)
    check("限定设置含 6.4ms/12.8ms/不过滤",
          dc.in_tiers(6.4e-3, dc.LIMITED_SET_S) and dc.in_tiers(0.0128, dc.LIMITED_SET_S)
          and dc.in_tiers(0.0, dc.LIMITED_SET_S))
    check("0.2ms 不在限定设置里", not dc.in_tiers(2e-4, dc.LIMITED_SET_S))

    # ---- 5. 脉冲捕捉点数表 -------------------------------------------- #
    print("== 5. 脉冲捕捉点数表 ==")
    check("V2 ST20 是 12/14", dc.PULSE_CATCH[("V2", "ST20")] == (12, 14))
    check("V2 SR20 是 12/14", dc.PULSE_CATCH[("V2", "SR20")] == (12, 14))
    check("V2 ST30 是 14/16", dc.PULSE_CATCH[("V2", "ST30")] == (14, 16))
    check("V2 ST60 是 14/16", dc.PULSE_CATCH[("V2", "ST60")] == (14, 16))
    check("V3 ST40 是 16/20", dc.PULSE_CATCH[("V3", "ST40")] == (16, 20))
    check("V3 ST60 是 16/20", dc.PULSE_CATCH[("V3", "ST60")] == (16, 20))
    check("V3 ST20 不在表里（官方没写）", ("V3", "ST20") not in dc.PULSE_CATCH)
    check("V3 ST30 不在表里（官方没写）", ("V3", "ST30") not in dc.PULSE_CATCH)
    check("V2 扩展点数 14", dc.EXT_LIMIT["V2"] == 14)
    check("V3 扩展点数 16", dc.EXT_LIMIT["V3"] == 16)
    check("SR20 在全部扩展名单里", "SR20" in dc.ALL_EXT_MODELS)

    # ---- 6. D0 认不出 -------------------------------------------------- #
    print("== 6. D0 认不出 ==")
    rows = load(tmp, line(model="ST60", fw="V2", point="I9.9", filter="6.4ms"))
    f, b = dc.check(rows, None)
    check("D0 点地址认不出", "D0" in codes(f))
    check("D0 文案提到「字节.位」", "字节" in msgs(f, "D0"))

    rows = load(tmp, line(model="ST60", fw="V2", point="I0.0", filter="6.4ms", pulse="abc"))
    f, b = dc.check(rows, None)
    check("D0 脉宽认不出", "D0" in codes(f))

    rows = load(tmp, line(model="ST60", fw="V2", point="I0.0", filter="6.4ms",
                          hold="是", val="1"))
    f, b = dc.check(rows, None)
    check("D0 输入点上填了 STOP 字段", "D0" in codes(f))
    check("D0 该文案是 WARN 不是 ERROR",
          any(x["code"] == "D0" and x["severity"] == "WARN" for x in f))

    # ---- 7. D1 超出区间 ------------------------------------------------ #
    print("== 7. D1 超出区间 ==")
    rows = load(tmp, line(model="ST60", fw="V2", point="I0.0", filter="20ms"))
    f, b = dc.check(rows, None)
    check("D1 20ms 超上限", "D1" in codes(f))
    rows = load(tmp, line(model="ST60", fw="V2", point="I0.0", filter="0.1ms"))
    f, b = dc.check(rows, None)
    check("D1 0.1ms 低于下限且不在 μs 区间", "D1" in codes(f))
    rows = load(tmp, line(model="ST60", fw="V2", point="I0.0", filter="12.8ms"))
    f, b = dc.check(rows, None)
    check("12.8ms 是合法边界，不报 D1", "D1" not in codes(f))
    rows = load(tmp, line(model="ST60", fw="V2", point="I0.0", filter="0.2ms"))
    f, b = dc.check(rows, None)
    check("0.2ms 是合法边界，不报 D1", "D1" not in codes(f))

    # ---- 8. D2 限定设置 ------------------------------------------------ #
    print("== 8. D2 限定设置 ==")
    rows = load(tmp, line(model="ST60", fw="V2", point="I1.6", filter="0.2ms"))
    f, b = dc.check(rows, None)
    check("D2 V2 的 I1.6 填扩展档位", "D2" in codes(f))
    check("D2 文案点出前 14 个", "前 14" in msgs(f, "D2"))
    rows = load(tmp, line(model="ST60", fw="V2", point="I1.7", filter="3.2ms"))
    f, b = dc.check(rows, None)
    check("D2 V2 的 I1.7 也超范围", "D2" in codes(f))
    rows = load(tmp, line(model="ST60", fw="V2", point="I1.6", filter="12.8ms"))
    f, b = dc.check(rows, None)
    check("12.8ms 属限定设置，I1.6 不报 D2", "D2" not in codes(f))
    rows = load(tmp, line(model="ST60", fw="V2", point="I1.6", filter="6.4ms"))
    f, b = dc.check(rows, None)
    check("6.4ms 属限定设置，I1.6 不报 D2", "D2" not in codes(f))
    rows = load(tmp, line(model="ST60", fw="V2", point="I1.6", filter="不过滤"))
    f, b = dc.check(rows, None)
    check("不过滤属限定设置，I1.6 不报 D2", "D2" not in codes(f))
    rows = load(tmp, line(model="ST60", fw="V3", point="I1.6", filter="0.2ms"))
    f, b = dc.check(rows, None)
    check("V3 的 I1.6 在前 16 点内，不报 D2", "D2" not in codes(f))
    rows = load(tmp, line(model="ST60", fw="V3", point="I1.7", filter="0.2ms"))
    f, b = dc.check(rows, None)
    check("V3 的 I1.7 也在前 16 点内，不报 D2", "D2" not in codes(f))
    rows = load(tmp, line(model="ST60", fw="V3", point="I2.0", filter="0.2ms"))
    f, b = dc.check(rows, None)
    check("D2 V3 的 I2.0 超 16 点", "D2" in codes(f))
    rows = load(tmp, line(model="SR20", fw="V2", point="I1.3", filter="0.2ms"))
    f, b = dc.check(rows, None)
    check("SR20 全部支持扩展，不报 D2", "D2" not in codes(f))

    # ---- 9. D3 不在档位上 ---------------------------------------------- #
    print("== 9. D3 不在档位上 ==")
    rows = load(tmp, line(model="ST60", fw="V2", point="I0.5", filter="0.5ms"))
    f, b = dc.check(rows, None)
    check("D3 0.5ms 不在七档上", "D3" in codes(f))
    check("D3 是 WARN 不是 ERROR",
          any(x["code"] == "D3" and x["severity"] == "WARN" for x in f))
    check("D3 依据标 inferred",
          any(x["code"] == "D3" and x["basis"] == "inferred" for x in f))
    rows = load(tmp, line(model="ST60", fw="V2", point="I0.5", filter="0.8ms"))
    f, b = dc.check(rows, None)
    check("0.8ms 在档位上，不报 D3", "D3" not in codes(f))
    rows = load(tmp, line(model="ST60", fw="V2", point="I0.5", filter="6400us"))
    f, b = dc.check(rows, None)
    check("6400us 等价 6.4ms，不报 D3（容差生效）", "D3" not in codes(f))

    # ---- 10. D5 / D6 / D7 脉宽 ----------------------------------------- #
    print("== 10. D5 / D6 / D7 脉宽 ==")
    rows = load(tmp, line(model="ST60", fw="V2", point="I0.2", filter="12.8ms",
                          pc="是", pulse="2ms"))
    f, b = dc.check(rows, 0.010)
    check("D5 脉宽 2ms < 滤波 12.8ms", "D5" in codes(f))
    check("D5 文案点出「开不开脉冲捕捉都一样」",
          "开不开脉冲捕捉都一样" in msgs(f, "D5"))
    check("D5 是 ERROR",
          any(x["code"] == "D5" and x["severity"] == "ERROR" for x in f))
    rows = load(tmp, line(model="ST60", fw="V2", point="I0.2", filter="0.2ms",
                          pc="是", pulse="0.3ms"))
    f, b = dc.check(rows, 0.010)
    check("D6 脉宽只有滤波 1.5 倍", "D6" in codes(f))
    check("D6 不报 D5（0.3 > 0.2）", "D5" not in codes(f))
    rows = load(tmp, line(model="ST60", fw="V2", point="I0.2", filter="0.2ms",
                          pc="是", pulse="0.4ms"))
    f, b = dc.check(rows, 0.010)
    check("脉宽正好 2 倍，不报 D6", "D6" not in codes(f))
    rows = load(tmp, line(model="ST60", fw="V2", point="I0.4", filter="0.2ms",
                          pc="否", pulse="1ms"))
    f, b = dc.check(rows, 0.010)
    check("D7 脉宽 1ms 短于扫描 10ms 且没开捕捉", "D7" in codes(f))
    check("D7 文案提到脉冲捕捉",
          "脉冲捕捉" in msgs(f, "D7"))
    rows = load(tmp, line(model="ST60", fw="V2", point="I0.4", filter="0.2ms",
                          pc="否", pulse="1ms"))
    f, b = dc.check(rows, 0.001)
    check("扫描 1ms 时脉宽不短于周期，不报 D7", "D7" not in codes(f))
    rows = load(tmp, line(model="ST60", fw="V2", point="I0.4", filter="0.2ms",
                          pc="否", pulse="1ms"))
    f, b = dc.check(rows, None)
    check("没给扫描周期 → D7 进盲区",
          any("D7" in x for x in b))
    rows = load(tmp, line(model="ST60", fw="V2", point="I0.4", filter="0.2ms",
                          pc="是", pulse="1ms"))
    f, b = dc.check(rows, 0.010)
    check("开了脉冲捕捉就不报 D7", "D7" not in codes(f))

    # ---- 11. D8 默认值 -------------------------------------------------- #
    print("== 11. D8 默认值 ==")
    rows = load(tmp, line(model="ST60", fw="V2", point="I3.0", pc="否", pulse="20ms"))
    f, b = dc.check(rows, 0.010)
    check("D8 没填滤波但给了脉宽", "D8" in codes(f))
    check("D8 文案写出默认 6.4 ms", "6.4 ms" in msgs(f, "D8"))
    check("D8 是 INFO",
          any(x["code"] == "D8" and x["severity"] == "INFO" for x in f))
    check("默认 6.4ms 下 20ms 脉宽能过，不报 D5", "D5" not in codes(f))
    rows = load(tmp, line(model="ST60", fw="V2", point="I3.0", pc="否"))
    f, b = dc.check(rows, None)
    check("既没滤波也没脉宽 → 不报 D8（省噪声）", "D8" not in codes(f))

    # ---- 12. D9 高速计数频率 ------------------------------------------- #
    print("== 12. D9 高速计数频率 ==")
    rows = load(tmp, line(model="ST60", fw="V2", point="I0.0", role="高速计数",
                          filter="6.4ms", hz="100000"))
    f, b = dc.check(rows, None)
    check("D9 100kHz 配 6.4ms", "D9" in codes(f))
    check("D9 算出 78.125 Hz", "78.125" in msgs(f, "D9"))
    check("D9 建议滤波 5 μs", "5 μs" in msgs(f, "D9"))
    rows = load(tmp, line(model="ST60", fw="V2", point="I0.0", role="高速计数",
                          filter="0.2ms", hz="1000"))
    f, b = dc.check(rows, None)
    check("0.2ms 对应 2500Hz，跑 1000Hz 够用", "D9" not in codes(f))
    rows = load(tmp, line(model="ST60", fw="V2", point="I0.0", role="编码器",
                          filter="12.8us", hz="20000"))
    f, b = dc.check(rows, None)
    check("编码器也认成高速计数用途", "D9" not in codes(f))
    rows = load(tmp, line(model="ST60", fw="V2", point="I0.0", role="高速计数",
                          filter="6.4ms"))
    f, b = dc.check(rows, None)
    check("没给目标频率 → D9 进盲区", any("D9" in x for x in b))

    # ---- 13. D4 脉冲捕捉点数 -------------------------------------------- #
    print("== 13. D4 脉冲捕捉点数 ==")
    rows15 = [line(model="ST60", fw="V2", point=f"I{i // 8}.{i % 8}",
                   filter="12.8ms", pc="是", pulse="100ms") for i in range(15)]
    rows = load(tmp, *rows15)
    f, b = dc.check(rows, 0.010)
    check("D4 15 个点超过本体 14", "D4" in codes(f))
    check("D4 该情形是 WARN",
          any(x["code"] == "D4" and x["severity"] == "WARN" for x in f))
    check("D4 文案提到 SB DT04", "SB DT04" in msgs(f, "D4"))
    rows17 = [line(model="ST60", fw="V2", point=f"I{i // 8}.{i % 8}",
                   filter="12.8ms", pc="是", pulse="100ms") for i in range(17)]
    rows = load(tmp, *rows17)
    f, b = dc.check(rows, 0.010)
    check("D4 17 个点超过 SB 后的 16", "D4" in codes(f))
    check("D4 该情形是 ERROR",
          any(x["code"] == "D4" and x["severity"] == "ERROR" for x in f))
    rows12 = [line(model="ST20", fw="V2", point=f"I{i // 8}.{i % 8}",
                   filter="12.8ms", pc="是", pulse="100ms") for i in range(12)]
    rows = load(tmp, *rows12)
    f, b = dc.check(rows, 0.010)
    check("D4 12 个点正好等于 ST20 上限，不报", "D4" not in codes(f))
    rows13 = [line(model="ST20", fw="V2", point=f"I{i // 8}.{i % 8}",
                   filter="12.8ms", pc="是", pulse="100ms") for i in range(13)]
    rows = load(tmp, *rows13)
    f, b = dc.check(rows, 0.010)
    check("D4 ST20 13 个点超本体 12", "D4" in codes(f))
    rows = load(tmp, line(model="ST20", fw="V3", point="I0.0", pc="是", filter="12.8ms"))
    f, b = dc.check(rows, None)
    check("D4 V3 的 ST20 官方没写 → 进盲区", any("D4" in x for x in b))
    check("D4 V3 的 ST20 不瞎报", "D4" not in codes(f))
    rows = load(tmp, line(point="I0.0", pc="是", filter="12.8ms"))
    f, b = dc.check(rows, None)
    check("D4 没给型号固件 → 进盲区", any("D4" in x for x in b))

    # 型号给了却认不出：以前静默丢成 None，D4 一条都没判，报告还说「没有发现
    # 问题」并退 0——用户以为自己查过了。现在必须显式说「这个型号不在页面的
    # 型号表里」，并且退 2（盲区不是通过）。
    for _m in ("ST32", "SR24", "CR40s", "CR60"):
        rows = load(tmp, line(model=_m, fw="V3", point="I0.0", filter="6.4ms"))
        f, b = dc.check(rows, None)
        check(f"型号 {_m} 认不出 → 进盲区",
              any("官方《数字量输入》页的型号表" in x for x in b), str(b))
        check(f"型号 {_m} 的盲区里回显原样文本", any(_m in x for x in b), str(b))
        check(f"型号 {_m} 不瞎报 D4", "D4" not in codes(f))
    check("型号认不出的盲区说「别把别的型号的数套上去」",
          any("别把别的型号的数套上去" in x for x in b))
    # 八个标准型不许被这条误伤
    for _m in ("SR20", "ST20", "SR30", "ST30", "SR40", "ST40", "SR60", "ST60"):
        rows = load(tmp, line(model=_m, fw="V2", point="I0.0", filter="6.4ms"))
        f, b = dc.check(rows, None)
        check(f"型号 {_m} 不触发「型号表」盲区",
              not any("官方《数字量输入》页的型号表" in x for x in b), str(b))

    # ---- 14. D10 / D11 / D12 输出侧 ------------------------------------- #
    print("== 14. D10 / D11 / D12 输出侧 ==")
    rows = load(tmp, line(model="ST60", fw="V2", point="Q0.0", hold="是", val="1"))
    f, b = dc.check(rows, None)
    check("D10 勾冻结又填替换值", "D10" in codes(f))
    check("D10 文案点出替换值被忽略", "忽略" in msgs(f, "D10"))
    rows = load(tmp, line(model="ST60", fw="V2", point="Q0.0", hold="否", req="保持"))
    f, b = dc.check(rows, None)
    check("D11 要「保持」却没勾冻结", "D11" in codes(f))
    check("D11 文案提到气缸会掉", "掉" in msgs(f, "D11"))
    rows = load(tmp, line(model="ST60", fw="V2", point="Q0.1", hold="否"))
    f, b = dc.check(rows, None)
    check("D12 没勾冻结也没设替换值", "D12" in codes(f))
    check("D12 是 INFO",
          any(x["code"] == "D12" and x["severity"] == "INFO" for x in f))
    check("D12 文案写出默认 OFF(0)", "OFF(0)" in msgs(f, "D12"))
    rows = load(tmp, line(model="ST60", fw="V2", point="Q0.2", hold="否", val="1"))
    f, b = dc.check(rows, None)
    check("显式设了替换值就不报 D12", "D12" not in codes(f))
    rows = load(tmp, line(model="ST60", fw="V2", point="Q0.0", hold="是"))
    f, b = dc.check(rows, None)
    check("只勾冻结不填替换值，D10/D11/D12 都不报",
          not ({"D10", "D11", "D12"} & codes(f)))

    # ---- 15. 干净表与退出码 --------------------------------------------- #
    print("== 15. 干净表与退出码 ==")
    p = tmp / "clean.csv"
    p.write_text(
        HEADER + "\n"
        + line(model="ST60", fw="V2", point="I0.0", role="按钮",
               filter="0.2ms", pc="是", pulse="5ms") + "\n"
        + line(model="ST60", fw="V2", point="Q0.0", role="气缸",
               filter="0.2ms", pc="否", hold="是", req="保持") + "\n",
        encoding="utf-8-sig")
    rc, out = run(["check", str(p), "--scan", "10ms"])
    check("干净表退出码 0", rc == 0, f"rc={rc}")
    check("干净表不出现「没有发现问题」以外的问题",
          "没有发现问题" in out)
    # 注意：BOUNDARY 的标题里也有「盲区」二字，所以只能查「没查到（盲区）」
    check("干净表不出现盲区段", "没查到（盲区）" not in out)

    p2 = tmp / "blind.csv"
    p2.write_text(HEADER + "\n"
                  + line(point="I0.0", role="高速计数", filter="0.2ms") + "\n",
                  encoding="utf-8-sig")
    rc, out = run(["check", str(p2)])
    check("有盲区且无 ERROR/WARN 时退 2", rc == 2, f"rc={rc}")
    check("盲区段出现", "没查到" in out)

    rc, out = run(["check", str(tmp / "nope.csv")])
    check("文件不存在退 3", rc == 3, f"rc={rc}")

    # 型号认不出 → 退 2（不是通过），端到端钉住
    p_g2 = tmp / "g2.csv"
    p_g2.write_text(HEADER + "\n"
                    + line(model="ST32", fw="V3", point="I0.0", filter="6.4ms") + "\n",
                    encoding="utf-8-sig")
    rc, out = run(["check", str(p_g2)])
    check("型号 ST32 认不出 → 退 2", rc == 2, f"rc={rc}")
    check("型号 ST32 的盲区段出现", "没查到（盲区）" in out)
    check("型号 ST32 的盲区里回显了它", "「ST32」" in out)

    p3 = tmp / "badscan.csv"
    p3.write_text(HEADER + "\n" + line(model="ST60", fw="V2", point="I0.0") + "\n",
                  encoding="utf-8-sig")
    rc, out = run(["check", str(p3), "--scan", "abc"])
    check("扫描周期认不出退 3", rc == 3, f"rc={rc}")

    p4 = tmp / "dirty.csv"
    p4.write_text(HEADER + "\n"
                  + line(model="ST60", fw="V2", point="I0.1", filter="20ms") + "\n",
                  encoding="utf-8-sig")
    rc, out = run(["check", str(p4)])
    check("有 ERROR 时退 1", rc == 1, f"rc={rc}")

    # ---- 16. JSON ------------------------------------------------------- #
    print("== 16. JSON ==")
    rc, out = run(["check", str(p4), "--json"])
    data = json.loads(out)
    check("JSON 有 rows", "rows" in data and len(data["rows"]) == 1)
    check("JSON 有 findings", "findings" in data and data["findings"])
    check("JSON 有 blind", "blind" in data)
    check("JSON 的 finding 带 basis", "basis" in data["findings"][0])
    check("JSON 的 finding 带 confidence", "confidence" in data["findings"][0])

    # ---- 17. demo 覆盖全部代码 ------------------------------------------- #
    print("== 17. demo 覆盖全部代码 ==")
    rc, out = run(["demo"])
    check("demo 退 0", rc == 0)
    p5 = tmp / "demo.csv"
    p5.write_text(out, encoding="utf-8-sig")
    rc, out2 = run(["check", str(p5), "--scan", "10ms"])
    check("demo 表本身有 ERROR 退 1", rc == 1, f"rc={rc}")
    for c in dc.CHECK_CODES:
        check(f"demo 覆盖 {c}", c in SEEN or c in out2)

    # ---- 18. map / calc -------------------------------------------------- #
    print("== 18. map / calc ==")
    rc, out = run(["map"])
    check("map 退 0", rc == 0)
    check("map 写默认 6.4 ms", "6.4 ms" in out)
    check("map 写扩展设置七档", "七档" in out)
    check("map 写限定设置三项", "6.4 ms / 12.8 ms / 不过滤" in out)
    check("map 写 V2 前 14 个", "前 14 个" in out)
    check("map 写 V3 前 16 个", "前 16 个" in out)
    check("map 写 SR20 特例", "SR20" in out)
    check("map 写脉冲捕捉在滤波之后", "之后" in out)
    check("map 写 V3 ST20/ST30 是盲区", "盲区" in out)
    check("map 写替换值默认 OFF", "OFF(0)" in out)

    rc, out = run(["calc", "--filter", "6.4ms"])
    check("calc 滤波退 0", rc == 0)
    check("calc 给出 78.125 Hz", "78.125" in out)
    check("calc 指出 6.4ms 是默认值", "默认值" in out)
    rc, out = run(["calc", "--pulse", "2ms"])
    check("calc 脉宽给出推荐滤波 ≤ 1 ms", "1 ms" in out)
    check("calc 脉宽给出 250 Hz", "250" in out)
    rc, out = run(["calc", "--model", "ST60", "--fw", "V3"])
    check("calc 型号给出 16/20", "16" in out and "20" in out)
    rc, out = run(["calc", "--model", "ST20", "--fw", "V3"])
    check("calc V3 ST20 明确说盲区", "盲区" in out)
    rc, out = run(["calc", "--filter", "不过滤"])
    check("calc 不过滤有提示", "不过滤" in out)
    rc, out = run(["calc"])
    check("calc 无参数给用法", "用法" in out)

    # ---- 19. 文档与源码一致性 -------------------------------------------- #
    print("== 19. 文档与源码一致性 ==")
    check("文档存在", DOC.strip() != "")
    for c in dc.CHECK_CODES:
        check(f"文档写了 {c}", c in DOC)
    check("文档写默认 6.4 ms", "6.4 ms" in DOC)
    check("文档写七档", "七档" in DOC)
    check("文档写 SR20 特例", "SR20" in DOC)
    check("文档写脉冲捕捉在滤波之后", "之后" in DOC)
    check("文档有来源分级", "来源分级" in DOC)
    check("文档有盲区段", "盲区" in DOC)
    check("文档写 V3 ST20/ST30 未列", "ST20" in DOC and "ST30" in DOC)
    check("源码 docstring 列了 D0-D12",
          all(c in SRC for c in dc.CHECK_CODES))
    check("源码 docstring 写明退出码约定", "2 没查出问题但有盲区" in SRC)
    check("源码有 BOUNDARY 常量", "BOUNDARY = [" in SRC)
    check("BOUNDARY 里没有表相关的盲区",
          not any("表里没有" in x for x in dc.BOUNDARY))
    check("BOUNDARY 说明系统块离线读不到",
          any("离线读不到" in x for x in dc.BOUNDARY))
    check("源码里 D9 与 hsc_check 用同一公式",
          "1.0 / (2.0 * sec)" in SRC)

    print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
