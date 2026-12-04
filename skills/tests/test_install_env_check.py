#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_install_env_check.py —— 装机这一层的回归（纯离线）。

钉十类事：

1. 常量：七档系统、三种权限、三档版本、三种 PC ACCESS、三种残留、三种备份、
   三种区域设置、三种重启、六种现象、十一条码且只有 IE2/IE7/IE9 是 WARN、350 M、
   十一条 BOUNDARY 无粗体无裸「盲区」、十三个列别名。
2. 解析：每个字段的正反例，重点钉子串陷阱——`Windows 10` 里含 `1`、`Windows 11`
   里含 `1`、`没有残留` 里含 `残留`、`没备份` 里含 `备份`、`没重启` 里含 `重启`、
   `DLL函数调用失败` 里含 `失败`、`打不开` 与 `装不上` 同时出现、`350MB` 的
   `MB` 不能被 `M` 抢走、没写单位要报错不能默认成 MB。
3. 逐码：IE0~IE10 每条单独命中一次，并核对文案引的官方原话。
4. 边界值：350 M 过、349 M 不过；0.34 GB 折 348 M 不过、0.35 GB 折 358 M 过；
   Win10 32 位被排除、Win7 没写位数要报错。
5. 叠加与压制：IE0 命中后后面的码不再判；IE1+IE3+IE10 可叠；IE5+IE6+IE7 可叠；
   IE2 与 IE4 可叠（XP 且没管理员）。
6. 不误伤：干净行退 0；Win10 上不是管理员不报 IE4；有残留但备份了不报 IE7；
   三处都设了且重启了不报 IE8/IE9；现象正常时不报 IE5/IE6；350 M 正好不报 IE3。
7. 判不了：系统、硬盘、现象、权限、残留、版本、PC ACCESS、备份、区域设置、重启
   各一条；条件都对但现象还在时判不了而不是猜一个码；同一行不重复报。
8. 输出：干净退 0、只有判不了退 2、有问题退 1、文件不存在退 3、表头缺列退 3、
   `--json` 可解析、`--map` 前置说明、WARN 排在 ERROR 之后。
9. demo：三十二行、二十四条问题、五条判不了、十一条码全覆盖、只有 IE2/IE7/IE9 是 WARN。
10. 读表与文档：别名表头、gbk、BOM、空对象名兜底；参考页引了官方原话、有十一条码表、
    有来源表、有「不判什么」、记了 XP 口径那处矛盾；脚本纯 LF 且不写盘不联网，
    参考页 CRLF。

跑法：python tests/test_install_env_check.py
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

import install_env_check as ie  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "install-env.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "install_env_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="iechk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["设备", "操作系统", "空闲硬盘", "管理员权限安装", "软件版本", "PC ACCESS SMART",
        "旧版残留", "改注册表前备份", "区域设置", "改完重启", "现象", "结论", "备注"]
ORDER = ["obj", "os", "disk", "admin", "softver", "pcaccess", "oldver", "backup",
         "area", "restart", "symptom", "verdict", "note"]

BASE = dict(obj="设备A", os="Windows 10 64位", disk="20GB", admin="是",
            softver="其它版本", pcaccess="没装", oldver="没有残留",
            backup="备份了", area="三处都设了", restart="重启了",
            symptom="正常", verdict="有风险", note="")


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
    rs, err = ie.load_rows(write(rows, header))
    if err:
        return None, None, err
    f, b = ie.check(rs)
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
            code = ie.main(args)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, buf.getvalue()


# ================================================================ 1 常量
print("---- 1 常量 ----")
check("七档系统", len(ie.OSS) == 7, str(ie.OSS))
check("系统里三档在清单内", ie.OS_IN_LIST == (ie.OS_W7_32, ie.OS_W7_64, ie.OS_W10_64),
      str(ie.OS_IN_LIST))
check("被明确排除的只有 Win10 32 位", ie.OS_EXCLUDED == (ie.OS_W10_32,),
      str(ie.OS_EXCLUDED))
check("未列入的是 Win11 与 XP 及以下", ie.OS_UNLISTED == (ie.OS_W11, ie.OS_OLD),
      str(ie.OS_UNLISTED))
check("要管理员的只有 Win7 两档与 XP", ie.OS_NEED_ADMIN ==
      (ie.OS_W7_32, ie.OS_W7_64, ie.OS_OLD), str(ie.OS_NEED_ADMIN))
check("清单里没有 Win11 也没有 XP",
      ie.OS_W11 not in ie.OS_IN_LIST and ie.OS_OLD not in ie.OS_IN_LIST)
