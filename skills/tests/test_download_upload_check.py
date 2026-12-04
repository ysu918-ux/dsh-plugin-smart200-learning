#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_download_upload_check.py —— 下载与上传的回归（纯离线）。

钉十类事：

1. 常量：两档软件、两档固件、三种 CPU 类型、五种块、三种改动、三种灯、三种 CPU 状态、
   三种来源、六种结果、十条码且只有 DN7 是 WARN、1024 与 192.168.2.1、
   八条 BOUNDARY 无粗体无裸「盲区」、十五个列别名。
2. 解析：每个字段的正反例，重点钉子串陷阱——`V3.0以下` 里含 `3.0`、`不亮或闪` 里含 `亮`、
   `程序块加数据块` 里同时含程序块与数据块、`只下系统块` 里含系统块、`不一致` 里含 `一致`、
   `CPU类型不符` 里含 `类型`、`RUN/STOP` 里两个都有、`不涉及` 要算空不能算 0。
3. 逐码：DN0~DN9 每条单独命中一次，并核对文案引的官方原话。
4. 边界值：P/N 1024 过、1025 不过；IP 前三个八位字节；最后一段 0 与 255。
5. 叠加与压制：DN1 命中后后面的码不再判；DN2 与 DN3 互斥（一个要求勾了系统块、一个要求没勾）；
   DN7 与 DN9 可同时命中。
6. 不误伤：干净行退 0；只下程序块且没改不报 DN3；类型不符但不下系统块不报 DN2；
   自己编的工程不报 DN8；STOP 不报 DN7。
7. 判不了：软件、固件、CPU 类型、块、改动、IP、灯、P/N 个数、CPU 状态、来源、结果各一条；
   结果写「CPU类型不符」但表里写「与实际一致」时判不了而不是猜一个码；同一行不重复报。
8. 输出：干净退 0、只有判不了退 2、有问题退 1、文件不存在退 3、表头缺列退 3、
   `--json` 可解析、`--map` 前置说明、WARN 排在 ERROR 之后。
9. demo：二十九行、二十四条问题、五条判不了、十条码全覆盖、只有 DN7 是 WARN。
10. 读表与文档：别名表头、gbk、BOM、空对象名兜底；参考页引了十一条官方原话、
    有十条码表、有来源表、有「不判什么」；脚本纯 LF 且不写盘不联网，参考页 CRLF。

跑法：python tests/test_download_upload_check.py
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
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import download_upload_check as dn  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "download-upload.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "download_upload_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="dnchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["设备", "软件版本", "CPU固件", "系统块CPU类型", "要下载的块", "改了系统块设置",
        "编程设备IP", "CPU的IP", "LINK灯", "P/N指令数", "下载时CPU状态", "程序来源",
        "结果", "结论", "备注"]
ORDER = ["obj", "sw", "fw", "cputype", "blocks", "changed", "devip", "cpuip",
         "link", "edges", "runstate", "src", "result", "verdict", "note"]

BASE = dict(obj="设备A", sw="V3.0及以上", fw="V3.0及以上", cputype="与实际一致",
            blocks="三个块都下", changed="没改", devip="192.168.2.100",
            cpuip="192.168.2.1", link="常亮", edges="300", runstate="STOP",
            src="自己编的工程", result="下载成功", verdict="有风险", note="")


def row(**kw) -> list[str]:
    m = {k: "" for k in ORDER}
    m.update(BASE)
    m.update(kw)
    return [m[k] for k in ORDER]


def csv_text(rows: list[list[str]], header: list[str] | None = None) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header if header is not None else COLS)
    for r in rows:
        w.writerow(r)
    return buf.getvalue()


def write(rows: list[list[str]], header: list[str] | None = None,
          raw: str | None = None) -> Path:
    p = TMP / f"t{_n[0]}.csv"
    _n[0] += 1
    p.write_text(raw if raw is not None else csv_text(rows, header),
                 encoding="utf-8")
    return p


def run(rows: list[list[str]], header: list[str] | None = None):
    rs, err = dn.load_rows(write(rows, header))
    if err:
        return None, None, err
    f, b = dn.check(rs)
    return f, b, ""


def codes(rows: list[list[str]]) -> list[str]:
    f, b, err = run(rows)
    if err:
        return [f"<load error: {err}>"]
    for x in f:
        SEEN.add(x["code"])
    return [x["code"] for x in f]


