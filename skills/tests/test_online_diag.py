#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_online_diag.py —— 钉住在线层排错的判据（纯离线，不联网、不碰 PLC）。

为什么专门测这个：现场最容易踩的三个误判，全都出在「把某个现象直接当结论」上：

  1. **ping 不通 → 断定连不上**。实测本机 V3 固件 ping 是通的（TTL=255），
     但即便不通也**不能**作根因——ICMP 可以被防火墙/ACL 单独拦掉。
  2. **WinError 10054 → 断定 Micro/WIN 占用了连接**。实测关掉 Micro/WIN 依然 10054。
  3. **扫到 102 就以为找到 PLC**。本机西门子 S7 通信服务在 0.0.0.0:102 监听，
     扫网段会扫出一个假 PLC。

本测试把「观测事实 → 结论」这张决策表钉死，并顺手钉住两个报文的字节布局
（COTP CR 的 LI/TPKT 长度写错必被 RST，这一条曾在现场白跑一轮）。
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


import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import online_diag as od  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def codes(vs) -> list[str]:
    return [v.code for v in vs]


def online_facts(**kw) -> od.Facts:
    """一台「各层都正常、只差最后一层」的默认现场。"""
    base = dict(target="192.168.2.1", arp_mac="10-D6-57-AA-87-87", tcp102=True,
                ping=True, ping_ttl=255, cotp="cc", s7setup="ok", pdu=480,
                tsap=od.TSAP_PG, pg_busy=False, local_listener=True,
                target_is_local=False, mac_is_local=False, elapsed_ms=2.0)
    base.update(kw)
    return od.Facts(**base)