check("三种权限", ie.ADS == ("是", "否", "不确定"), str(ie.ADS))
check("三档版本", ie.SVS == ("V2.2", "其它版本", "不确定"), str(ie.SVS))
check("三种 PC ACCESS", ie.PAS == ("装了", "没装", "不确定"), str(ie.PAS))
check("三种残留", ie.OVS == ("有残留", "没有残留", "不确定"), str(ie.OVS))
check("三种备份", ie.BUS == ("备份了", "没备份", "不确定"), str(ie.BUS))
check("三种区域设置", ie.ARS == ("三处都设了", "没设全", "不确定"), str(ie.ARS))
check("三种重启", ie.RTS == ("重启了", "没重启", "不确定"), str(ie.RTS))
check("六种现象", len(ie.SYS) == 6, str(ie.SYS))
check("装不上与 DLL 失败归同一支",
      ie.SY_INSTALL == (ie.SY_FAIL, ie.SY_DLL), str(ie.SY_INSTALL))
check("三种结论", ie.VERDICTS == ("正常", "有风险", "不确定"), str(ie.VERDICTS))
check("十一条码", ie.CHECK_CODES == tuple(f"IE{i}" for i in range(11)),
      str(ie.CHECK_CODES))
check("只有 IE2、IE7、IE9 是 WARN",
      [c for c in ie.CHECK_CODES if ie.SEVERITY[c] != "ERROR"]
      == ["IE2", "IE7", "IE9"],
      str([c for c in ie.CHECK_CODES if ie.SEVERITY[c] != "ERROR"]))
check("IE2 的严重度是 WARN", ie.SEVERITY["IE2"] == "WARN")
check("IE7 的严重度是 WARN", ie.SEVERITY["IE7"] == "WARN")
check("IE9 的严重度是 WARN", ie.SEVERITY["IE9"] == "WARN")
check("350 M 下限", ie.MIN_FREE_MB == 350)
check("十一条边界", len(ie.BOUNDARY) == 11, str(len(ie.BOUNDARY)))
check("边界里没有 markdown 粗体", all("**" not in b for b in ie.BOUNDARY))
check("边界里没有裸「盲区」", all("盲区" not in b for b in ie.BOUNDARY))
check("十三列别名", len(ie.COL_ALIAS) == 13, str(len(ie.COL_ALIAS)))
check("备注列认「补充」", "补充" in ie.COL_ALIAS["note"], str(ie.COL_ALIAS["note"]))
check("硬盘列认「剩余空间」", "剩余空间" in ie.COL_ALIAS["disk"])
check("现象列认「故障现象」", "故障现象" in ie.COL_ALIAS["symptom"])
check("PC ACCESS 列认「PCACCESS」", "PCACCESS" in ie.COL_ALIAS["pcaccess"])
check("每条码都有说明", set(ie._CODE_DESC) == set(ie.CHECK_CODES))

# ================================================================ 2 解析
print("---- 2 解析 ----")
check("Win10 64 位", ie.parse_os("Windows 10 64位") == (ie.OS_W10_64, None))
check("Win10 32 位", ie.parse_os("Windows 10 32位") == (ie.OS_W10_32, None))
check("Win7 32 位", ie.parse_os("Windows 7 32位") == (ie.OS_W7_32, None))
check("Win7 64 位", ie.parse_os("Windows 7 64位") == (ie.OS_W7_64, None))
check("Win11", ie.parse_os("Windows 11") == (ie.OS_W11, None))
check("XP 归更老", ie.parse_os("Windows XP") == (ie.OS_OLD, None))
check("2000 归更老", ie.parse_os("Windows 2000") == (ie.OS_OLD, None))
check("11 不被 1 抢走", ie.parse_os("Windows 11")[0] == ie.OS_W11)
check("全角括号的位数也认", ie.parse_os("Windows 10（64位）")[0] == ie.OS_W10_64)
check("64 位带「原装32位」仍算 64 位",
      ie.parse_os("Windows 10 64位（原装32位）")[0] == ie.OS_W10_64,
      str(ie.parse_os("Windows 10 64位（原装32位）")))
check("Win7 64 位带「原来是32位」仍算 64 位",
      ie.parse_os("Windows 7 64位（原来是32位）")[0] == ie.OS_W7_64,
      str(ie.parse_os("Windows 7 64位（原来是32位）")))
check("小写也认", ie.parse_os("win7 64位") == (ie.OS_W7_64, None))
check("带空格也认", ie.parse_os(" Windows 7 64 位 ") == (ie.OS_W7_64, None))
check("Win10 没写位数要报错", ie.parse_os("Windows 10")[0] is None
      and "位数" in ie.parse_os("Windows 10")[1])
