#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""user_lib_check.py —— 用户自定义指令库：.smartlib 建不出来、看不见、调不动。

离线只读。读一张现场表（CSV），判「右键点了创建库没反应 / 提示成功但指令树里没有 /
改了个版本原来的库不见了」这条链断在哪一环。

唯一依据：官方《用户自定义指令库》materialaggregation_139（2025-12-10）。

用法：
  python scripts/user_lib_check.py map
  python scripts/user_lib_check.py paths
  python scripts/user_lib_check.py demo
  python scripts/user_lib_check.py check 建库表.csv

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但判不了 / 3 输入错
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


import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path

# ---------------------------------------------------------------- 常量

ADMIN_YES = "以管理员身份运行"
ADMIN_NO = "普通双击"
ADMIN_UNK = "不确定"
ADMINS = (ADMIN_YES, ADMIN_NO, ADMIN_UNK)

PROJ_ORIG = "建库的原始项目"
PROJ_CALL = "调用库的项目"
PROJ_NEW = "新建的空项目"
PROJ_UNK = "不确定"
PROJS = (PROJ_ORIG, PROJ_CALL, PROJ_NEW, PROJ_UNK)

BLK_SUB = "只有子程序"
BLK_INT = "只有中断程序"
BLK_BOTH = "子程序加中断程序"
BLK_MAIN = "含主程序"
BLK_UNK = "不确定"
BLKS = (BLK_SUB, BLK_INT, BLK_BOTH, BLK_MAIN, BLK_UNK)

FOLDER_SAME = "一致"
FOLDER_DIFF = "不一致"
FOLDER_UNK = "没核对"
FOLDERS = (FOLDER_SAME, FOLDER_DIFF, FOLDER_UNK)

REFRESH_YES = "重开过软件"
REFRESH_NO = "没重开"
REFRESH_NA = "没动过"
REFRESH_UNK = "不确定"
REFRESHES = (REFRESH_YES, REFRESH_NO, REFRESH_NA, REFRESH_UNK)

USE_OK = "关掉原项目后新开项目"
USE_INPLACE = "还在原项目里直接调用"
USE_UNK = "不确定"
USES = (USE_OK, USE_INPLACE, USE_UNK)

VADDR_SYM = "全部符号寻址"
VADDR_ABS = "有绝对地址"
VADDR_NONE = "库里不碰V区"
VADDR_UNK = "不确定"
VADDRS = (VADDR_SYM, VADDR_ABS, VADDR_NONE, VADDR_UNK)

REV_BACKUP = "先备份再给新版本号"
REV_OVERWRITE = "同名同位置直接重建"
REV_NA = "没改过版"
REV_UNK = "不确定"
REVS = (REV_BACKUP, REV_OVERWRITE, REV_NA, REV_UNK)

RES_OK = "一切正常"
RES_FAIL = "创建不出来"
RES_HIDE = "创建成功但项目树看不见"
RES_COMPILE = "能看见但编译报错"
RES_NOTYET = "还没试"
RES_UNK = "不确定"
RESULTS = (RES_OK, RES_FAIL, RES_HIDE, RES_COMPILE, RES_NOTYET, RES_UNK)

VERDICTS = ("正常", "有风险", "不确定")

CHECK_CODES = tuple(f"LU{i}" for i in range(10))
# LU8 判的是「改版覆盖了原库」，当下调用一切正常，代价在以后要回退时，降级
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["LU8"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "LU0": "认不出 / 填错（启动方式、工程、块、文件夹、重开、调用方式、寻址、改版、结果、结论）",
    "LU1": "不是以管理员身份运行，却指望能创建库",
    "LU2": "打开的工程不是「从中创建库的原始项目」",
    "LU3": "要封进库的块里有主程序",
    "LU4": "只封了中断程序，没有子程序引用它",
    "LU5": "库文件夹不是同一个，或增删后没重开软件（「看不见」的两个成因）",
    "LU6": "还在创建库的那个项目里直接调用",
    "LU7": "V 区用了绝对地址（或符号表有误）",
    "LU8": "改版时同名同位置直接重建、没先备份",
    "LU9": "结论写正常，但这一行有原因、或结果不是「一切正常」",
}

BOUNDARY = [
    "只判这张表填的值自不自洽，不启动 Micro/WIN SMART、不读工程、不生成库文件",
    "官方这一页只写 V2.2 起改成「打开库文件夹」，V2.2 之前的界面步骤本包没有依据，不按老教程反推",
    "库指令在 V 区占多少字节归 vspace-check.md 与 vspace_check.py",
    "子程序个数、嵌套层数、中断里能嵌几层归 struct-check.md 与 struct_check.py",
    "CPU 加密、项目加密、POU 加密的强度归 security.md",
    ".smartlib 的内部二进制格式归 mcp-and-binary.md",
    "八项前置条件都对、结果却不对时不出结论，只报判不了——断在表没问到的环节，猜不了",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "obj": ("obj", "设备", "设备名", "站", "站名", "工程", "工程名"),
    "admin": ("admin", "启动方式", "怎么启动", "启动", "权限"),
    "proj": ("proj", "打开的工程", "工程来源", "打开的", "工程"),
    "block": ("block", "要封进库的块", "要封的块", "封哪些块", "块"),
    "folder": ("folder", "库文件夹", "库文件夹一致", "文件夹"),
    "refresh": ("refresh", "增删后重开", "增删库文件后", "重开"),
    "use": ("use", "调用方式", "怎么调用", "调用"),
    "vaddr": ("vaddr", "V区寻址", "寻址方式", "寻址"),
    "rev": ("rev", "改版做法", "改版", "版本处理"),
    "result": ("result", "结果", "实际结果", "现象"),
    "verdict": ("verdict", "结论", "判断", "诊断结论"),
    "note": ("note", "备注", "说明", "补充"),
}


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper()


