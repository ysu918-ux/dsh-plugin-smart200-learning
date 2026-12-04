#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_profinet_map.py —— PROFINET 站身份核对与诊断归属回归（纯离线）。

钉四类事：

1. **官方 6 条命名规则逐条生效**，且**同一条名字不被两条规则重复归因**
   （大写字母归 P2、不归 P3——这是实现时真踩过的坑）。
2. **清单自身矛盾必须报**：重名、重 IP、与控制器同 IP、跨子网、超该代台数上限。
   台数上限走 `version_matrix.json`，所以顺带钉住"G2 V3.1/V3.2 为待确认"不外推。
3. **诊断归属宁缺勿滥**：只给站号/端口的条目必须落进"未归属"（退出码 2），
   不许猜；名字大小写不一致要单独点出来。
4. **文档与工具口径一致**：`references/profinet-topology.md` 列的 D1–D6
   必须与 `DIAG_RULES` 完全对应，防止改了分类忘了刷文档。

跑法：python tests/test_profinet_map.py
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

import profinet_map as pm  # noqa: E402

PASS = 0
FAIL = 0
DOC = (ROOT / "references" / "profinet-topology.md").read_text(encoding="utf-8")


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def codes(findings: list[dict]) -> set[str]:
    return {f["code"] for f in findings}


def run(argv: list[str]) -> tuple[int, str]:
    """跑 CLI，返回 (退出码, stdout)。"""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = pm.main(argv)
    return rc, buf.getvalue()


def tmpfile(tmp: Path, name: str, text: str) -> Path:
    p = tmp / name
    p.write_text(text, encoding="utf-8-sig")
    return p


def dev(name: str = "", ip: str = "", gsdml: str = "GSDML-V2.35-X",
        line: int = 2) -> dict:
    return {"line": line, "name": name, "ip": ip, "gsdml": gsdml, "topo": ""}