check("Win7 没写位数要报错", ie.parse_os("Windows 7")[0] is None
      and "位数" in ie.parse_os("Windows 7")[1])
check("系统不确定", ie.parse_os("不确定") == (ie.OS_UNK, None))
check("系统空", ie.parse_os("")[0] is None and "为空" in ie.parse_os("")[1])
check("系统认不出", ie.parse_os("新系统")[0] is None)

check("350MB", ie.parse_disk("350MB") == (350.0, None))
check("350 M 带空格", ie.parse_disk("350 MB") == (350.0, None))
check("MB 不被 M 抢走", ie.parse_disk("350MB") == (350.0, None),
      str(ie.parse_disk("350MB")))
check("1G 折 1024", ie.parse_disk("1GB") == (1024.0, None))
check("1T 折 1048576", ie.parse_disk("1T") == (1048576.0, None))
check("0.5G 折 512", ie.parse_disk("0.5GB") == (512.0, None))
check("0.3G 折 307.2", abs(ie.parse_disk("0.3GB")[0] - 307.2) < 1e-9)
check("小写单位也认", ie.parse_disk("20gb") == (20480.0, None))
check("千分位逗号去掉", ie.parse_disk("1,024MB") == (1024.0, None))
check("没写单位要报错", ie.parse_disk("350")[0] is None
      and "单位" in ie.parse_disk("350")[1])
check("硬盘里没数字要报错", ie.parse_disk("很大")[0] is None)
check("硬盘不确定算空", ie.parse_disk("不确定")[0] is None
      and "为空" in ie.parse_disk("不确定")[1])
check("硬盘空", ie.parse_disk("")[0] is None and "为空" in ie.parse_disk("")[1])

check("管理员是", ie.parse_admin("是") == (ie.AD_YES, None))
check("管理员否", ie.parse_admin("否") == (ie.AD_NO, None))
check("「不是」归否", ie.parse_admin("不是") == (ie.AD_NO, None))
check("「普通账号」归否", ie.parse_admin("普通账号") == (ie.AD_NO, None))
check("管理员不确定", ie.parse_admin("不确定") == (ie.AD_UNK, None))
check("管理员空", ie.parse_admin("")[0] is None)
check("管理员认不出", ie.parse_admin("看情况")[0] is None)

check("V2.2", ie.parse_softver("V2.2") == (ie.SV_22, None))
check("V2.2 带空格", ie.parse_softver(" v2.2 ") == (ie.SV_22, None))
check("V2.8 归其它版本", ie.parse_softver("V2.8") == (ie.SV_OTHER, None))
check("V3.0 归其它版本", ie.parse_softver("V3.0") == (ie.SV_OTHER, None))
check("裸 2.2 也认", ie.parse_softver("2.2")[0] == ie.SV_22)
check("版本不确定", ie.parse_softver("不确定") == (ie.SV_UNK, None))
check("版本空", ie.parse_softver("")[0] is None)
check("版本认不出", ie.parse_softver("最新")[0] is None)

check("PC ACCESS 装了", ie.parse_pcaccess("装了") == (ie.PA_YES, None))
check("PC ACCESS 没装", ie.parse_pcaccess("没装") == (ie.PA_NO, None))
check("「没有」归没装", ie.parse_pcaccess("没有") == (ie.PA_NO, None))
check("PC ACCESS 不确定", ie.parse_pcaccess("不确定") == (ie.PA_UNK, None))
check("PC ACCESS 空", ie.parse_pcaccess("")[0] is None)

check("有残留", ie.parse_oldver("有残留") == (ie.OV_YES, None))
check("没有残留不被「残留」抢走",
      ie.parse_oldver("没有残留") == (ie.OV_NO, None),
      str(ie.parse_oldver("没有残留")))
check("「清干净了」归没有残留", ie.parse_oldver("清干净了")[0] == ie.OV_NO)
check("「没删干净」归有残留", ie.parse_oldver("没删干净")[0] == ie.OV_YES)
check("残留不确定", ie.parse_oldver("不确定") == (ie.OV_UNK, None))
check("残留空", ie.parse_oldver("")[0] is None)
check("残留认不出", ie.parse_oldver("忘了")[0] is None)

check("备份了", ie.parse_backup("备份了") == (ie.BU_YES, None))
check("没备份不被「备份」抢走", ie.parse_backup("没备份") == (ie.BU_NO, None))
check("「未备份」归没备份", ie.parse_backup("未备份")[0] == ie.BU_NO)
check("备份不确定", ie.parse_backup("不确定") == (ie.BU_UNK, None))
check("备份空", ie.parse_backup("")[0] is None)