def texts(rows: list[list[str]]) -> str:
    f, b, err = run(rows)
    if err:
        return err
    return " | ".join(x["text"] for x in f)


def blinds(rows: list[list[str]]) -> list[str]:
    f, b, err = run(rows)
    if err:
        return [err]
    return b


def run_main(args: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            code = dn.main(args)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, buf.getvalue()


# ================================================================ 1 常量
print("---- 1 常量 ----")
check("两档软件加不确定", dn.SWS == ("V2.8及以下", "V3.0及以上", "不确定"), str(dn.SWS))
check("两档固件加不确定", dn.FWS == ("V2.x及以下", "V3.0及以上", "不确定"), str(dn.FWS))
check("三种 CPU 类型",
      dn.CTS == ("与实际一致", "与实际不符", "不确定"), str(dn.CTS))
check("五种块", len(dn.BLKS) == 5, str(dn.BLKS))
check("三种改动", dn.CHS == ("改了", "没改", "不确定"), str(dn.CHS))
check("三种灯", dn.LKS == ("常亮", "不亮或闪", "不确定"), str(dn.LKS))
check("三种 CPU 状态", dn.RSS == ("RUN", "STOP", "不确定"), str(dn.RSS))
check("三种来源", dn.SRCS == ("自己编的工程", "从CPU上传的", "不确定"), str(dn.SRCS))
check("六种结果", len(dn.RESULTS) == 6, str(dn.RESULTS))
check("三种结论", dn.VERDICTS == ("正常", "有风险", "不确定"), str(dn.VERDICTS))
check("十条码", dn.CHECK_CODES == tuple(f"DN{i}" for i in range(10)),
      str(dn.CHECK_CODES))
check("只有 DN7 是 WARN",
      [c for c in dn.CHECK_CODES if dn.SEVERITY[c] != "ERROR"] == ["DN7"],
      str([c for c in dn.CHECK_CODES if dn.SEVERITY[c] != "ERROR"]))
check("DN7 的严重度是 WARN", dn.SEVERITY["DN7"] == "WARN")
check("P/N 上限 1024", dn.MAX_EDGES == 1024)
check("CPU 预置 IP 是 192.168.2.1", dn.DEFAULT_IP == "192.168.2.1")
check("八条边界", len(dn.BOUNDARY) == 8, str(len(dn.BOUNDARY)))
check("边界里没有 markdown 粗体", all("**" not in b for b in dn.BOUNDARY))
check("边界里没有裸「盲区」", all("盲区" not in b for b in dn.BOUNDARY))
check("十五个列别名", len(dn.COL_ALIAS) == 15, str(len(dn.COL_ALIAS)))
check("备注列认「补充」", "补充" in dn.COL_ALIAS["note"], str(dn.COL_ALIAS["note"]))
check("IP 列认「电脑IP」", "电脑IP" in dn.COL_ALIAS["devip"])
check("边沿列认「边沿个数」", "边沿个数" in dn.COL_ALIAS["edges"])
check("每条码都有说明", set(dn._CODE_DESC) == set(dn.CHECK_CODES))

# ================================================================ 2 解析
print("---- 2 解析 ----")
check("V3.0及以上", dn.parse_sw("V3.0及以上") == (dn.SW_V3, None))
check("V2.8及以下", dn.parse_sw("V2.8及以下") == (dn.SW_V2, None))
check("裸 V2.8", dn.parse_sw("V2.8") == (dn.SW_V2, None))
check("裸 V3.0", dn.parse_sw("V3.0") == (dn.SW_V3, None))
check("以下先判不被 3.0 抢走", dn.parse_sw("V3.0以下")[0] == dn.SW_V2)
check("「低于3.0」也归 V2", dn.parse_sw("低于3.0")[0] == dn.SW_V2)
check("软件不确定", dn.parse_sw("不确定") == (dn.SW_UNK, None))
check("软件空", dn.parse_sw("")[0] is None and "为空" in dn.parse_sw("")[1])
check("软件认不出", dn.parse_sw("新版本")[0] is None)

check("V2.x及以下", dn.parse_fw("V2.x及以下") == (dn.FW_V2, None))
check("V3.0及以上固件", dn.parse_fw("V3.0及以上") == (dn.FW_V3, None))
check("裸 V2.8 固件", dn.parse_fw("V2.8") == (dn.FW_V2, None))
check("V3.3 固件也算 V3", dn.parse_fw("V3.3") == (dn.FW_V3, None))
check("固件以下先判", dn.parse_fw("V3.0以下")[0] == dn.FW_V2)
check("固件不确定", dn.parse_fw("不确定") == (dn.FW_UNK, None))
check("固件空", dn.parse_fw("")[0] is None and "为空" in dn.parse_fw("")[1])
check("固件认不出", dn.parse_fw("新固件")[0] is None)

check("与实际一致", dn.parse_cputype("与实际一致") == (dn.CT_OK, None))
check("裸「一致」也认", dn.parse_cputype("一致") == (dn.CT_OK, None))
check("与实际不符", dn.parse_cputype("与实际不符") == (dn.CT_BAD, None))
check("「不一致」归不符", dn.parse_cputype("不一致") == (dn.CT_BAD, None))
check("CPU 类型不确定", dn.parse_cputype("不确定") == (dn.CT_UNK, None))
check("CPU 类型空", dn.parse_cputype("")[0] is None)
check("CPU 类型认不出", dn.parse_cputype("随便")[0] is None)

check("三个块都下", dn.parse_blocks("三个块都下") == (dn.BLK_ALL, None))
check("只下程序块", dn.parse_blocks("只下程序块") == (dn.BLK_PROG, None))
check("程序块加数据块不被程序块抢走",
      dn.parse_blocks("程序块加数据块") == (dn.BLK_PDB, None))
check("只下系统块", dn.parse_blocks("只下系统块") == (dn.BLK_SYS, None))
check("裸「系统块」归只下系统块", dn.parse_blocks("系统块") == (dn.BLK_SYS, None))
check("块不确定", dn.parse_blocks("不确定") == (dn.BLK_UNK, None))
check("块空", dn.parse_blocks("")[0] is None and "为空" in dn.parse_blocks("")[1])
check("块认不出", dn.parse_blocks("随便下")[0] is None)

check("改了", dn.parse_changed("改了") == (dn.CH_YES, None))
check("没改", dn.parse_changed("没改") == (dn.CH_NO, None))
check("没改过也归没改", dn.parse_changed("没改过") == (dn.CH_NO, None))
check("没动也归没改", dn.parse_changed("没动") == (dn.CH_NO, None))
check("改动不确定", dn.parse_changed("不确定") == (dn.CH_UNK, None))
check("改动空", dn.parse_changed("")[0] is None)
check("改动认不出", dn.parse_changed("随便")[0] is None)

check("IP 正常解析", dn.parse_ip("192.168.2.1") == ([192, 168, 2, 1], None))
check("IP 带空格", dn.parse_ip(" 192.168.2.100 ") == ([192, 168, 2, 100], None))
check("IP 三段报不是四段", dn.parse_ip("192.168.2")[0] is None
      and "四段" in dn.parse_ip("192.168.2")[1])
check("IP 超 255 报出来", dn.parse_ip("192.168.2.300")[0] is None
      and "255" in dn.parse_ip("192.168.2.300")[1])
check("IP 空算空", dn.parse_ip("")[0] is None and "为空" in dn.parse_ip("")[1])
check("IP 不确定算空", dn.parse_ip("不确定")[0] is None
      and "为空" in dn.parse_ip("不确定")[1])
check("IP 字母认不出", dn.parse_ip("abc")[0] is None)

check("灯常亮", dn.parse_link("常亮") == (dn.LK_OK, None))
check("不亮或闪不被「亮」吃掉", dn.parse_link("不亮或闪") == (dn.LK_BAD, None))
check("裸「不亮」归坏", dn.parse_link("不亮") == (dn.LK_BAD, None))
check("裸「闪」归坏", dn.parse_link("闪") == (dn.LK_BAD, None))
check("灯不确定", dn.parse_link("不确定") == (dn.LK_UNK, None))
check("灯空", dn.parse_link("")[0] is None)
check("灯认不出", dn.parse_link("随便")[0] is None)

check("P/N 300", dn.parse_edges("300") == (300, None))
check("P/N 带千分位", dn.parse_edges("1,024") == (1024, None))
check("P/N 0 能读出", dn.parse_edges("0") == (0, None))
check("P/N 空", dn.parse_edges("")[0] is None and "为空" in dn.parse_edges("")[1])
check("P/N 不涉及算空不算 0", dn.parse_edges("不涉及")[0] is None)
check("P/N 没数字", dn.parse_edges("很多")[0] is None
      and "没有数字" in dn.parse_edges("很多")[1])

check("RUN", dn.parse_runstate("RUN") == (dn.RS_RUN, None))
check("STOP", dn.parse_runstate("STOP") == (dn.RS_STOP, None))
check("运行归 RUN", dn.parse_runstate("运行") == (dn.RS_RUN, None))
check("停机归 STOP", dn.parse_runstate("停机") == (dn.RS_STOP, None))
check("RUN/STOP 归 STOP 不被 RUN 抢走",
      dn.parse_runstate("RUN/STOP") == (dn.RS_STOP, None))
check("CPU 状态不确定", dn.parse_runstate("不确定") == (dn.RS_UNK, None))
check("CPU 状态空", dn.parse_runstate("")[0] is None)
check("CPU 状态认不出", dn.parse_runstate("随便")[0] is None)

check("自己编的工程", dn.parse_src("自己编的工程") == (dn.SRC_OWN, None))
check("从CPU上传的", dn.parse_src("从CPU上传的") == (dn.SRC_UP, None))
check("裸「上传」归上传", dn.parse_src("上传的") == (dn.SRC_UP, None))
check("自己写也归自己编", dn.parse_src("自己写") == (dn.SRC_OWN, None))
check("来源不确定", dn.parse_src("不确定") == (dn.SRC_UNK, None))
check("来源空", dn.parse_src("")[0] is None)
check("来源认不出", dn.parse_src("随便")[0] is None)

check("下载成功", dn.parse_result("下载成功") == (dn.RES_OK, None))
check("编译错误", dn.parse_result("编译错误") == (dn.RES_COMP, None))
check("连接失败", dn.parse_result("连接失败") == (dn.RES_CONN, None))
check("CPU类型不符", dn.parse_result("CPU类型不符") == (dn.RES_TYPE, None))
check("还没试", dn.parse_result("还没试") == (dn.RES_NOTYET, None))
check("结果不确定", dn.parse_result("不确定") == (dn.RES_UNK, None))
check("结果空", dn.parse_result("")[0] is None)
check("结果认不出", dn.parse_result("看不出")[0] is None)

check("正常", dn.parse_verdict("正常") == ("正常", None))
check("不正常不被「正常」吃掉", dn.parse_verdict("不正常") == ("有风险", None))
check("有风险", dn.parse_verdict("有风险") == ("有风险", None))
check("结论不确定", dn.parse_verdict("不确定") == ("不确定", None))
check("「判不了」也算不确定", dn.parse_verdict("判不了") == ("不确定", None))
check("结论空", dn.parse_verdict("")[0] is None)
check("结论认不出", dn.parse_verdict("还行")[0] is None)

# ================================================================ 3 逐码
print("---- 3 逐码 ----")
check("DN0 认不出结论", codes([row(verdict="还行")]) == ["DN0"])
check("DN0 认不出版本", codes([row(sw="新版本")]) == ["DN0"])
check("DN0 认不出块", codes([row(blocks="随便下")]) == ["DN0"])
check("DN0 认不出 IP", codes([row(devip="abc")]) == ["DN0"])
check("DN0 空着不算填错", codes([row(edges="")]) == [])
check("DN0 压掉后面的码", codes([row(sw="新版本", edges="2000")]) == ["DN0"])
check("结论认不出只报一条 DN0",
      codes([row(verdict="还行", sw="新版本")]) == ["DN0"],
      str(codes([row(verdict="还行", sw="新版本")])))

check("DN1 V2.8 软件配 3.0 CPU",
      codes([row(sw="V2.8及以下", fw="V3.0及以上")]) == ["DN1"])
check("DN1 文案引官方原话",
      "V2.8 能够连接到 2.8 及更早版本的 CPU" in
      texts([row(sw="V2.8及以下", fw="V3.0及以上")]))
check("DN1 讲换软件没有第二个办法",
      "没有第二个办法" in texts([row(sw="V2.8及以下", fw="V3.0及以上")]))
check("DN1 V3 软件配 2.x CPU",
      codes([row(sw="V3.0及以上", fw="V2.x及以下")]) == ["DN1"])
check("DN1 讲 V3 连不上 V2.x",
      "V3 软件连不上 V2.x" in texts([row(sw="V3.0及以上", fw="V2.x及以下")]))
check("DN1 命中后不再判 DN2",
      codes([row(sw="V2.8及以下", fw="V3.0及以上", cputype="与实际不符")])
      == ["DN1"])
check("DN1 命中后不再判 DN6",
      codes([row(sw="V2.8及以下", fw="V3.0及以上", edges="2000")]) == ["DN1"])

check("DN2 类型不符且下系统块",
      codes([row(cputype="与实际不符")]) == ["DN2"])
check("DN2 文案引官方原话",
      "若下载系统块" in texts([row(cputype="与实际不符")]))
check("DN2 类型不符但不下系统块不报",
      codes([row(cputype="与实际不符", blocks="只下程序块")]) == [])

check("DN3 改了却没勾系统块",
      codes([row(changed="改了", blocks="只下程序块")]) == ["DN3"])
check("DN3 文案引官方原话",
      "只有将系统块下载至 CPU 时" in texts([row(changed="改了",
                                                blocks="只下程序块")]))
check("DN3 加数据块也不行",
      codes([row(changed="改了", blocks="程序块加数据块")]) == ["DN3"])
check("DN3 勾了系统块就不报",
      codes([row(changed="改了", blocks="只下系统块")]) == [])

check("DN4 第三段不同", codes([row(devip="192.168.3.100")]) == ["DN4"])
check("DN4 文案讲前三个八位字节",
      "前三个八位字节" in texts([row(devip="192.168.3.100")]))
check("DN4 文案带两边 IP",
      "192.168.3.100" in texts([row(devip="192.168.3.100")]))
check("DN4 最后一段 255", codes([row(devip="192.168.2.255")]) == ["DN4"])
check("DN4 最后一段 0", codes([row(devip="192.168.2.0")]) == ["DN4"])
check("DN4 文案讲 0 与 255 不能给网卡",
      "0 是网络号、255 是广播地址" in texts([row(devip="192.168.2.255")]))
check("DN4 同网段不报", codes([row(devip="192.168.2.77")]) == [])

check("DN5 灯不常亮", codes([row(link="不亮或闪")]) == ["DN5"])
check("DN5 文案引官方原话",
      "此灯常亮表示以太网连接成功" in texts([row(link="不亮或闪")]))
check("DN5 讲灯不亮先查线", "先查线与口" in texts([row(link="不亮或闪")]))
check("DN5 灯常亮不报", codes([row(link="常亮")]) == [])

check("DN6 P/N 1500", codes([row(edges="1500", result="编译错误")]) == ["DN6"])
check("DN6 文案引官方原话",
      "1024个上升沿P或下降沿捕捉N指令资源" in texts([row(edges="1500")]))
check("DN6 文案讲是合计不是各 1024",
      "不是各 1024" in texts([row(edges="1500")]))
check("DN6 文案讲离线编译不查这一项",
      "离线编译不查这一项" in texts([row(edges="1500")]))

check("DN7 下载时在 RUN", codes([row(runstate="RUN")]) == ["DN7"])
check("DN7 是 WARN",
      [x["severity"] for x in run([row(runstate="RUN")])[0]] == ["WARN"])
check("DN7 文案引官方原话",
      "提示将 CPU 切换到 STOP 模式" in texts([row(runstate="RUN")]))
check("DN7 讲不是配错了", "不是配错了" in texts([row(runstate="RUN")]))
check("DN7 STOP 不报", codes([row(runstate="STOP")]) == [])

check("DN8 用上传的程序", codes([row(src="从CPU上传的")]) == ["DN8"])
check("DN8 文案引官方原话",
      "不推荐使用上传的程序" in texts([row(src="从CPU上传的")]))
check("DN8 讲能编译不等于就是原程序",
      "不等于" in texts([row(src="从CPU上传的")]))
check("DN8 自己编的工程不报", codes([row(src="自己编的工程")]) == [])

check("DN9 结论正常但编译错误",
      codes([row(edges="1500", result="编译错误", verdict="正常")])
      == ["DN6", "DN9"])
check("DN9 结果还没试也算不符",
      codes([row(result="还没试", verdict="正常")]) == ["DN9"])
check("DN9 文案讲改成有风险",
      "改成有风险" in texts([row(result="编译错误", verdict="正常")]))

# ================================================================ 4 叠加与边界
print("---- 4 叠加与边界 ----")
check("1024 是上界不是越界", codes([row(edges="1024")]) == [])
check("1025 就越界了", codes([row(edges="1025")]) == ["DN6"])
check("0 个 P/N 合法", codes([row(edges="0")]) == [])
check("DN7 与 DN9 可同时命中",
      codes([row(runstate="RUN", verdict="正常")]) == ["DN7", "DN9"])
check("DN2 与 DN3 互斥（勾了系统块只出 DN2）",
      codes([row(cputype="与实际不符", changed="改了", blocks="只下系统块")])
      == ["DN2"])
check("DN2 与 DN3 互斥（没勾系统块只出 DN3）",
      codes([row(cputype="与实际不符", changed="改了", blocks="只下程序块")])
      == ["DN3"])
check("DN5 与 DN4 可同时命中",
      codes([row(link="不亮或闪", devip="192.168.3.1")]) == ["DN4", "DN5"])
check("DN6 与 DN7 可同时命中",
      codes([row(edges="2000", runstate="RUN")]) == ["DN6", "DN7"])
check("三件事一起压也干净",
      codes([row(edges="1024", devip="192.168.2.254", runstate="STOP")]) == [])

# ================================================================ 5 不误伤
print("---- 5 不误伤 ----")
check("干净行零问题零判不了", run([row()]) == ([], [], ""))
check("干净行退 0", run_main(["check", str(write([row()]))])[0] == 0)
check("只下程序块且没改不报 DN3",
      codes([row(changed="没改", blocks="只下程序块")]) == [])
check("类型一致不报 DN2", codes([row(cputype="与实际一致")]) == [])
check("灯常亮不报 DN5", codes([row(link="常亮")]) == [])
check("自己编的不报 DN8", codes([row(src="自己编的工程")]) == [])
check("结论写有风险不报 DN9", codes([row(verdict="有风险")]) == [])
check("render 里没有粗体",
      "**" not in dn.render([], [], [{"_row": 1, "_obj": "x"}]))

# ================================================================ 6 判不了
print("---- 6 判不了 ----")
check("软件不确定", len(blinds([row(sw="不确定")])) == 1)
check("固件空", len(blinds([row(fw="")])) == 1)
check("CPU 类型不确定", len(blinds([row(cputype="不确定")])) == 1)
check("块不确定", len(blinds([row(blocks="不确定")])) == 1)
check("改动不确定", len(blinds([row(changed="不确定")])) == 1)
check("编程设备 IP 空", len(blinds([row(devip="")])) == 1)
check("CPU IP 空", len(blinds([row(cpuip="")])) == 1)
check("灯不确定", len(blinds([row(link="不确定")])) == 1)
check("P/N 空", len(blinds([row(edges="")])) == 1)
check("P/N 不涉及算判不了不算填错",
      codes([row(edges="不涉及")]) == [] and len(blinds([row(edges="不涉及")])) == 1)
check("CPU 状态不确定", len(blinds([row(runstate="不确定")])) == 1)
check("来源不确定", len(blinds([row(src="不确定")])) == 1)
check("结果不确定", len(blinds([row(result="不确定")])) == 1)
check("还没试算判不了", len(blinds([row(result="还没试")])) == 1)
check("还没试的文案讲条件能核对",
      "前面的条件能核对" in blinds([row(result="还没试")])[0])
check("八项都对结果不对算判不了",
      len(blinds([row(result="编译错误")])) == 1
      and codes([row(result="编译错误")]) == [])
check("八项都对结果不对时讲断在表没问到的环节",
      "表里没有列" in blinds([row(result="编译错误")])[0])
check("结果写类型不符但表里写一致时判不了",
      codes([row(result="CPU类型不符", cputype="与实际一致")]) == []
      and len(blinds([row(result="CPU类型不符",
                          cputype="与实际一致")])) == 1)
check("那一条文案讲表里两处对不上",
      "表里这两处对不上" in blinds([row(result="CPU类型不符",
                                       cputype="与实际一致")])[0])
check("同一行不重复报判不了",
      len(blinds([row(edges="", result="编译错误")])) == 1,
      str(blinds([row(edges="", result="编译错误")])))
check("前一行判不了不影响后一行",
      len(blinds([row(sw="不确定", obj="设备Y"),
                  row(result="编译错误", obj="设备Z")])) == 2)
check("判不了退 2", run_main(["check", str(write([row(result="还没试")]))])[0] == 2)
check("判不了不写进问题", run([row(result="还没试")])[0] == [])

# ================================================================ 7 输出
print("---- 7 输出 ----")
p_ok = write([row()])
check("干净退 0", run_main(["check", str(p_ok)])[0] == 0)
p_bad = write([row(edges="1500")])
check("有问题退 1", run_main(["check", str(p_bad)])[0] == 1)
check("文件不存在退 3", run_main(["check", str(TMP / "nope.csv")])[0] == 3)
p_miss = write([["A", "V3.0及以上"]], header=["设备", "软件版本"])
code_miss, out_miss = run_main(["check", str(p_miss)])
check("表头缺列退 3", code_miss == 3)
check("表头缺列讲缺哪个", "缺列" in out_miss and "结论" in out_miss)
code_json, out_json = run_main(["check", str(p_bad), "--json"])
obj = json.loads(out_json)
check("--json 可解析", obj["rows"] == 1)
check("--json 有 findings", len(obj["findings"]) == 1)
check("--json 有 boundary", len(obj["boundary"]) == 8)
check("--json 有 codes", obj["codes"]["DN7"] == "WARN")
code_map, out_map = run_main(["check", str(p_bad), "--map"])
check("--map 前置说明", "十条码" in out_map)
check("--map 退 1", code_map == 1)
check("map 子命令退 0", run_main(["map"])[0] == 0)
check("paths 子命令退 0", run_main(["paths"])[0] == 0)
map_txt = run_main(["map"])[1]
check("map 无粗体", "**" not in map_txt)
check("paths 无粗体", "**" not in run_main(["paths"])[1])
check("map 无裸盲区", "盲区" not in map_txt)
check("map 讲三个块", "系统块：CPU 类型、IP、保持范围、安全、通信写入限制" in map_txt)
check("map 讲代次边界", "V2.8 软件连 2.8 及更早的 CPU" in map_txt)
check("map 讲系统块不下载不生效",
      "只有将系统块下载至 CPU 时，IP 地址修改才能够生效" in map_txt)
check("map 讲 1024 是合计", "是 P 与 N 合起来 1024，不是各 1024" in map_txt)
check("map 讲判定先后", "DN0 -> DN1" in map_txt)
check("map 讲 DN2 与 DN3 互斥", "DN2 与 DN3 互斥" in map_txt)

mix = [row(runstate="RUN", obj="设备S"), row(edges="1500", obj="设备X")]
f_mix, b_mix, _ = run(mix)
out_mix = dn.render(f_mix, b_mix, [1, 2])
check("WARN 排在 ERROR 之后",
      out_mix.index("[WARN]") > out_mix.index("[ERROR]"), out_mix[:160])
check("render 头部有行数", "核对 2 行" in out_mix)
check("render 有边界节", "边界：" in out_mix)
check("有问题时不写「这一条链是通的」", "这一条链是通的" not in out_mix)
f_b, b_b, _ = run([row(edges="1500"), row(result="还没试")])
check("render 讲判不了不是通过", "不是通过" in dn.render(f_b, b_b, [1, 2]))
check("干净时才写「这一条链是通的」",
      "这一条链是通的" in dn.render([], [], [{"_row": 1, "_obj": "x"}]))

# ================================================================ 8 demo
print("---- 8 demo ----")
p_demo = TMP / "demo.csv"
code_demo, out_demo = run_main(["demo"])
check("demo 退 0", code_demo == 0)
p_demo.write_text(out_demo, encoding="utf-8")
rs_demo, err_demo = dn.load_rows(p_demo)
check("demo 能读", err_demo == "" and len(rs_demo) == 29, err_demo)
f_demo, b_demo = dn.check(rs_demo)
check("demo 二十四条问题", len(f_demo) == 24, str(len(f_demo)))
check("demo 五条判不了", len(b_demo) == 5, str(len(b_demo)))
demo_codes = {x["code"] for x in f_demo}
check("demo 十条码全覆盖", demo_codes == set(dn.CHECK_CODES),
      str(sorted(set(dn.CHECK_CODES) - demo_codes)))
check("demo 只有 DN7 是 WARN",
      {x["code"] for x in f_demo if x["severity"] == "WARN"} == {"DN7"})
check("demo 退 1", run_main(["check", str(p_demo)])[0] == 1)
check("demo 表头十五列", dn._DEMO_HEADER.split(",") == COLS,
      str(dn._DEMO_HEADER))
check("demo 每行十五格", all(len(r) == 15 for r in dn._demo_rows()))

# ================================================================ 9 读表
print("---- 9 读表 ----")
alias = ["设备", "版本", "固件", "CPU类型", "勾了哪些块", "改没改", "电脑IP",
         "PLC的IP", "以太网灯", "边沿个数", "CPU状态", "来源", "现象", "判断", "补充"]
f_a, b_a, err_a = run([row()], header=alias)
check("别名表头能读", err_a == "" and f_a == [], err_a)
p_gbk = TMP / "gbk.csv"
p_gbk.write_bytes(csv_text([row(edges="1500")]).encode("gbk"))
rs_g, err_g = dn.load_rows(p_gbk)
check("gbk 能读", err_g == "" and len(rs_g) == 1, err_g)
p_bom = TMP / "bom.csv"
p_bom.write_bytes(b"\xef\xbb\xbf" + csv_text([row()]).encode("utf-8"))
rs_b, err_b = dn.load_rows(p_bom)
check("BOM 能读", err_b == "" and len(rs_b) == 1, err_b)
p_empty = TMP / "empty.csv"
p_empty.write_text("", encoding="utf-8")
check("空文件报没内容", "没有内容" in dn.load_rows(p_empty)[1])
p_head = TMP / "head.csv"
p_head.write_text(",".join(COLS) + "\n", encoding="utf-8")
check("只有表头报没数据行", "没有数据行" in dn.load_rows(p_head)[1])
rs_noobj, _e = dn.load_rows(write([row(obj="")]))
check("空对象名兜底用行号", rs_noobj[0]["_obj"] == "1", str(rs_noobj[0]["_obj"]))

# ================================================================ 10 文档与编码
print("---- 10 文档与编码 ----")
check("文档讲两代软件的连接边界",
      "STEP7-Micro/WIN SMART V2.8 能够连接到 2.8 及更早版本的 CPU" in DOC)
check("文档讲同一时刻只能连一台 CPU", "同一时刻只能有一个 Micro/WIN SMART" in DOC)
check("文档讲三个块各自管什么", "系统块不是「顺手带上的」" in DOC)
check("文档讲系统块不下载不生效",
      "只有将系统块下载至 CPU 时，IP 地址修改才能够生效" in DOC)
check("文档讲 LINK 灯", "此灯常亮表示以太网连接成功" in DOC)
check("文档讲网络 ID 是前三个八位字节",
      "网络 ID 为 IP 地址的前三个八位字节" in DOC)
check("文档讲 1-254 与 0/255", "1-254" in DOC and "避免 0 和 255" in DOC)
check("文档讲预置 IP", "192.168.2.1" in DOC)
check("文档讲 1024 个 P/N",
      "1024个上升沿P或下降沿捕捉N指令资源" in DOC)
check("文档讲上传可能不完整",
      "不推荐使用上传的程序" in DOC)
check("文档保留原页笔误并注明", "照抄不改" in DOC)
check("文档有十条码表", all(f"| {c} |" in DOC for c in dn.CHECK_CODES))
check("文档有来源表", "## 来源" in DOC)
check("文档有边界节", "## 九、不判什么" in DOC)
check("文档讲 DN2 与 DN3 互斥", "DN2 与 DN3 互斥" in DOC)
check("脚本无盘符绝对路径", "C:\\" not in SRC and "C:/" not in SRC)
check("脚本是纯 LF",
      (ROOT / "scripts" / "download_upload_check.py").read_bytes().count(b"\r\n") == 0)
check("参考页是 CRLF",
      (ROOT / "references" / "download-upload.md").read_bytes().count(b"\r\n") > 0)
check("参考页是 CRLF 到底",
      (ROOT / "references" / "download-upload.md").read_bytes().count(b"\r\n")
      == (ROOT / "references" / "download-upload.md").read_bytes().count(b"\n"))
check("脚本不写文件", "write_text" not in SRC and "write_bytes" not in SRC)
check("脚本不联网", "urllib" not in SRC and "requests" not in SRC
      and "socket" not in SRC)
check("SEEN 覆盖到九条以上", len(SEEN) >= 9, str(sorted(SEEN)))

# ================================================================ 汇总
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