def _unk(t: str) -> bool:
    return t in ("不确定", "未知", "不知道", "?", "？")


# ---------------------------------------------------------------- 解析
def parse_admin(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "启动方式为空"
    if _unk(t):
        return ADMIN_UNK, None
    # 否定先判：「普通双击」与「不是以管理员身份运行」都含「管理员」或「以管理」
    if "普通" in t or "双击" in t or "没以管理" in t or "不是以管理" in t \
            or "不是管理" in t or "未以管理" in t or "没提权" in t or "没右键" in t:
        return ADMIN_NO, None
    if "管理员" in t or "以管理" in t or "提权" in t:
        return ADMIN_YES, None
    return None, f"启动方式「{raw}」认不出（以管理员身份运行 / 普通双击）"


def parse_proj(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "打开的工程为空"
    if _unk(t):
        return PROJ_UNK, None
    if "调用" in t or "使用库的" in t:
        return PROJ_CALL, None
    if "新建" in t or "空项目" in t or "新工程" in t or "空白" in t:
        return PROJ_NEW, None
    if "原始" in t or "源工程" in t or "建库的" in t:
        return PROJ_ORIG, None
    return None, f"打开的工程「{raw}」认不出（建库的原始项目 / 调用库的项目 / 新建的空项目）"


def parse_block(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "要封进库的块为空"
    if _unk(t):
        return BLK_UNK, None
    # 主程序先判：它一旦在，封不进去，后面勾了什么都是次要的
    if "主程序" in t or "MAIN" in t or "OB1" in t:
        return BLK_MAIN, None
    has_int = "中断" in t
    has_sub = "子程序" in t or "子例程" in t
    # 同时有子程序与中断：中断是靠子程序里的引用被自动带进去的，这一支是合法做法
    if has_int and has_sub:
        return BLK_BOTH, None
    if has_int:
        return BLK_INT, None
    if has_sub:
        return BLK_SUB, None
    return None, f"要封进库的块「{raw}」认不出（只有子程序 / 只有中断程序 / 子程序加中断程序 / 含主程序）"


def parse_folder(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "库文件夹为空"
    if _unk(t):
        return FOLDER_UNK, None
    if "没核对" in t or "没对" in t or "没看" in t or "没比" in t:
        return FOLDER_UNK, None
    # 否定先判：「不一致」与「不是同一个」里都含着「一致」「同一个」
    if "不一致" in t or "不同" in t or "不是同一个" in t or "两个文件夹" in t \
            or "两处不同" in t:
        return FOLDER_DIFF, None
    if "一致" in t or "同一个" in t or "相同" in t or "一样" in t:
        return FOLDER_SAME, None
    return None, f"库文件夹「{raw}」认不出（一致 / 不一致 / 没核对）"


def parse_refresh(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "增删后重开为空"
    if _unk(t):
        return REFRESH_UNK, None
    if "没动过" in t or "没增删" in t or "没加过" in t or "没删过" in t:
        return REFRESH_NA, None
    # 否定先判：「没重开」与「重开过软件」都含「重开」
    if "没重开" in t or "未重开" in t or "没关" in t or "没重启" in t or "没重新打开" in t:
        return REFRESH_NO, None
    if "重开" in t or "重启" in t or "重新打开" in t:
        return REFRESH_YES, None
    return None, f"增删后重开「{raw}」认不出（重开过软件 / 没重开 / 没动过）"


def parse_use(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "调用方式为空"
    if _unk(t):
        return USE_UNK, None
    # 否定先判：「还在原项目里直接调用」是错的一侧
    if "还在" in t or "直接调用" in t or "没关" in t or "原项目里" in t \
            or "同一项目" in t or "同一个项目" in t:
        return USE_INPLACE, None
    if "关掉" in t or "关闭" in t or "新开" in t or "新项目" in t or "另开" in t \
            or "重新打开" in t:
        return USE_OK, None
    return None, f"调用方式「{raw}」认不出（关掉原项目后新开项目 / 还在原项目里直接调用）"


def parse_vaddr(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "V区寻址为空"
    if _unk(t):
        return VADDR_UNK, None
    if "不碰" in t or "没有V" in t or "不用V" in t or "无V" in t or "不涉及" in t:
        return VADDR_NONE, None
    # 绝对先判：「全部符号寻址」不含「绝对」，但「有绝对地址」也不含「符号」，两边都不冲突，
    # 仍按更危险的一侧先判
    if "绝对" in t or "直接写" in t or "硬写" in t:
        return VADDR_ABS, None
    if "符号" in t:
        return VADDR_SYM, None
    return None, f"V区寻址「{raw}」认不出（全部符号寻址 / 有绝对地址 / 库里不碰V区）"


def parse_rev(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "改版做法为空"
    if _unk(t):
        return REV_UNK, None
    if "没改" in t or "没升" in t or "没做过" in t or "没动" in t:
        return REV_NA, None
    # 覆盖一侧先判：「同名同位置直接重建」里没有「备份」这类词，但它是最危险的一支
    if "同名" in t or "同位置" in t or "直接重建" in t or "覆盖" in t:
        return REV_OVERWRITE, None
    if "备份" in t or "新版本号" in t or "改名" in t or "换名" in t or "另存" in t:
        return REV_BACKUP, None
    return None, f"改版做法「{raw}」认不出（先备份再给新版本号 / 同名同位置直接重建 / 没改过版）"


def parse_result(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "结果为空"
    if _unk(t):
        return RES_UNK, None
    # 「还没试」先判：它不含别的判据词，但「没做」要挡住
    if "还没试" in t or "没试" in t or "没做过" in t or "还没做" in t:
        return RES_NOTYET, None
    # 「看不见」先于「成功」判：「创建成功但项目树看不见」里同时有「成功」
    if "看不见" in t or "看不到" in t or "没有显示" in t or "没显示" in t:
        return RES_HIDE, None
    if "编译" in t or "报错" in t or "错" in t:
        return RES_COMPILE, None
    if "创建不出来" in t or "建不出来" in t or "失败" in t or "没反应" in t \
            or "没生成" in t or "没成功" in t:
        return RES_FAIL, None
    if "一切正常" in t or "正常" in t or "成功" in t or "能用" in t:
        return RES_OK, None
    return None, f"结果「{raw}」认不出（一切正常 / 创建不出来 / 创建成功但项目树看不见 / 能看见但编译报错 / 还没试）"


def parse_verdict(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "结论为空"
    if t in ("正常", "OK", "没问题", "已解决"):
        return "正常", None
    if "判不了" in t or _unk(t):
        return "不确定", None
    # 否定先判：「不正常」里含着「正常」
    if "不正常" in t or "有风险" in t or "有问题" in t or "异常" in t:
        return "有风险", None
    if "正常" in t:
        return "正常", None
    return None, f"结论「{raw}」认不出（正常 / 有风险 / 不确定）"


# ---------------------------------------------------------------- 读表
def _pick(header: list[str]) -> dict[str, int]:
    idx: dict[str, int] = {}
    norm = [_s(h).replace(" ", "") for h in header]
    for key, aliases in COL_ALIAS.items():
        for i, h in enumerate(norm):
            if h in {a.replace(" ", "") for a in aliases}:
                idx[key] = i
                break
    return idx


def load_rows(path: Path) -> tuple[list[dict], str]:
    data = path.read_bytes()
    if not data:
        return [], "文件里没有内容"
    text = ""
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if not text:
        return [], "CSV 读不出编码（试过 utf-8 与 gbk）"
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines:
        return [], "文件里没有内容"
    reader = list(csv.reader(io.StringIO("\n".join(lines))))
    if len(reader) < 2:
        return [], "只有表头，没有数据行"
    header = reader[0]
    pos = _pick(header)
    need = ("obj", "result", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"obj": "设备", "result": "结果", "verdict": "结论"}
        return [], ("表头缺列：" + "、".join(cn[k] for k in miss)
                    + "（列名见 COL_ALIAS，或跑 map 看要求）")
    rows: list[dict] = []
    for n, raw in enumerate(reader[1:], start=1):
        r: dict = {"_row": n}
        for key, i in pos.items():
            r[key] = raw[i] if i < len(raw) else ""
        r["_obj"] = _s(r.get("obj")) or str(n)
        rows.append(r)
    return rows, ""


# ---------------------------------------------------------------- 判定
def _label(r: dict) -> str:
    return f"第 {r['_row']} 行（{r.get('_obj') or '?'}）"


def _add(findings: list, code: str, where: str, text: str,
         sev: str | None = None) -> None:
    findings.append({"code": code, "where": where, "text": text,
                     "severity": sev or SEVERITY[code]})


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    for r in rows:
        where = _label(r)

        verdict, verdict_err = parse_verdict(r.get("verdict"))

        # ---- LU0 认不出：结论是必需的，空着也算
        if verdict is None:
            _add(findings, "LU0", where, verdict_err or "认不出")
            continue

        admin, admin_err = parse_admin(r.get("admin"))
        proj, proj_err = parse_proj(r.get("proj"))
        block, block_err = parse_block(r.get("block"))
        folder, folder_err = parse_folder(r.get("folder"))
        refresh, refresh_err = parse_refresh(r.get("refresh"))
        use, use_err = parse_use(r.get("use"))
        vaddr, vaddr_err = parse_vaddr(r.get("vaddr"))
        rev, rev_err = parse_rev(r.get("rev"))
        result, result_err = parse_result(r.get("result"))

        # 列里填了认不出的词也归 LU0；空着不算填错
        bad = None
        for msg in (admin_err, proj_err, block_err, folder_err, refresh_err,
                    use_err, vaddr_err, rev_err, result_err):
            if msg and "为空" not in msg:
                bad = msg
                break
        if bad:
            # LU0 压全部：这一行连「填的是什么」都认不出，后面的判据都无从谈起
            _add(findings, "LU0", where, bad)
            continue

        before = len(findings)
        blind_before = len(blind)

        # ---- LU1 管理员权限
        if admin is None or admin == ADMIN_UNK:
            blind.append(f"{where}：启动方式填的是「不确定」或没填，"
                         f"判不出这次启动有没有管理员权限")
        elif admin == ADMIN_NO:
            _add(findings, "LU1", where,
                 "不是以管理员身份运行。官方原话：「必须具有管理员权限才能创建用户定义的库。"
                 "如果您使用『以管理员身份运行』(Run as administrator) 命令启动 "
                 "STEP 7 Micro/WIN SMART，这将提供足够的权限。」注意它说的是启动方式——"
                 "登录 Windows 的账号是管理员、但双击图标启动，权限仍然不够")

        # ---- LU2 打开的工程对不对
        if proj is None or proj == PROJ_UNK:
            blind.append(f"{where}：打开的工程填的是「不确定」或没填，"
                         f"判不出打开的是不是建库的原始项目")
        elif proj == PROJ_CALL:
            _add(findings, "LU2", where,
                 "打开的是调用库的那个项目。官方：改版时要「打开从中创建库的原始项目。"
                 "这个项目是包含库子例程代码的项目，而不是调用库指令的项目」——"
                 "调用方工程里只有库指令，没有库的源码，从它出发建不出库")
        elif proj == PROJ_NEW:
            _add(findings, "LU2", where,
                 "打开的是新建的空项目。建库的源工程必须是「一个已存在的程序项目」，"
                 "里面得有要封的子程序；空项目里没有可封的块，"
                 "「组件」节点左侧列表会是空的")

        # ---- LU3 含主程序
        if block is None or block == BLK_UNK:
            blind.append(f"{where}：要封进库的块填的是「不确定」或没填，"
                         f"判不出里面有没有主程序")
        elif block == BLK_MAIN:
            _add(findings, "LU3", where,
                 "要封进库的块里有主程序。官方原话：「一个已存在的程序项目只有子程序、"
                 "中断程序可以被创建为指令库。」主程序不能封——库是给别的工程复用的，"
                 "主程序是工程入口，每个工程都有自己的入口")

        # ---- LU4 只有中断程序
        if block == BLK_INT:
            _add(findings, "LU4", where,
                 "只封了中断程序、没有任何子程序引用它。官方原话：「不能直接添加中断例程；"
                 "但如果子例程引用了中断例程，STEP 7 Micro/WIN SMART 会自动包含该中断例程。」"
                 "中断程序进库的唯一通道是被子程序引用（在子程序里用 ATCH 把事件号连过去），"
                 "没有引用就没有入口，库建不出来")

        # ---- LU5 看不见的两个成因
        if folder is None or folder == FOLDER_UNK:
            blind.append(f"{where}：库文件夹填的是「没核对」或没填，"
                         f"判不出选项里配的文件夹与创建库时填的路径是不是同一个")
        elif folder == FOLDER_DIFF:
            _add(findings, "LU5", where,
                 "两处库文件夹不是同一个。官方原话：「确保您在『选项』(Options) 对话框的"
                 "『项目』(Project) 节点中配置的用户库文件夹与您在『名称和路径』"
                 "(Name and Path) 节点中使用的库文件夹为同一文件夹。」"
                 "库确实生成了，只是生成在软件不扫描的文件夹里——"
                 "这是「创建成功但指令树里看不见」的头号原因")
        elif result == RES_HIDE and refresh == REFRESH_NO:
            _add(findings, "LU5", where,
                 "文件夹是一致的，但增删库文件之后没重开软件。官方："
                 "「关闭项目后重新打开软件即可看到指令树中库文件添加或者删除成功，"
                 "删除库文件时也用鼠标右键单击指令树的指令库分支，选择刷新库。」"
                 "软件只在打开项目时扫一次库文件夹，中途拷进去的看不见")
        elif result == RES_HIDE and refresh == REFRESH_UNK:
            blind.append(f"{where}：结果填的是「看不见」，但增删后有没有重开软件填的是"
                         f"「不确定」，判不出这是文件夹不一致还是没重开")

        # ---- LU6 在原项目里直接调用
        if use is None or use == USE_UNK:
            blind.append(f"{where}：调用方式填的是「不确定」或没填，"
                         f"判不出是不是还在建库的那个项目里调用")
        elif use == USE_INPLACE:
            _add(findings, "LU6", where,
                 "还在创建库的那个项目里直接调用。官方原话：「注意：在项目中使用库时，"
                 "必须关闭从中创建库的项目，然后打开一个新项目或其它项目以使用库。」"
                 "库在创建那一刻被固化成一个文件，源工程里的子程序与库里的指令已经是"
                 "两份东西，同一个工程同时持有两份会打架")

        # ---- LU7 V 区绝对地址
        if vaddr is None or vaddr == VADDR_UNK:
            blind.append(f"{where}：V区寻址填的是「不确定」或没填，"
                         f"判不出库里用的是符号还是绝对地址")
        elif vaddr == VADDR_ABS:
            _add(findings, "LU7", where,
                 "库里用了 V 区的绝对地址。官方在常问里回答「怎么让自建库像西门子库一样"
                 "灵活分配 V 存储区」：凡用到 V 区地址处都用符号寻址、为每个变量指定一个"
                 "符号；并明确「使用V存储区的绝对寻址，或者定义符号表有误，则不能正常"
                 "生成库指令」。写死 VW100 的库既不能换地址，还可能根本建不出来")

        # ---- LU8 改版覆盖
        if rev is None or rev == REV_UNK:
            blind.append(f"{where}：改版做法填的是「不确定」或没填，"
                         f"判不出这次改版会不会覆盖原库")
        elif rev == REV_OVERWRITE:
            _add(findings, "LU8", where,
                 "改版时同名同位置直接重建，没先备份。官方原话：「如果您未更改库文件的"
                 "名称或位置，则 STEP 7 Micro/WIN SMART 在保存新版本的库时会覆盖掉原有"
                 "版本。之后，原始库将无法使用。」版本号填了新的也没用——判重看的是"
                 "文件名与位置，不是版本号。当场一切正常，代价在你哪天要回退时",
                 sev="WARN")

        # ---- 结果本身
        bad_result = result in (RES_FAIL, RES_HIDE, RES_COMPILE, RES_NOTYET)
        if result is None or result == RES_UNK:
            blind.append(f"{where}：结果填的是「不确定」或没填，判不出这件事到底成没成")
        elif result == RES_NOTYET:
            blind.append(f"{where}：结果填的是「还没试」，八项前置条件能核对，"
                         f"但成不成还没验证过")
        elif bad_result and len(findings) == before and len(blind) == blind_before:
            blind.append(f"{where}：结果是「{result}」，但表里填的八项前置条件都对——"
                         f"说明断在表没问到的环节（组件一个都没加、库名非法、"
                         f"目标文件夹只读之类），这些表里没有列，判不了")

        # ---- LU9 对账
        if verdict == "正常" and (len(findings) > before or bad_result):
            _add(findings, "LU9", where,
                 "结论写的是「正常」，但这一行要么有上面列出的原因，"
                 "要么结果不是「一切正常」。先把结论改成有风险再往下查")

    return findings, blind


# ---------------------------------------------------------------- 渲染
def _row_no(where: str) -> int:
    m = re.search(r"\d+", where)
    return int(m.group(0)) if m else 0


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    out: list[str] = []
    out.append(f"核对 {len(rows)} 行，问题 {len(findings)} 条，"
               f"没查出问题但判不了 {len(blind)} 条")
    out.append("")
    if findings:
        out.append("问题：")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]],
                                                 _row_no(x["where"]))):
            out.append(f"  [{f['severity']}] {f['code']} {f['where']}：{f['text']}")
        out.append("")
    if blind:
        out.append("判不了的（不是通过，是没依据）：")
        for b in blind:
            out.append(f"  · {b}")
        out.append("")
    if not findings and not blind:
        out.append("这张表填的这一条链是通的：")
        out.append("  以管理员身份运行；打开的是建库的原始项目；要封的块是子程序"
                   "（中断靠子程序里的引用自动带入）；两处库文件夹是同一个；")
        out.append("  建完关掉原项目、另开新项目调用；V 区全部符号寻址；改版先备份再给新版本号。")
        out.append("  注意这只是说表里填的对得上：库里的逻辑对不对、占多少 V 区字节，"
                   "都不在这里判。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


# ---------------------------------------------------------------- map
def _map_text() -> str:
    L: list[str] = []
    L.append("用户自定义指令库：.smartlib 建不出来、看不见、调不动，十条码")
    L.append("")
    L.append("依据：官方《用户自定义指令库》materialaggregation_139（2025-12-10）")
    L.append("")
    L.append("一、只有子程序和中断程序能建库")
    L.append("  主程序不能封：库是给别的工程复用的，主程序是工程入口")
    L.append("  建库入口：右键指令库分支选创建库，或文件菜单里的建立库")
    L.append("  对话框五个节点：名称和路径 / 组件 / 保护 / 版本化 / 完成")
    L.append("")
    L.append("二、中断程序不能直接添加")
    L.append("  组件节点左侧列表只有子程序")
    L.append("  要连中断一起封：在子程序里用 ATCH 连事件号，软件自动带入")
    L.append("  只勾中断、没有子程序引用它：库建不出来")
    L.append("")
    L.append("三、建库要管理员权限")
    L.append("  官方：必须具有管理员权限才能创建用户定义的库")
    L.append("  看的是启动方式，不是 Windows 账号的权限")
    L.append("")
    L.append("四、两处库文件夹必须是同一个")
    L.append("  选项→项目节点里配的用户库文件夹")
    L.append("  创建库→名称和路径节点里填的库文件夹")
    L.append("  这两个不是同一个：创建成功但指令树里看不见")
    L.append("  默认位置在公共文档下的 Siemens\\STEP 7-MicroWIN SMART\\Lib")
    L.append("")
    L.append("五、建完必须关掉原项目")
    L.append("  官方：必须关闭从中创建库的项目，然后打开新项目或其它项目")
    L.append("  增删库文件后也要关闭项目重新打开软件；删除时右键刷新库")
    L.append("")
    L.append("六、V 区必须符号寻址")
    L.append("  想灵活分配 V 区：库里凡用到 V 区处都用符号，调用方在符号表里指定地址")
    L.append("  用绝对寻址、或符号表有误：不能正常生成库指令")
    L.append("")
    L.append("七、改版会覆盖原库")
    L.append("  步骤：备份原库 -> 打开原始项目 -> 改 -> 创建库 -> 给新版本号或新名")
    L.append("  未改名或位置：保存新版本时覆盖原有版本，之后原始库无法使用")
    L.append("")
    L.append("八、V2.2 的界面变化")
    L.append("  V2.2 取消「添加/删除库」，增加「打开库文件夹」")
    L.append("  网上 V2.2 之前的教程照着点找不到菜单，别以为软件装坏了")
    L.append("")
    L.append("九、十条码")
    for c in CHECK_CODES:
        L.append(f"  {c} [{SEVERITY[c]}] {_CODE_DESC[c]}")
    L.append("")
    L.append("十、判定先后")
    L.append("  LU0 -> LU1 -> LU2 -> LU3 -> LU4 -> LU5 -> LU6 -> LU7 -> LU8 -> LU9")
    L.append("  LU1 到 LU8 是八个互不依赖的前置条件，可以同时命中；")
    L.append("  LU5 有两条成因：文件夹不是同一个 / 增删后没重开软件，修法完全不同。")
    L.append("")
    L.append("十一、表要哪些列")
    L.append("  设备、启动方式、打开的工程、要封进库的块、库文件夹、增删后重开、")
    L.append("  调用方式、V区寻址、改版做法、结果、结论、备注")
    L.append("  必需：设备、结果、结论。其余按情况填，填了才判。")
    L.append("  启动方式写「以管理员身份运行 / 普通双击」；")
    L.append("  打开的工程写「建库的原始项目 / 调用库的项目 / 新建的空项目」；")
    L.append("  要封进库的块写「只有子程序 / 只有中断程序 / 子程序加中断程序 / 含主程序」；")
    L.append("  库文件夹写「一致 / 不一致 / 没核对」；增删后重开写「重开过软件 / 没重开 / 没动过」；")
    L.append("  调用方式写「关掉原项目后新开项目 / 还在原项目里直接调用」；")
    L.append("  V区寻址写「全部符号寻址 / 有绝对地址 / 库里不碰V区」；")
    L.append("  改版做法写「先备份再给新版本号 / 同名同位置直接重建 / 没改过版」；")
    L.append("  结果写「一切正常 / 创建不出来 / 创建成功但项目树看不见 / 能看见但编译报错 / 还没试」。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- paths
def _paths_text() -> str:
    L: list[str] = []
    L.append("建库失败与调不动的六步排查，以及每一步能排除什么")
    L.append("")
    L.append("一、先确认是不是以管理员身份运行")
    L.append("  右键图标选「以管理员身份运行」，不是双击。")
    L.append("  能排除：点了创建没反应、弹错看不懂这一类。")
    L.append("")
    L.append("二、确认打开的是建库的原始项目")
    L.append("  里面得有要封的子程序；调用方工程里只有库指令，没有源码。")
    L.append("  能排除：组件列表是空的、建出来的库内容不对这一类。")
    L.append("")
    L.append("三、确认要封的块")
    L.append("  主程序封不进去；中断程序不能直接添加，要靠子程序里的 ATCH 带进去。")
    L.append("  能排除：主程序被选进去、库里缺中断这一类。")
    L.append("")
    L.append("四、确认两处库文件夹是同一个")
    L.append("  选项→项目节点配的，与创建库→名称和路径填的，必须一致。")
    L.append("  能排除：创建成功但指令树里看不见这一类。")
    L.append("")
    L.append("五、确认建完之后关掉原项目")
    L.append("  关掉源工程、另开新项目调用；增删库文件后要关掉项目重开软件。")
    L.append("  能排除：库看得见但调用报错、增删了没生效这一类。")
    L.append("")
    L.append("六、确认 V 区用的是符号寻址")
    L.append("  库里写死 VW100 的，既不能换地址，也可能建不出来。")
    L.append("  能排除：建不出来又找不出别的原因这一类。")
    L.append("")
    L.append("改版不在排查链上，是预防：先备份原库、给新版本号或新名，")
    L.append("否则保存新版本会覆盖原库，之后原始库无法使用。")
    L.append("")
    L.append("顺序为什么不能反：第一步判「有没有权限动手」，第二步判「动的是不是对的那个工程」，")
    L.append("第三步判「封的东西合不合法」，第四步判「封完放在哪」，第五步判「放好了怎么用」，")
    L.append("第六步判「封进去的东西能不能搬」。前面不成立的时候，后面填得再对也没有意义。")
    return "\n".join(L)


# ---------------------------------------------------------------- demo
_DEMO_HEADER = ("设备,启动方式,打开的工程,要封进库的块,库文件夹,增删后重开,"
                "调用方式,V区寻址,改版做法,结果,结论,备注")


def _demo_rows() -> list[list[str]]:
    R: list[list[str]] = []
    A_OK, A_BAD = "以管理员身份运行", "普通双击"
    P_OK, P_CALL, P_NEW = "建库的原始项目", "调用库的项目", "新建的空项目"
    B_SUB, B_INT, B_BOTH, B_MAIN = "只有子程序", "只有中断程序", "子程序加中断程序", "含主程序"
    F_OK, F_BAD = "一致", "不一致"
    R_YES, R_NO, R_NA = "重开过软件", "没重开", "没动过"
    U_OK, U_BAD = "关掉原项目后新开项目", "还在原项目里直接调用"
    V_SYM, V_ABS, V_NA = "全部符号寻址", "有绝对地址", "库里不碰V区"
    W_OK, W_BAD, W_NA = "先备份再给新版本号", "同名同位置直接重建", "没改过版"
    S_OK, S_FAIL = "一切正常", "创建不出来"
    S_HIDE, S_CMP, S_NY = "创建成功但项目树看不见", "能看见但编译报错", "还没试"

    def add(obj, admin, proj, block, folder, refresh, use, vaddr, rev,
            result, verdict, note):
        R.append([obj, admin, proj, block, folder, refresh, use, vaddr, rev,
                  result, verdict, note])

    # ---- 干净行（三行）
    add("设备A", A_OK, P_OK, B_SUB, F_OK, R_NA, U_OK, V_SYM, W_NA,
        S_OK, "正常", "子程序封库，符号寻址")
    add("设备B", A_OK, P_OK, B_BOTH, F_OK, R_YES, U_OK, V_SYM, W_OK,
        S_OK, "正常", "子程序带中断，改版给了新版本号")
    add("设备C", A_OK, P_OK, B_SUB, F_OK, R_NA, U_OK, V_NA, W_NA,
        S_OK, "正常", "库里不碰 V 区，不需要符号表")

    # ---- LU0 认不出（三行）
    add("设备D", "随便点的", P_OK, B_SUB, F_OK, R_NA, U_OK, V_SYM, W_NA,
        S_OK, "有风险", "LU0：启动方式认不出")
    add("设备E", A_OK, "别的工程", B_SUB, F_OK, R_NA, U_OK, V_SYM, W_NA,
        S_OK, "有风险", "LU0：打开的工程认不出")
    add("设备F", A_OK, P_OK, B_SUB, F_OK, R_NA, U_OK, V_SYM, W_NA,
        "看不出", "有风险", "LU0：结果认不出")

    # ---- LU1 不是管理员（两行）
    add("设备G", A_BAD, P_OK, B_SUB, F_OK, R_NA, U_OK, V_SYM, W_NA,
        S_FAIL, "有风险", "LU1：双击启动，权限不够")
    add("设备H", A_BAD, P_OK, B_BOTH, F_OK, R_NA, U_OK, V_SYM, W_OK,
        S_FAIL, "有风险", "LU1：账号是管理员也没用，看的是启动方式")

    # ---- LU2 打开的工程不对（两行）
    add("设备I", A_OK, P_CALL, B_SUB, F_OK, R_NA, U_OK, V_SYM, W_NA,
        S_FAIL, "有风险", "LU2：打开的是调用方工程，没有源码")
    add("设备J", A_OK, P_NEW, B_SUB, F_OK, R_NA, U_OK, V_SYM, W_NA,
        S_FAIL, "有风险", "LU2：空项目里没有可封的块")

    # ---- LU3 含主程序（两行）
    add("设备K", A_OK, P_OK, B_MAIN, F_OK, R_NA, U_OK, V_SYM, W_NA,
        S_FAIL, "有风险", "LU3：主程序封不进去")
    add("设备L", A_OK, P_OK, B_MAIN, F_OK, R_NA, U_OK, V_SYM, W_NA,
        S_CMP, "有风险", "LU3：把主程序加进组件，编译就过不去")

    # ---- LU4 只有中断程序（两行）
    add("设备M", A_OK, P_OK, B_INT, F_OK, R_NA, U_OK, V_SYM, W_NA,
        S_FAIL, "有风险", "LU4：中断程序没有子程序引用")
    add("设备N", A_OK, P_OK, B_INT, F_OK, R_NA, U_OK, V_SYM, W_NA,
        S_CMP, "有风险", "LU4：库里缺了中断，调用处编译报错")

    # ---- LU5 看不见的两个成因（两行）
    add("设备O", A_OK, P_OK, B_SUB, F_BAD, R_NA, U_OK, V_SYM, W_NA,
        S_HIDE, "有风险", "LU5：两处库文件夹不是同一个")
    add("设备P", A_OK, P_OK, B_SUB, F_OK, R_NO, U_OK, V_SYM, W_NA,
        S_HIDE, "有风险", "LU5：拷进去了没重开软件")

    # ---- LU6 在原项目里调用（两行）
    add("设备Q", A_OK, P_OK, B_SUB, F_OK, R_NA, U_BAD, V_SYM, W_NA,
        S_CMP, "有风险", "LU6：没关原项目就调用")
    add("设备R", A_OK, P_OK, B_SUB, F_OK, R_NA, U_BAD, V_SYM, W_NA,
        S_OK, "有风险", "LU6：调用看起来成了，做法仍然不对")

    # ---- LU7 V 区绝对地址（两行）
    add("设备S", A_OK, P_OK, B_SUB, F_OK, R_NA, U_OK, V_ABS, W_NA,
        S_FAIL, "有风险", "LU7：库里写死 VW100")
    add("设备T", A_OK, P_OK, B_SUB, F_OK, R_NA, U_OK, V_ABS, W_NA,
        S_CMP, "有风险", "LU7：绝对地址，换工程就报错")

    # ---- LU8 改版覆盖（两行）
    add("设备U", A_OK, P_OK, B_SUB, F_OK, R_NA, U_OK, V_SYM, W_BAD,
        S_OK, "有风险", "LU8：同名重建，原库被覆盖")
    add("设备V", A_OK, P_OK, B_SUB, F_OK, R_NA, U_OK, V_SYM, W_BAD,
        S_OK, "正常", "LU8+LU9：覆盖了还说正常")

    # ---- LU9 结论写正常但有原因（两行）
    add("设备W", A_BAD, P_OK, B_SUB, F_OK, R_NA, U_OK, V_SYM, W_NA,
        S_FAIL, "正常", "LU9：建不出来还写正常")
    add("设备X", A_OK, P_OK, B_SUB, F_BAD, R_NA, U_OK, V_SYM, W_NA,
        S_HIDE, "正常", "LU9：看不见还写正常")

    # ---- 判不了的行（五行）
    add("设备Y", "不确定", P_OK, B_SUB, F_OK, R_NA, U_OK, V_SYM, W_NA,
        S_OK, "有风险", "启动方式不确定")
    add("设备Z", A_OK, "不确定", B_SUB, F_OK, R_NA, U_OK, V_SYM, W_NA,
        S_OK, "有风险", "打开的工程不确定")
    add("设备AA", A_OK, P_OK, B_SUB, "没核对", R_NA, U_OK, V_SYM, W_NA,
        S_OK, "有风险", "库文件夹没核对")
    add("设备AB", A_OK, P_OK, B_SUB, F_OK, R_NA, U_OK, "不确定", W_NA,
        S_OK, "有风险", "V区寻址不确定")
    add("设备AC", A_OK, P_OK, B_SUB, F_OK, R_NA, U_OK, V_SYM, W_NA,
        S_NY, "有风险", "还没试")
    return R


def _demo_csv() -> str:
    buf = io.StringIO()
    buf.write(_DEMO_HEADER + "\n")
    for row in _demo_rows():
        buf.write(",".join(row) + "\n")
    return buf.getvalue()


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="用户自定义指令库：.smartlib 建不出来、看不见、调不动的核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="八条官方约束、十条码与判定先后")
    sub.add_parser("paths", help="六步排查与每一步能排除什么")
    sub.add_parser("demo", help="输出样本 CSV")

    p_chk = sub.add_parser("check", help="核对现场建库表")
    p_chk.add_argument("csv", help="CSV 文件路径")
    p_chk.add_argument("--json", action="store_true", help="输出 JSON")
    p_chk.add_argument("--map", action="store_true", dest="with_map",
                       help="附上 map 说明")

    a = ap.parse_args(argv)

    if a.sub == "map":
        print(_map_text())
        return 0
    if a.sub == "paths":
        print(_paths_text())
        return 0
    if a.sub == "demo":
        sys.stdout.write(_demo_csv())
        return 0

    path = Path(a.csv)
    if not path.exists():
        print(f"文件不存在：{path}")
        return 3
    rows, err = load_rows(path)
    if err:
        print(err)
        return 3

    findings, blind = check(rows)
    if a.json:
        print(json.dumps({
            "rows": len(rows),
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
            "codes": {c: SEVERITY[c] for c in CHECK_CODES},
        }, ensure_ascii=False, indent=2))
    else:
        if a.with_map:
            print(_map_text())
            print()
        print(render(findings, blind, rows))

    if findings:
        return 1
    if blind:
        return 2
    return 0


if __name__ == "__main__":
    try:
        _rc = main()
    except SystemExit as _exc:
        # argparse 的用法错默认退 2，但本包 2 是「判不了」；输入错一律 3
        _rc = 3 if _exc.code == 2 else (_exc.code or 0)
    except Exception as _exc:
        # 不能让解释器默认的 1 冒充「查出问题」
        import traceback as _tb
        _input_like = (OSError, UnicodeError, KeyError, IndexError)
        try:
            import csv as _csv
            _input_like += (_csv.Error,)
        except Exception:
            pass
        if isinstance(_exc, _input_like):
            print(f"[输入错] {type(_exc).__name__}: {_exc}", file=sys.stderr)
            print("给的文件读不到或格式不对，退出码 3 = 输入错；"
                  "若参数没问题就是工具的 bug，请反馈。", file=sys.stderr)
            _rc = 3
        else:
            _tb.print_exc()
            print("[内部错误] 工具自身出错，不是你的数据有问题（退出码 4）。"
                  "请把上面的 Traceback 反馈。", file=sys.stderr)
            _rc = 4
    sys.exit(_rc)