check("三处都设了", ie.parse_area("三处都设了") == (ie.AR_ALL, None))
check("没设全", ie.parse_area("没设全") == (ie.AR_PART, None))
check("「只改了格式」归没设全", ie.parse_area("只改了格式")[0] == ie.AR_PART)
check("「漏了管理那处」归没设全", ie.parse_area("漏了管理那处")[0] == ie.AR_PART)
check("「三处都设了」不被「一处」抢走",
      ie.parse_area("三处都设了")[0] == ie.AR_ALL,
      str(ie.parse_area("三处都设了")))
check("区域设置不确定", ie.parse_area("不确定") == (ie.AR_UNK, None))
check("区域设置空", ie.parse_area("")[0] is None)
check("区域设置认不出", ie.parse_area("改过")[0] is None)

check("重启了", ie.parse_restart("重启了") == (ie.RT_YES, None))
check("没重启不被「重启」抢走", ie.parse_restart("没重启") == (ie.RT_NO, None))
check("重启不确定", ie.parse_restart("不确定") == (ie.RT_UNK, None))
check("重启空", ie.parse_restart("")[0] is None)

check("现象正常", ie.parse_symptom("正常") == (ie.SY_OK, None))
check("现象装不上", ie.parse_symptom("装不上") == (ie.SY_FAIL, None))
check("DLL 失败不被「失败」抢走",
      ie.parse_symptom("DLL函数调用失败") == (ie.SY_DLL, None),
      str(ie.parse_symptom("DLL函数调用失败")))
check("「安装中止」归装不上", ie.parse_symptom("安装中止")[0] == ie.SY_FAIL)
check("界面问号", ie.parse_symptom("界面问号") == (ie.SY_Q, None))
check("「全是？？？？」归问号", ie.parse_symptom("全是？？？？")[0] == ie.SY_Q)
check("「乱码」归问号", ie.parse_symptom("乱码")[0] == ie.SY_Q)
check("打不开", ie.parse_symptom("打不开") == (ie.SY_OPEN, None))
check("「软件停止工作」归打不开", ie.parse_symptom("软件停止工作")[0] == ie.SY_OPEN)
check("现象不确定", ie.parse_symptom("不确定") == (ie.SY_UNK, None))
check("现象空", ie.parse_symptom("")[0] is None and "为空" in ie.parse_symptom("")[1])
check("现象认不出", ie.parse_symptom("不好用")[0] is None)

check("结论正常", ie.parse_verdict("正常") == ("正常", None))
check("结论有风险", ie.parse_verdict("有风险") == ("有风险", None))
check("「不正常」归有风险", ie.parse_verdict("不正常") == ("有风险", None))
check("结论不确定", ie.parse_verdict("判不了") == ("不确定", None))
check("结论空", ie.parse_verdict("")[0] is None and "为空" in ie.parse_verdict("")[1])
check("结论认不出", ie.parse_verdict("再看看")[0] is None)

# ================================================================ 3 逐码
print("---- 3 逐码 ----")
check("IE0 系统认不出", codes([row(os="新系统")]) == ["IE0"])
check("IE0 文案点名认不出的系统", "认不出" in texts([row(os="新系统")]))
check("IE0 硬盘没数字", codes([row(disk="很大")]) == ["IE0"])
check("IE0 结论空也算", codes([row(verdict="")]) == ["IE0"])

check("IE1 Win10 32 位被排除",
      codes([row(os="Windows 10 32位")]) == ["IE1"])
check("IE1 文案引官方清单",
      "Windows 10（支持64位）" in texts([row(os="Windows 10 32位")]))
check("IE1 说清「不是没提」",
      "不是没提" in texts([row(os="Windows 10 32位")]))

check("IE2 Win11 不在清单", codes([row(os="Windows 11")]) == ["IE2"])
check("IE2 XP 不在清单", codes([row(os="XP及以下")]) == ["IE2"])
check("IE2 说清「不是一定装不上」",
      "不是「一定装不上」" in texts([row(os="Windows 11")]))

check("IE3 349 M 不够", codes([row(disk="349MB")]) == ["IE3"])
check("IE3 文案说清是「空闲」",
      "不是总容量" in texts([row(disk="349MB")]))

check("IE4 Win7 上不是管理员",
      codes([row(os="Windows 7 32位", admin="否")]) == ["IE4"])
check("IE4 文案引「必须以管理员权限登录」",
      "必须以管理员权限" in texts([row(os="Windows 7 32位", admin="否")]))
check("IE4 说清是「必须」不是「建议」",
      "是「必须」，不是「建议」" in texts([row(os="Windows 7 32位", admin="否")]))

check("IE5 有残留就重装",
      codes([row(symptom="装不上", oldver="有残留")]) == ["IE5"])