def main() -> int:
    # ---- 1. 正常路径 ------------------------------------------------------ #
    vs = od.diagnose(online_facts())
    check("全通时给出 online", "online" in codes(vs), str(codes(vs)))
    check("全通时没有根因", od.root_cause(vs) is None, str(od.root_cause(vs)))
    ok = next(v for v in vs if v.code == "online")
    check("online 里带协商到的 PDU", "480" in ok.title, ok.title)

    # ---- 2. ping 失败**不能**作根因（最关键的一条）------------------------- #
    vs = od.diagnose(online_facts(ping=False, ping_ttl=None,
                                  cotp=None, s7setup=None))
    check("ping 失败单独不产生 fault", od.root_cause(vs) is None,
          str([v.code for v in vs if v.level == "fault"]))
    check("ping 失败降级为 warn", any(v.code == "ping_fail_weak" and v.level == "warn"
                                  for v in vs), str(codes(vs)))
    check("ping 失败文案明确「不能据此断定连不上」",
          any("不能" in v.title for v in vs if v.code == "ping_fail_weak"))

    # ---- 3. 本轮真机根因：COTP 通、S7 Setup 被 RST ------------------------- #
    vs = od.diagnose(online_facts(s7setup="rst"))
    rc = od.root_cause(vs)
    check("COTP=CC + Setup=RST → s7_service_refused",
          rc is not None and rc.code == "s7_service_refused", str(rc))
    check("根因只断言观测到的「服务被拒」，标题里不下结论说是 Put/Get",
          rc is not None and "拒绝" in rc.title and "Put/Get" not in rc.title,
          rc.title if rc else "")
    check("根因的依据是观测、把握度是确定",
          rc is not None and rc.basis == "observed" and rc.confidence == "确定",
          f"{rc.basis}/{rc.confidence}" if rc else "")
    check("根因的处理步骤给出有序核对清单（①…④），不是一句勾选",
          rc is not None and "①" in rc.action and "④" in rc.action,
          rc.action[:60] if rc else "")

    warn = next((v for v in vs if v.code == "putget_prerequisite"), None)
    check("另有一条 warn 把 Put/Get 标成最可能原因", warn is not None, str(codes(vs)))
    check("这条 warn 的依据是官方口径、把握度只是「高度可能」",
          warn is not None and warn.basis == "official"
          and warn.confidence == "高度可能",
          f"{warn.basis}/{warn.confidence}" if warn else "")
    check("warn 里写明官方「默认禁用」",
          warn is not None and "默认禁用" in warn.title + warn.detail)
    check("warn 的位置指向「PLC 安全设置」并要求下载系统块",
          warn is not None and "PLC 安全设置" in warn.action and "下载" in warn.action,
          warn.action[:60] if warn else "")
    check("warn 明确说这是必要条件、不是唯一原因",
          warn is not None and "必要条件" in warn.detail)
    check("这条路径不把 ping 当原因",
          not any("ping" in c for c in codes(vs) if c.endswith("_fault")))
    check("这条路径不把 PG 占用当原因", "pg_resource_busy" not in codes(vs))

    # ---- 4. PG 资源：进程在跑 ≠ 它占着连接 ------------------------------- #
    vs = od.diagnose(online_facts(cotp="rst", s7setup=None, pg_busy=True))
    rc = od.root_cause(vs)
    check("COTP=RST 且已证实 Micro/WIN 在线 → pg_resource_busy",
          rc is not None and rc.code == "pg_resource_busy", str(rc))
    check("占用结论提到「只有 1 个 PG 资源」",
          rc is not None and "1 个" in rc.detail, rc.detail if rc else "")

    vs = od.diagnose(online_facts(cotp="rst", s7setup=None, pg_busy=None,
                                  pg_app=True))
    rc = od.root_cause(vs)
    check("只检测到 Micro/WIN 进程在跑 → 仍报 pg_resource_busy 但降级为推断",
          rc is not None and rc.code == "pg_resource_busy"
          and rc.basis == "inferred" and rc.confidence == "高度可能",
          f"{rc.code}/{rc.basis}/{rc.confidence}" if rc else "")
    check("推断文案写明「进程存在不等于占着在线连接」",
          rc is not None and "不等于" in rc.detail, rc.detail[:60] if rc else "")

    vs = od.diagnose(online_facts(cotp="rst", s7setup=None, pg_busy=None,
                                  pg_app=False))
    rc = od.root_cause(vs)
    check("没有 Micro/WIN 进程时 COTP=RST → 归因 TSAP",
          rc is not None and rc.code == "cotp_tsap_rejected", str(rc))
    check("TSAP 被拒也标成推断（换 TSAP 才算证实）",
          rc is not None and rc.basis == "observed"
          and rc.confidence == "高度可能", f"{rc.basis}/{rc.confidence}" if rc else "")

    # ---- 5. 「连的是自己」必须先排掉 -------------------------------------- #
    vs = od.diagnose(online_facts(target_is_local=True))
    check("目标是本机 → self_target", codes(vs) == ["self_target"], str(codes(vs)))
    check("self_target 是 fault", vs and vs[0].level == "fault")
    check("self_target 直接短路，不再往下判", len(vs) == 1, str(len(vs)))

    vs = od.diagnose(online_facts(mac_is_local=True))
    check("MAC 与本机相同 → self_target", codes(vs) == ["self_target"], str(codes(vs)))

    vs = od.diagnose(online_facts(local_listener=True, target_is_local=False))
    check("本机有 102 监听但目标不是本机 → 只提示不报错",
          "local_listener_note" in codes(vs)
          and all(v.level != "fault" for v in vs), str(codes(vs)))

    # ---- 6. 各层故障 ------------------------------------------------------ #
    vs = od.diagnose(online_facts(arp_mac=None, tcp102=False, ping=False,
                                  cotp=None, s7setup=None))
    rc = od.root_cause(vs)
    check("ARP 拿不到 + TCP 连不上 → no_link",
          rc is not None and rc.code == "no_link", str(rc))

    vs = od.diagnose(online_facts(tcp102=False, ping=False, cotp=None, s7setup=None))
    rc = od.root_cause(vs)
    check("ARP 正常但 TCP 102 连不上 → tcp102_closed",
          rc is not None and rc.code == "tcp102_closed", str(rc))

    vs = od.diagnose(online_facts(cotp="timeout", s7setup=None))
    rc = od.root_cause(vs)
    check("COTP 无应答 → cotp_timeout",
          rc is not None and rc.code == "cotp_timeout", str(rc))

    vs = od.diagnose(online_facts(s7setup="timeout"))
    rc = od.root_cause(vs)
    check("S7 Setup 无应答 → s7_setup_timeout",
          rc is not None and rc.code == "s7_setup_timeout", str(rc))

    # ---- 7. None 不等于 False（别把「没测」当「失败」）-------------------- #
    vs = od.diagnose(online_facts(cotp=None, s7setup=None))
    check("没做 COTP 探测时不报任何 fault",
          all(v.level != "fault" for v in vs), str(codes(vs)))
    check("没做 COTP 探测时给出 cotp_not_probed",
          "cotp_not_probed" in codes(vs), str(codes(vs)))

    vs = od.diagnose(od.Facts(target="192.168.2.1"))
    check("全 None 时不误报 fault",
          all(v.level != "fault" for v in vs), str(codes(vs)))

    # ---- 8. 输出顺序：fault 永远在最前 ------------------------------------ #
    vs = od.diagnose(online_facts(s7setup="rst", ping=False))
    check("fault 排在最前", vs[0].level == "fault", vs[0].level)
    check("顺序稳定（同输入两次结果一致）",
          codes(od.diagnose(online_facts(s7setup="rst"))) ==
          codes(od.diagnose(online_facts(s7setup="rst"))))

    # ---- 9. 报文字节布局（现场踩过的 LI 坑）------------------------------- #
    cr = od.cotp_cr(od.TSAP_PG)
    check("COTP CR 长度 = 22 字节", len(cr) == 22, str(len(cr)))
    check("COTP CR 与真机实测字节一致",
          cr.hex(" ") == "03 00 00 16 11 e0 00 00 00 01 00 c1 02 01 00 "
                          "c2 02 02 01 c0 01 0a", cr.hex(" "))
    check("TPKT 长度字段 = 报文总长",
          int.from_bytes(cr[2:4], "big") == len(cr),
          f"{int.from_bytes(cr[2:4], 'big')} vs {len(cr)}")
    check("COTP LI = 其后字节数",
          cr[4] == len(cr) - 5, f"LI={cr[4]} 实际={len(cr) - 5}")
    check("TSAP 写在 C2 参数里（大端）",
          od.cotp_cr(0x0301)[17:19] == b"\x03\x01", od.cotp_cr(0x0301)[17:19].hex(" "))

    su = od.s7_setup(480)
    check("S7 Setup 以 TPKT 03 00 开头", su[:2] == b"\x03\x00", su[:2].hex(" "))
    check("S7 Setup 协议头是 0x32", su[7] == 0x32, f"0x{su[7]:02x}")
    check("S7 Setup 功能码是 F0（协商）", su[17] == 0xF0, f"0x{su[17]:02x}")
    check("S7 Setup 参数长度字段 = 8",
          int.from_bytes(su[13:15], "big") == 8, su[13:15].hex(" "))
    check("S7 Setup 数据长度字段 = 0",
          int.from_bytes(su[15:17], "big") == 0, su[15:17].hex(" "))
    check("S7 Setup 里带 PDU=480", su[-2:] == (480).to_bytes(2, "big"), su[-2:].hex(" "))
    check("PDU 可换（240）", od.s7_setup(240)[-2:] == b"\x00\xf0",
          od.s7_setup(240)[-2:].hex(" "))

    # ---- 10. 渲染与 JSON：依据必须看得见 -------------------------------- #
    text = od.render(online_facts(s7setup="rst"), od.diagnose(online_facts(s7setup="rst")))
    check("render 输出根因行", "==> 根因：" in text, text[-200:])
    check("render 输出处理行", "==> 处理：" in text)
    check("render 给每条结论标依据（〔观测〕/〔官方口径〕）",
          "〔观测〕" in text and "〔官方口径·高度可能〕" in text, text[:200])
    root_line = text.split("==> 根因：")[1].splitlines()[0]
    check("render 的根因行只写观测到的拒绝，不提 Put/Get",
          "Put/Get" not in root_line and "拒绝" in root_line, root_line)
    text_ok = od.render(online_facts(), od.diagnose(online_facts()))
    check("通了的时候 render 说「已通」", "在线层已通" in text_ok, text_ok[-200:])

    d = od.diagnose(online_facts(s7setup="rst"))[0].as_dict()
    check("as_dict 带 basis 与 confidence",
          d.get("basis") == "observed" and d.get("confidence") == "确定", str(d))

    # 结论词与退出码要能被脚本直接消费：根因存在 → 退出码 2
    import contextlib
    import io
    import json
    buf = io.StringIO()
    orig_probe = od.probe
    try:
        od.probe = lambda host, **kw: online_facts(target=host, s7setup="rst")
        with contextlib.redirect_stdout(buf):
            rc = od.main(["192.168.2.1", "--json", "--no-ping"])
        payload = json.loads(buf.getvalue())
        check("--json 输出 root_cause 且退出码 1（找到根因 = 查出问题）",
              rc == 1 and payload["root_cause"]["code"] == "s7_service_refused",
              str(rc))
        check("--json 里每条 verdict 都有 basis/confidence",
              all("basis" in v and "confidence" in v for v in payload["verdicts"]),
              str(payload["verdicts"][0]))
        check("--json 的根因不带 Put/Get 断言，另有 putget_prerequisite",
              "Put/Get" not in payload["root_cause"]["title"]
              and any(v["code"] == "putget_prerequisite" for v in payload["verdicts"]))
    finally:
        od.probe = orig_probe

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