def main() -> int:
    # ---- 1. 命名规则：官方 6 条逐条 ---------------------------------- #
    check("P1 超长（64 字符）报错", "P1" in codes(pm.check_name("a" * 64)))
    check("P1 边界（63 字符）通过", pm.check_name("a" * 63) == [])
    check("P2 含大写报错", "P2" in codes(pm.check_name("Line1")))
    check("P2 与 P3 不重复归因（大写不落进非法字符）",
          "P3" not in codes(pm.check_name("Line1")),
          f"got {codes(pm.check_name('Line1'))}")
    check("P3 下划线报错", "P3" in codes(pm.check_name("bad_name")))
    check("P3 空格报错", "P3" in codes(pm.check_name("a b")))
    check("P4 以连字符开头报错", "P4" in codes(pm.check_name("-abc")))
    check("P4 以点结尾报错", "P4" in codes(pm.check_name("abc.")))
    check("P5 n.n.n.n 形式报错", "P5" in codes(pm.check_name("192.168.2.10")))
    check("P6 port-nnn 前缀报错", "P6" in codes(pm.check_name("port-123-dev")))
    check("P6 port-nnn-nnnnn 前缀报错", "P6" in codes(pm.check_name("port-123-45678")))
    check("P7 空名字报错", "P7" in codes(pm.check_name("")))
    check("P13 中文只提示不报错",
          [f["severity"] for f in pm.check_name("线体一-io-01")] == ["INFO"])
    check("合法名字无发现（点分+连字符+数字）", pm.check_name("a.b-c9") == [])
    check("带中文的合法名字不触发 P3",
          "P3" not in codes(pm.check_name("线体一-io-01")))

    # ---- 2. CLI 单名校验：连字符开头要能传进去 ----------------------- #
    rc, out = run(["name", "-abc"])
    check("CLI name -abc 能校验（不被当成选项）", rc == 1 and "P4" in out, out[:120])
    rc, out = run(["name", "--", "-abc"])
    check("CLI name -- -abc 同样可用", rc == 1 and "P4" in out)
    rc, out = run(["name", "line1-io-01"])
    check("CLI name 合法名退出码 0", rc == 0 and "OK" in out, out[:120])
    rc, out = run(["rules"])
    check("CLI rules 退出码 0 且列出 6 条", rc == 0 and "63 个字符" in out)

    # ---- 3. 清单一致性 ---------------------------------------------- #
    f = pm.check_devices([dev("a-1", "192.168.2.10"), dev("a-1", "192.168.2.11", line=3)])
    check("P8 设备名重复报 ERROR", any(x["code"] == "P8" and x["severity"] == "ERROR" for x in f))

    f = pm.check_devices([dev("a-1", "192.168.2.10"), dev("a-2", "192.168.2.10", line=3)])
    check("P9 IP 重复报 ERROR", any(x["code"] == "P9" for x in f))

    f = pm.check_devices([dev("a-1", "192.168.2.999")])
    check("P10 非法 IP 报 ERROR", any(x["code"] == "P10" for x in f))

    f = pm.check_devices([dev("a-1", "192.168.2.1")], controller_ip="192.168.2.1")
    check("P11 与控制器同 IP 报 ERROR", any(x["code"] == "P11" and x["severity"] == "ERROR" for x in f))

    f = pm.check_devices([dev("a-1", "10.0.0.5")], controller_ip="192.168.2.1")
    check("P12 跨子网报 WARN", any(x["code"] == "P12" and x["severity"] == "WARN" for x in f))

    f = pm.check_devices([dev("a-1", "192.168.2.5")], controller_ip="192.168.2.1")
    check("同子网不报 P12", "P12" not in codes(f))

    f = pm.check_devices([dev("a-1", "192.168.2.5")], controller_ip="192.168.2.999")
    check("控制器 IP 非法时提示本项未参与比对",
          any(x["code"] == "P11" and "写法非法" in x["msg"] for x in f))

    f = pm.check_devices([dev("a-1", ""), dev("a-2", "", line=3)])
    p14 = [x for x in f if x["code"] == "P14"]
    check("P14 缺 IP 合并成一条（不逐台刷屏）", len(p14) == 1 and "2 台" in p14[0]["subject"])

    f = pm.check_devices([dev("a-1", "192.168.2.5", gsdml=""), dev("a-2", "192.168.2.6", gsdml="", line=3)])
    p15 = [x for x in f if x["code"] == "P15"]
    check("P15 缺 GSDML 合并成一条", len(p15) == 1 and "2 台" in p15[0]["subject"])

    # 命名规则要在清单核对里也生效（实现时曾漏掉）
    f = pm.check_devices([dev("Bad_Name", "192.168.2.5")])
    check("清单核对里也跑命名规则（P2）", "P2" in codes(f), f"got {codes(f)}")
    check("清单核对里也跑命名规则（P3）", "P3" in codes(f))

    # ---- 4. 台数上限走版本矩阵 -------------------------------------- #
    matrix = __import__("version_check").load_matrix()
    many = [dev(f"io-{i}", f"192.168.2.{10 + i}", line=2 + i) for i in range(11)]
    f = pm.check_devices(many, device_id="g2_v33_st32", matrix=matrix)
    check("G2 V3.3 上限 10 台，11 台报 ERROR",
          any(x["code"] == "P16" and x["severity"] == "ERROR" for x in f))

    ten = many[:10]
    f = pm.check_devices(ten, device_id="g2_v33_st32", matrix=matrix)
    check("G2 V3.3 正好 10 台不报 P16", "P16" not in codes(f))
    f = pm.check_devices(many, device_id="g2_v32", matrix=matrix)
    check("G2 V3.2 上限 10 台，11 台报 ERROR（S5589 补）",
          any(x["code"] == "P16" and x["severity"] == "ERROR" for x in f))

    f = pm.check_devices(ten, device_id="g2_v32", matrix=matrix)
    check("G2 V3.2 正好 10 台不报 P16", "P16" not in codes(f))

    # 机型 id 写错时不许静默跳过：v5.133.0 把 g2_v33 拆成 ST32/SR24 两条 profile，
    # 老的 `--device g2_v33` 正是踩在这里——以前会一声不响地不查台数。
    f = pm.check_devices(many, device_id="g2_v33", matrix=matrix)
    check("机型 id 认不出 → P16 WARN 点名「台数上限没查」",
          any(x["code"] == "P16" and x["severity"] == "WARN"
              and "没查" in x["msg"] for x in f))
    check("认不出机型 id 时把可用的 id 列出来",
          any("g2_v33_st32" in (x.get("action") or "") for x in f))

    f = pm.check_devices(ten, device_id="g2_v31", matrix=matrix)
    check("G2 V3.1 台数上限未核实 → WARN + 待确认",
          any(x["code"] == "P16" and x["severity"] == "WARN" and x["confidence"] == "待确认"
              for x in f))

    f = pm.check_devices([dev("a-1", "192.168.2.5")], device_id="v2_aa0", matrix=matrix)
    check("V2 8 台上限，1 台不报 P16", "P16" not in codes(f))

    # ---- 5. 诊断归属与分类 ------------------------------------------ #
    devices = [dev("line1-io-01", "192.168.2.10"), dev("line1-io-010", "192.168.2.11", line=3)]
    hit = pm.attribute("设备 line1-io-010 不可用", devices)
    check("归属按长名优先（io-010 不被 io-01 抢走）", hit[1] == "line1-io-010", str(hit))

    hit = pm.attribute("IP 地址冲突：192.168.2.10", devices)
    check("文本里没有名字时按 IP 归属", hit[0] == "ip" and hit[1] == "line1-io-01")

    check("既无名字也无 IP → 归不到", pm.attribute("站 3 看门狗超时", devices) is None)

    attributed, orphan = pm.check_diag(["设备名不存在：line1-io-01"], devices)
    check("归属命中进 attributed", len(attributed) == 1 and not orphan)

    attributed, orphan = pm.check_diag(["站 3 拓扑不匹配"], devices)
    check("归不到进 orphan（不猜）", not attributed and len(orphan) == 1)
    check("orphan 仍带现象分类（D3）", orphan[0]["class"]["code"] == "D3",
          str(orphan[0]["class"]))
    check("orphan 的报告文案标「归不到站·待确认」",
          "归不到站〔推断·待确认〕" in pm.render(
              devices, [], [], orphan, pm.summarize([], [], orphan, devices)))

    # 大小写不一致要单独标出来
    devices2 = [dev("Line1-IO-03", "192.168.2.12")]
    attributed, _ = pm.check_diag(["设备名不存在：line1-io-03"], devices2)
    check("名字大小写不一致被标记", attributed[0]["case_mismatch"] is True)
    check("不一致时保留文本原样写法", attributed[0]["literal"] == "line1-io-03")

    # 行首噪声：两种顺序都要剥掉
    check("剥离「序号 时间」", pm.strip_noise("1  10:22:31.418  IO 设备不可用") == "IO 设备不可用")
    check("剥离「时间 序号」", pm.strip_noise("10:22:31.418 1 IO 设备不可用") == "IO 设备不可用")
    check("剥离「时间.毫秒 序号」", pm.strip_noise("10:22:31,418 1 站不可用") == "站不可用")
    check("无噪声时原样返回", pm.strip_noise("  站不可用  ") == "站不可用")

    # 六类分类各命中一次
    for code, sample in (
        ("D1", "设备名不存在"),
        ("D2", "IP 地址冲突"),
        ("D3", "拓扑不匹配"),
        ("D4", "看门狗时间已过"),
        ("D5", "子模块参数分配错误"),
        ("D6", "模拟量通道断线报警"),
    ):
        cls = pm.classify_diag(sample)
        check(f"分类 {code} 命中「{sample}」", cls is not None and cls["code"] == code,
              str(cls))

    check("未识别现象返回 None", pm.classify_diag("今天天气不错") is None)
    check("D1 优先级高于 D4（同时出现名字与超时）",
          pm.classify_diag("设备名不存在，看门狗超时")["code"] == "D1")

    # ---- 6. 退出码与 JSON ------------------------------------------- #
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        ok_csv = tmpfile(tmp, "ok.csv", "设备名,IP地址,GSDML\na-1,192.168.2.10,G\n")
        bad_csv = tmpfile(tmp, "bad.csv", "设备名,IP地址,GSDML\na-1,192.168.2.10,G\n"
                                          "a-1,192.168.2.11,G\n")
        orphan_txt = tmpfile(tmp, "diag.txt", "站 3 看门狗超时\n")
        empty = tmpfile(tmp, "empty.csv", "")

        rc, out = run(["check", str(ok_csv)])
        check("清单干净 → 退出码 0", rc == 0, f"rc={rc} {out[:120]}")

        rc, _ = run(["check", str(bad_csv)])
        check("重名 → 退出码 1", rc == 1)

        rc, _ = run(["check", str(ok_csv), "--diag", str(orphan_txt)])
        check("有未归属条目 → 退出码 2", rc == 2)

        rc, _ = run(["check", str(tmp / "不存在.csv")])
        check("文件不存在 → 退出码 3", rc == 3)

        rc, _ = run(["check", str(empty)])
        check("空设备表 → 退出码 3", rc == 3)

        rc, _ = run(["check", str(ok_csv), "--prefix", "0"])
        check("--prefix 越界 → 退出码 3", rc == 3)

        rc, _ = run(["check", str(ok_csv), "--device", "不存在的机型"])
        check("机型 id 不认识 → 退出码 3", rc == 3)

        rc, out = run(["check", str(ok_csv), "--json"])
        payload = json.loads(out)
        # v5.166.0 起多了 `boundary`：文本末尾那段「到哪儿为止」必须也进 JSON，
        # 否则下游读 findings 为空就下结论。
        check("--json 含 devices/findings/diag/stats/boundary 五个键",
              set(payload) == {"devices", "findings", "diag", "stats", "boundary"},
              str(set(payload)))
        check("--json 的 boundary 就是 BOUNDARY 本身（不是另抄一份）",
              payload["boundary"] == list(pm.BOUNDARY))
        check("--json 的 stats 里设备数为 1", payload["stats"]["devices"] == 1)

        # 中文表头 + 列顺序打乱（值按表头顺序给）
        shuffled = tmpfile(tmp, "shuffled.csv", "IP地址,设备名\n192.168.2.20,a.b-1\n")
        rc, _ = run(["check", str(shuffled)])
        check("表头别名与列序无关（IP 在前也能读）", rc == 0)

        # 诊断 CSV 取 text 列
        diag_csv = tmpfile(tmp, "diag.csv", "text,备注\na-1 看门狗超时,x\n")
        rc, _ = run(["check", str(ok_csv), "--diag", str(diag_csv)])
        check("诊断 CSV 取 text 列并归属成功", rc == 0)

        bad_diag = tmpfile(tmp, "bad_diag.csv", "foo\na-1\n")
        rc, _ = run(["check", str(ok_csv), "--diag", str(bad_diag)])
        check("诊断 CSV 没有文本列 → 退出码 3", rc == 3)

    # ---- 7. 文档与工具口径一致 -------------------------------------- #
    doc_codes = set()
    for line in DOC.splitlines():
        if line.startswith("| D") and "|" in line:
            doc_codes.add(line.split("|")[1].strip())
    rule_codes = {c for c, *_ in pm.DIAG_RULES}
    check("文档 §四 的 D 代码与 DIAG_RULES 完全一致",
          doc_codes == rule_codes, f"doc={sorted(doc_codes)} tool={sorted(rule_codes)}")
    check("文档写明「ping 通不等于站正常」", "ping 得通" in DOC)
    check("文档保留长度口径冲突（63 vs 240）", "240" in DOC and "63" in DOC)
    check("文档写明离线判不了拓扑", "离线判不了" in DOC)

    # ---- 8. codes 子命令（v5.165.0）-------------------------------- #
    # `CHECK_CODES` 上方的注释一直写着「DX3 与 codes 子命令读这一份」，而 `codes`
    # 从来不存在，参考页里 P 码也一个没提——16 个码两个入口全断。这一节钉住它真在。
    check("CODE_DESC 的键集等于 CHECK_CODES（少一个键 codes 就 KeyError）",
          set(pm.CODE_DESC) == set(pm.CHECK_CODES),
          f"差 {sorted(set(pm.CHECK_CODES) - set(pm.CODE_DESC))}")
    check("CODE_DESC 每条都有严重级与含义，且严重级在 SEVERITY_ORDER 里",
          all(isinstance(v, tuple) and len(v) == 2 and v[0] in pm.SEVERITY_ORDER
              and len(v[1]) >= 6 for v in pm.CODE_DESC.values()),
          str({k: v for k, v in pm.CODE_DESC.items() if len(v) != 2 or len(v[1]) < 6}))
    rc, out = run(["codes"])
    check("codes 退 0", rc == 0, out[:100])
    check("codes 把 16 个码全列出来", all(c in out for c in pm.CHECK_CODES),
          str([c for c in pm.CHECK_CODES if c not in out]))
    check("codes 的每条都带自己的含义（不是只印码）",
          all(pm.CODE_DESC[c][1][:6] in out for c in pm.CHECK_CODES))
    check("codes 写明参考页有意不抄这张表（防有人回头去页里加第二份）",
          "有意不抄" in out)
    rc, out = run(["codes", "--json"])
    check("codes --json 退 0 且是「码 → 严重级 + 含义」的对象",
          rc == 0 and json.loads(out).keys() == set(pm.CHECK_CODES))
    # argparse 的用法错默认 `sys.exit(2)`，而本包 2 是「判不了」——多余参数必须退 3。
    # **这一条必须跑命令行**，不能直接调 `pm.main()`：把 2 转 3 的那层包装在
    # `__main__` 里（`except SystemExit` → `3 if code == 2`），直接调 main 会绕过它，
    # 测出来的是 argparse 的默认行为、不是用户看到的行为。
    _r = subprocess.run([sys.executable, str(ROOT / "scripts" / "profinet_map.py"),
                         "codes", "多余"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    check("codes 不接受多余参数（命令行退 3，不冒充「判不了」的 2）",
          _r.returncode == 3, f"rc={_r.returncode}")
    check("参考页点了 codes 这个入口", "profinet_map.py codes" in DOC)

    # ---- 9. map 与 BOUNDARY（v5.166.0）---------------------------- #
    # 这工具原先既没有 map 也没有 BOUNDARY：页第六节写着「不能：不连设备…」，
    # 而工具输出一个字不提——agent 直接读 `check --json` 的 findings 就下结论了。
    check("BOUNDARY 是非空列表且每条 8~300 字符、不带 markdown 粗体与裸「盲区」",
          isinstance(pm.BOUNDARY, list) and len(pm.BOUNDARY) >= 5
          and all(8 <= len(b) <= 300 and "**" not in b and "盲区" not in b
                  for b in pm.BOUNDARY),
          str([b[:20] for b in pm.BOUNDARY if not (8 <= len(b) <= 300)]))
    rc, out = run(["map"])
    check("map 退 0", rc == 0, out[:80])
    check("map 把 BOUNDARY 的每一条都印出来（不许带一半）",
          all(b in out for b in pm.BOUNDARY),
          str([b[:20] for b in pm.BOUNDARY if b not in out]))
    check("map 印了退出码说明", "退出码" in out and "不是通过" in out)
    check("map 指向 codes（码表不在这两处抄）", "codes" in out)
    # 「一个工具只许有一套边界措辞」由 `test_boundary_decl.py` 静态钉住（那里查
    # 「BOUNDARY 与自写边界同时存在」），这里只补一条源码级的：render 里不许再出现
    # 那句老的自写边界。不调 render()——它要完整的 stats，为一条断言造 stats 不值。
    _pm_src = (ROOT / "scripts" / "profinet_map.py").read_text(encoding="utf-8")
    check("render() 不再自写一套边界（改成引用 BOUNDARY）",
          "本工具只读你给的两张纸" not in _pm_src and "for b in BOUNDARY" in _pm_src)

    print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