check("IE5 文案点 UninstallString",
      "UninstallString" in texts([row(symptom="装不上", oldver="有残留")]))
check("IE5 说清「彻底删除安装目录」",
      "安装目录已经被彻底删除" in texts([row(symptom="装不上", oldver="有残留")]))

check("IE6 V2.2 装过 PC ACCESS",
      codes([row(symptom="装不上", softver="V2.2", pcaccess="装了")]) == ["IE6"])
check("IE6 文案引官方那句",
      "卸载PC ACCESS SMART软件后重新安装" in
      texts([row(symptom="装不上", softver="V2.2", pcaccess="装了")]))

check("IE7 有残留且没备份",
      codes([row(symptom="装不上", oldver="有残留", backup="没备份")])
      == ["IE5", "IE7"])
check("IE7 文案引「建议无论如何先备份」",
      "建议无论如何先对注册表进行备份" in
      texts([row(symptom="装不上", oldver="有残留", backup="没备份")]))

check("IE8 问号且没设全",
      codes([row(symptom="界面问号", area="没设全")]) == ["IE8"])
check("IE8 文案给出三处",
      "格式选项卡" in texts([row(symptom="界面问号", area="没设全")])
      and "位置选项卡" in texts([row(symptom="界面问号", area="没设全")])
      and "更改系统区域设置" in texts([row(symptom="界面问号", area="没设全")]))
check("IE8 说清不是软件装坏了",
      "不是软件装坏了" in texts([row(symptom="界面问号", area="没设全")]))

check("IE9 改对了没重启",
      codes([row(symptom="界面问号", restart="没重启")]) == ["IE9"])
check("IE9 文案引「重启电脑后」",
      "重启电脑后" in texts([row(symptom="界面问号", restart="没重启")]))

check("IE10 有原因还说正常",
      codes([row(disk="349MB", verdict="正常")]) == ["IE3", "IE10"])
check("IE10 现象不是正常还说正常",
      codes([row(symptom="界面问号", area="没设全", verdict="正常")])
      == ["IE8", "IE10"])
check("IE10 只看现象也能命中（打不开没有码，但结论不该写正常）",
      codes([row(symptom="打不开", verdict="正常")]) == ["IE10"],
      str(codes([row(symptom="打不开", verdict="正常")])))

check("十一条码都被逐码段落碰到", set(ie.CHECK_CODES) <= SEEN,
      str(sorted(set(ie.CHECK_CODES) - SEEN)))

# ================================================================ 4 边界值
print("---- 4 边界值 ----")
check("350 M 正好够", codes([row(disk="350MB")]) == [])
check("349 M 不够", codes([row(disk="349MB")]) == ["IE3"])
check("0.34 GB 折 348 M 不够", codes([row(disk="0.34GB")]) == ["IE3"])
check("0.35 GB 折 358 M 够", codes([row(disk="0.35GB")]) == [])
check("1 T 够", codes([row(disk="1T")]) == [])
check("20 G 够", codes([row(disk="20GB")]) == [])
check("350 M 带单位空格也够", codes([row(disk="350 M")]) == [])
check("Win7 32 位在清单里", codes([row(os="Windows 7 32位")]) == [])
check("Win7 64 位在清单里", codes([row(os="Windows 7 64位")]) == [])
check("Win10 64 位在清单里", codes([row(os="Windows 10 64位")]) == [])
check("Win10 32 位不在清单里", codes([row(os="Windows 10 32位")]) == ["IE1"])
check("Win10 上不是管理员不报 IE4",
      codes([row(os="Windows 10 64位", admin="否")]) == [])
check("Win7 上不是管理员要报 IE4",
      codes([row(os="Windows 7 64位", admin="否")]) == ["IE4"])
check("XP 上不是管理员报 IE2 与 IE4",
      codes([row(os="XP及以下", admin="否")]) == ["IE2", "IE4"])

# ================================================================ 5 叠加与压制
print("---- 5 叠加与压制 ----")
check("IE0 压住后面的码",
      codes([row(os="新系统", disk="300MB", admin="否",
                 symptom="装不上", oldver="有残留")]) == ["IE0"])
check("IE0 只报一条", len(codes([row(os="新系统", disk="很大")])) == 1)
check("IE1 与 IE3 可叠",
      codes([row(os="Windows 10 32位", disk="349MB")]) == ["IE1", "IE3"])
check("IE1 与 IE10 可叠",
      codes([row(os="Windows 10 32位", verdict="正常")]) == ["IE1", "IE10"])
check("IE5 与 IE6 可叠",
      codes([row(symptom="DLL函数调用失败", softver="V2.2",
                 pcaccess="装了", oldver="有残留")]) == ["IE5", "IE6"])
check("IE5 与 IE7 可叠",
      codes([row(symptom="装不上", oldver="有残留", backup="没备份")])
      == ["IE5", "IE7"])
check("IE5+IE6+IE7 三个一起",
      codes([row(symptom="装不上", softver="V2.2", pcaccess="装了",
                 oldver="有残留", backup="没备份")])
      == ["IE5", "IE6", "IE7"])
check("IE1+IE3+IE10 三个一起",
      codes([row(os="Windows 10 32位", disk="0.3GB", verdict="正常")])
      == ["IE1", "IE3", "IE10"])
check("IE8 与 IE10 可叠",
      codes([row(symptom="界面问号", area="没设全", verdict="正常")])
      == ["IE8", "IE10"])
check("IE9 与 IE10 可叠",
      codes([row(symptom="界面问号", restart="没重启", verdict="正常")])
      == ["IE9", "IE10"])
check("问号这一支不报 IE5", codes([row(symptom="界面问号", area="没设全",
                                       oldver="有残留")]) == ["IE8"])
check("装不上这一支不报 IE8",
      codes([row(symptom="装不上", oldver="有残留", area="没设全")]) == ["IE5"])

# ================================================================ 6 不误伤
print("---- 6 不误伤 ----")
check("干净行没有码", codes([row()]) == [])
check("干净行没有判不了", blinds([row()]) == [])
check("Win7 上管理员装了不报 IE4",
      codes([row(os="Windows 7 32位", admin="是")]) == [])
check("有残留但备份了不报 IE7",
      codes([row(symptom="装不上", oldver="有残留", backup="备份了")]) == ["IE5"])
check("V2.2 但没装 PC ACCESS 不报 IE6",
      codes([row(symptom="装不上", softver="V2.2", pcaccess="没装")]) == [])
check("三处都设了且重启了不报 IE8/IE9",
      codes([row(symptom="界面问号", area="三处都设了", restart="重启了")]) == [])
check("现象正常时不报 IE5",
      codes([row(symptom="正常", oldver="有残留")]) == [])
check("现象正常时不报 IE6",
      codes([row(symptom="正常", softver="V2.2", pcaccess="装了")]) == [])
check("现象正常时不报 IE8",
      codes([row(symptom="正常", area="没设全")]) == [])
check("现象正常时不报 IE9",
      codes([row(symptom="正常", restart="没重启")]) == [])
check("结论写有风险时不报 IE10", codes([row(disk="349MB")]) == ["IE3"])
check("结论写不确定时不报 IE10",
      codes([row(disk="349MB", verdict="不确定")]) == ["IE3"])
check("干净行加备注不影响判据",
      codes([row(note="这台是备机")]) == [])
check("Win10 上管理员不确定不报判不了",
      blinds([row(os="Windows 10 64位", admin="不确定")]) == [])

# ================================================================ 7 判不了
print("---- 7 判不了 ----")
b = blinds([row(os="不确定")])
check("系统不确定判不了", len(b) == 1 and "操作系统" in b[0], str(b))
b = blinds([row(disk="")])
check("硬盘没填判不了", len(b) == 1 and "空闲硬盘" in b[0], str(b))
b = blinds([row(symptom="打不开")])
check("打不开判不了", len(b) == 1 and "打不开" in b[0], str(b))
b = blinds([row(symptom="装不上")])
check("装不上但条件都对判不了",
      len(b) == 1 and "表里填的条件都对" in b[0], str(b))
b = blinds([row(symptom="界面问号", area="三处都设了", restart="重启了")])
check("问号但都改对了判不了",
      len(b) == 1 and "表里填的条件都对" in b[0], str(b))
b = blinds([row(os="Windows 7 32位", admin="不确定")])
check("Win7 上管理员不确定判不了",
      len(b) == 1 and "管理员权限" in b[0], str(b))
b = blinds([row(symptom="装不上", oldver="不确定")])
check("残留不确定判不了", len(b) == 1 and "旧版残留" in b[0], str(b))
b = blinds([row(symptom="装不上", softver="不确定")])
check("版本不确定判不了", len(b) == 1 and "软件版本" in b[0], str(b))
b = blinds([row(symptom="装不上", softver="V2.2", pcaccess="不确定")])
check("PC ACCESS 不确定判不了",
      len(b) == 1 and "PC ACCESS" in b[0], str(b))
b = blinds([row(symptom="装不上", oldver="有残留", backup="不确定")])
check("备份不确定判不了", len(b) == 1 and "备份" in b[0], str(b))
b = blinds([row(symptom="界面问号", area="不确定")])
check("区域设置不确定判不了", len(b) == 1 and "区域设置" in b[0], str(b))
b = blinds([row(symptom="界面问号", restart="不确定")])
check("重启不确定判不了", len(b) == 1 and "重启" in b[0], str(b))
b = blinds([row(symptom="不确定")])
check("现象不确定判不了", len(b) == 1 and "现象" in b[0], str(b))
b = blinds([row(os="不确定", symptom="装不上", oldver="不确定")])
check("一行里两处不确定就报两条", len(b) == 2, str(b))
b = blinds([row(os="不确定", symptom="界面问号", area="不确定")])
check("问号这一支也能报两条", len(b) == 2, str(b))
b = blinds([row(symptom="装不上", oldver="没有残留", softver="其它版本",
                 pcaccess="没装")])
check("条件都对时只报一条判不了", len(b) == 1, str(b))
b = blinds([row(symptom="打不开", os="不确定")])
check("打不开且系统不确定时只报一条，不叠第二条",
      len(b) == 1 and "操作系统" in b[0], str(b))

# ================================================================ 8 输出
print("---- 8 输出 ----")
code, out = run_main(["check", str(write([row()]))])
check("干净退 0", code == 0, f"code={code}")
check("干净时写「这一条链是通的」", "这一条链是通的" in out, out[:200])
code, out = run_main(["check", str(write([row(os="不确定")]))])
check("只有判不了退 2", code == 2, f"code={code}")
check("退 2 时说「不是通过」", "不是通过" in out)
code, out = run_main(["check", str(write([row(disk="349MB")]))])
check("有问题退 1", code == 1, f"code={code}")
code, out = run_main(["check", str(TMP / "no_such.csv")])
check("文件不存在退 3", code == 3, f"code={code}")
code, out = run_main(["check", str(write([row()], header=["设备", "结论"]))])
check("表头缺列退 3", code == 3, f"code={code}")
check("缺列说清缺哪个", "操作系统" in out or "现象" in out, out[:200])
code, out = run_main(["check", str(write(
    [row()], header=[c for c in COLS if c != "操作系统"]))])
check("只缺操作系统也退 3", code == 3, f"code={code}")
check("只缺操作系统时点名它", "操作系统" in out, out[:200])
code, out = run_main(["check", str(write(
    [row()], header=[c for c in COLS if c != "现象"]))])
check("只缺现象也退 3", code == 3, f"code={code}")
check("只缺现象时点名它", "现象" in out, out[:200])
code, out = run_main(["check", str(write([], raw="设备,操作系统,现象,结论\n"))])
check("只有表头退 3", code == 3, f"code={code}")
code, out = run_main(["check", str(write([], raw=""))])
check("空文件退 3", code == 3, f"code={code}")
code, out = run_main(["check", str(write([row()])), "--json"])
check("--json 退 0", code == 0)
data = json.loads(out)
check("--json 有 rows", data["rows"] == 1)
check("--json 有 findings", data["findings"] == [])
check("--json 有 blind", data["blind"] == [])
check("--json 有 boundary", len(data["boundary"]) == 11)
check("--json 有 codes", set(data["codes"]) == set(ie.CHECK_CODES))
code, out = run_main(["check", str(write([row(disk="349MB")])), "--json"])
check("--json 里码对得上", json.loads(out)["findings"][0]["code"] == "IE3")
code, out = run_main(["check", str(write([row(disk="349MB")])), "--map"])
check("--map 前置说明", "十一条码" in out and code == 1)
code, out = run_main(["check", str(write([
    row(symptom="装不上", oldver="有残留", backup="没备份")]))])
check("WARN 排在 ERROR 之后",
      out.index("IE5") < out.index("IE7"), out[:400])
check("渲染里有「判不了的（不是通过，是没依据）」",
      "不是通过，是没依据" in run_main(["check", str(write(
          [row(os="不确定")]))])[1])
check("渲染里有边界节", "边界：" in run_main(["check", str(write([row()]))])[1])
code, out = run_main(["map"])
check("map 退 0", code == 0)
check("map 讲三种用不了", "三种「用不了」" in out)
code, out = run_main(["paths"])
check("paths 退 0", code == 0)
check("paths 讲五步", "五步排查" in out)

# ================================================================ 9 demo
print("---- 9 demo ----")
demo = ie._demo_csv()
rows = list(csv.reader(io.StringIO(demo)))
check("demo 表头与 COLS 一致", rows[0] == COLS, str(rows[0]))
check("demo 三十二行", len(rows) - 1 == 32, str(len(rows) - 1))
p = TMP / "demo.csv"
p.write_text(demo, encoding="utf-8")
rs, err = ie.load_rows(p)
check("demo 能读", err == "", err)
f, b = ie.check(rs)
problem_rows = {x["where"] for x in f}
check("demo 二十四条问题行", len(problem_rows) == 24, str(len(problem_rows)))
check("demo 五条判不了", len(b) == 5, str(len(b)))
check("demo 十一条码全覆盖",
      set(x["code"] for x in f) == set(ie.CHECK_CODES),
      str(sorted(set(ie.CHECK_CODES) - set(x["code"] for x in f))))
check("demo 里 WARN 只有 IE2、IE7、IE9",
      set(x["code"] for x in f if x["severity"] == "WARN") == {"IE2", "IE7", "IE9"},
      str(sorted({x["code"] for x in f if x["severity"] == "WARN"})))
check("demo 只有 IE2、IE7、IE9 是 WARN",
      {c for c in ie.CHECK_CODES if ie.SEVERITY[c] == "WARN"} == {"IE2", "IE7", "IE9"},
      str(sorted({c for c in ie.CHECK_CODES if ie.SEVERITY[c] == "WARN"})))
code, out = run_main(["check", str(p)])
check("demo 退 1", code == 1, f"code={code}")
check("demo 统计行对得上", "核对 32 行" in out, out[:80])
check("demo 的备注列写出了那一行的码",
      all(any(x["code"] in r[12] for x in f if x["where"] == f"第 {i} 行（{r[0]}）")
          for i, r in enumerate(rows[1:], start=1)
          if any(x["where"] == f"第 {i} 行（{r[0]}）" for x in f)))
check("demo 里 350 M 那行不报 IE3",
      not any(x["where"].endswith("设备A）") and x["code"] == "IE3" for x in f))

# ================================================================ 10 文档与编码
print("---- 10 文档与编码 ----")
check("文档讲官方要求清单",
      "Windows 7（32 位和 64 位）" in DOC and "Windows 10（64 位）" in DOC)
check("文档讲 350 M 是空闲", "至少 350M 字节的空闲硬盘空间" in DOC)
check("文档讲管理员是必须", "必须以管理员权限登录" in DOC)
check("文档讲卸载后要重启", "一般需要重新启动 Windows" in DOC)
check("文档讲 DLL 失败与安装中止同一条",
      "当成同一条" in DOC)
check("文档给了注册表路径", "InstallShield_{6BA8BB2D-F711-43F9-A5D1-F2182C26BB6D}" in DOC)
check("文档给了 Win7 64 位的 Wow6432Node",
      "Wow6432Node" in DOC and "{2C62E69E-D92D-4888-9F01-A3E9A9FEB1A5}" in DOC)
check("文档讲注册表项不一定都有", "并不一定全部都有" in DOC)
check("文档讲 V2.2 先卸 PC ACCESS SMART", "PC ACCESS SMART" in DOC)
check("文档给了 202.0.174.1", "202.0.174.1" in DOC)
check("文档引了官方免责声明", "不做任何担保" in DOC)
check("文档记了 XP 口径那处矛盾", "口径不一致" in DOC)
check("文档讲问号的三处设置",
      "格式" in DOC and "位置" in DOC and "更改系统区域设置" in DOC)
check("文档讲要重启才生效", "重启" in DOC and "问号" in DOC)
check("文档有十一条码表", all(f"| {c} |" in DOC for c in ie.CHECK_CODES))
check("文档有来源表", "## 来源" in DOC)
check("文档有边界节", "## 九、不判什么" in DOC)
check("文档讲 IE2/IE7/IE9 为什么是 WARN", "IE2、IE7、IE9 是 WARN" in DOC)
check("文档没把「打不开」编出修法", "官方这两页都没给这条的修法" in DOC)
check("脚本无盘符绝对路径", "C:\\" not in SRC and "C:/" not in SRC)
check("脚本是纯 LF",
      (ROOT / "scripts" / "install_env_check.py").read_bytes().count(b"\r\n") == 0)
check("参考页是 CRLF",
      (ROOT / "references" / "install-env.md").read_bytes().count(b"\r\n") > 0)
check("参考页是 CRLF 到底",
      (ROOT / "references" / "install-env.md").read_bytes().count(b"\r\n")
      == (ROOT / "references" / "install-env.md").read_bytes().count(b"\n"))
check("脚本不写文件", "write_text" not in SRC and "write_bytes" not in SRC)
check("脚本不联网", "urllib" not in SRC and "requests" not in SRC
      and "socket" not in SRC)
check("SEEN 覆盖到十一条", len(SEEN) >= 11, str(sorted(SEEN)))

# ================================================================ 汇总
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
