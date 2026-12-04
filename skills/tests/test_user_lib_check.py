#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_user_lib_check.py —— 用户自定义指令库的回归（纯离线）。

钉十类事：

1. 常量：三档启动方式、四种工程、五种块、三种文件夹、四种重开、三种调用、
   四种寻址、四种改版、六种结果、十条码且只有 LU8 是 WARN、八条 BOUNDARY 无粗体无裸「盲区」。
2. 解析：每个字段的正反例，重点钉子串陷阱——`普通双击` 里没有「管理员」但也是错的、
   `子程序加中断程序` 里含 `子程序` 不能判成只有子程序、`含主程序` 里含 `程序`、
   `不一致` 里含 `一致`、`没重开` 里含 `重开`、`还在原项目里直接调用` 里含 `项目`、
   `创建成功但项目树看不见` 里含 `成功`、`能看见` 不含 `看不见`、`不正常` 里含 `正常`。
3. 逐码：LU0~LU9 每条单独命中一次，并核对文案引的官方原话。
4. 叠加：LU1 到 LU8 是八个互不依赖的前置条件，可以同时命中（同一行两处都错）。
5. 不误伤：干净行退 0；「子程序加中断程序」是合法做法不报 LU4；
   「库里不碰 V 区」不报 LU7；「没动过」不报 LU5。
6. 判不了：启动方式、工程、文件夹、重开、调用、寻址、改版、结果各给一条不确定；
   八项都对但结果不对时报判不了而不是猜一个码。
7. 输出：干净退 0、只有判不了退 2、有问题退 1、文件不存在退 3、表头缺列退 3、
   `--json` 可解析、`--map` 前置说明、WARN 排在 ERROR 之后。
8. demo：二十九行、二十四条问题、五条判不了、十条码全覆盖、只有 LU8 是 WARN。
9. 读表：别名表头、gbk、BOM、空对象名兜底。
10. 文档一致、只读、编码（脚本纯 LF、参考页 CRLF）。

跑法：python tests/test_user_lib_check.py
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

import user_lib_check as lu  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "user-lib.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "user_lib_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="luchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["设备", "启动方式", "打开的工程", "要封进库的块", "库文件夹", "增删后重开",
        "调用方式", "V区寻址", "改版做法", "结果", "结论", "备注"]
ORDER = ["obj", "admin", "proj", "block", "folder", "refresh", "use", "vaddr",
         "rev", "result", "verdict", "note"]

BASE = dict(obj="设备A", admin="以管理员身份运行", proj="建库的原始项目",
            block="只有子程序", folder="一致", refresh="没动过",
            use="关掉原项目后新开项目", vaddr="全部符号寻址", rev="没改过版",
            result="一切正常", verdict="有风险", note="")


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
    rs, err = lu.load_rows(write(rows, header))
    if err:
        return None, None, err
    f, b = lu.check(rs)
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
            code = lu.main(args)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, buf.getvalue()


# ================================================================ 1 常量
print("---- 1 常量 ----")
check("三档启动方式", lu.ADMINS == ("以管理员身份运行", "普通双击", "不确定"),
      str(lu.ADMINS))
check("四种工程", len(lu.PROJS) == 4, str(lu.PROJS))
check("五种块", len(lu.BLKS) == 5, str(lu.BLKS))
check("三种文件夹", lu.FOLDERS == ("一致", "不一致", "没核对"), str(lu.FOLDERS))
check("四种重开", len(lu.REFRESHES) == 4, str(lu.REFRESHES))
check("三种调用", lu.USES == ("关掉原项目后新开项目", "还在原项目里直接调用", "不确定"),
      str(lu.USES))
check("四种寻址", len(lu.VADDRS) == 4, str(lu.VADDRS))
check("四种改版", len(lu.REVS) == 4, str(lu.REVS))
check("六种结果", len(lu.RESULTS) == 6, str(lu.RESULTS))
check("十条码", lu.CHECK_CODES == tuple(f"LU{i}" for i in range(10)),
      str(lu.CHECK_CODES))
check("只有 LU8 是 WARN",
      [c for c in lu.CHECK_CODES if lu.SEVERITY[c] != "ERROR"] == ["LU8"],
      str([c for c in lu.CHECK_CODES if lu.SEVERITY[c] != "ERROR"]))
check("LU8 的严重度是 WARN", lu.SEVERITY["LU8"] == "WARN")
check("八条边界", len(lu.BOUNDARY) == 8, str(len(lu.BOUNDARY)))
check("边界里没有 markdown 粗体", all("**" not in b for b in lu.BOUNDARY))
check("边界里没有裸「盲区」", all("盲区" not in b for b in lu.BOUNDARY))
check("十二个列别名", len(lu.COL_ALIAS) == 12, str(len(lu.COL_ALIAS)))
check("每条码都有说明", set(lu._CODE_DESC) == set(lu.CHECK_CODES))

# ================================================================ 2 解析
print("---- 2 解析 ----")
check("以管理员身份运行", lu.parse_admin("以管理员身份运行") == (lu.ADMIN_YES, None))
check("以管理也认", lu.parse_admin("以管理运行") == (lu.ADMIN_YES, None))
check("普通双击不被「管理员」吃掉", lu.parse_admin("普通双击") == (lu.ADMIN_NO, None))
check("普通权限启动也归否", lu.parse_admin("普通权限启动") == (lu.ADMIN_NO, None))
check("不是以管理员身份运行也归否",
      lu.parse_admin("不是以管理员身份运行") == (lu.ADMIN_NO, None))
check("没以管理也归否", lu.parse_admin("没以管理身份") == (lu.ADMIN_NO, None))
check("启动方式不确定", lu.parse_admin("不确定") == (lu.ADMIN_UNK, None))
check("启动方式空", lu.parse_admin("")[0] is None and "为空" in lu.parse_admin("")[1])
check("启动方式认不出", lu.parse_admin("随便点的")[0] is None
      and "认不出" in lu.parse_admin("随便点的")[1])

check("建库的原始项目", lu.parse_proj("建库的原始项目") == (lu.PROJ_ORIG, None))
check("源工程也认", lu.parse_proj("源工程") == (lu.PROJ_ORIG, None))
check("调用库的项目先判", lu.parse_proj("调用库的项目") == (lu.PROJ_CALL, None))
check("调用方工程也认", lu.parse_proj("调用方工程") == (lu.PROJ_CALL, None))
check("新建的空项目", lu.parse_proj("新建的空项目") == (lu.PROJ_NEW, None))
check("空项目也认", lu.parse_proj("空项目") == (lu.PROJ_NEW, None))
check("工程不确定", lu.parse_proj("不确定") == (lu.PROJ_UNK, None))
check("工程空", lu.parse_proj("")[0] is None)
check("工程认不出", lu.parse_proj("别的工程")[0] is None)

check("只有子程序", lu.parse_block("只有子程序") == (lu.BLK_SUB, None))
check("只有中断程序", lu.parse_block("只有中断程序") == (lu.BLK_INT, None))
check("子程序加中断程序不被「子程序」吃掉",
      lu.parse_block("子程序加中断程序") == (lu.BLK_BOTH, None))
check("子程序和中断也认", lu.parse_block("子程序和中断") == (lu.BLK_BOTH, None))
check("含主程序先判", lu.parse_block("含主程序") == (lu.BLK_MAIN, None))
check("主程序加子程序也归主程序",
      lu.parse_block("主程序加子程序") == (lu.BLK_MAIN, None))
check("子例程也认", lu.parse_block("只有子例程") == (lu.BLK_SUB, None))
check("块不确定", lu.parse_block("不确定") == (lu.BLK_UNK, None))
check("块空", lu.parse_block("")[0] is None)
check("块认不出", lu.parse_block("全部")[0] is None)

check("库文件夹一致", lu.parse_folder("一致") == (lu.FOLDER_SAME, None))
check("同一个也认", lu.parse_folder("同一个") == (lu.FOLDER_SAME, None))
check("不一致不被「一致」吃掉", lu.parse_folder("不一致") == (lu.FOLDER_DIFF, None))
check("不是同一个也归不一致",
      lu.parse_folder("不是同一个") == (lu.FOLDER_DIFF, None))
check("没核对", lu.parse_folder("没核对") == (lu.FOLDER_UNK, None))
check("文件夹不确定", lu.parse_folder("不确定") == (lu.FOLDER_UNK, None))
check("文件夹空", lu.parse_folder("")[0] is None)
check("文件夹认不出", lu.parse_folder("大概")[0] is None)

check("重开过软件", lu.parse_refresh("重开过软件") == (lu.REFRESH_YES, None))
check("重启也认", lu.parse_refresh("重启了") == (lu.REFRESH_YES, None))
check("没重开不被「重开」吃掉", lu.parse_refresh("没重开") == (lu.REFRESH_NO, None))
check("没关也归否", lu.parse_refresh("没关项目") == (lu.REFRESH_NO, None))
check("没动过", lu.parse_refresh("没动过") == (lu.REFRESH_NA, None))
check("重开不确定", lu.parse_refresh("不确定") == (lu.REFRESH_UNK, None))
check("重开空", lu.parse_refresh("")[0] is None)
check("重开认不出", lu.parse_refresh("忘了")[0] is None)

check("关掉原项目后新开项目",
      lu.parse_use("关掉原项目后新开项目") == (lu.USE_OK, None))
check("另开也认", lu.parse_use("另开新项目") == (lu.USE_OK, None))
check("还在原项目里直接调用先判",
      lu.parse_use("还在原项目里直接调用") == (lu.USE_INPLACE, None))
check("直接调用也归原地", lu.parse_use("直接调用") == (lu.USE_INPLACE, None))
check("同一项目也归原地", lu.parse_use("同一项目里用") == (lu.USE_INPLACE, None))
check("调用不确定", lu.parse_use("不确定") == (lu.USE_UNK, None))
check("调用空", lu.parse_use("")[0] is None)
check("调用认不出", lu.parse_use("照常")[0] is None)

check("全部符号寻址", lu.parse_vaddr("全部符号寻址") == (lu.VADDR_SYM, None))
check("有绝对地址", lu.parse_vaddr("有绝对地址") == (lu.VADDR_ABS, None))
check("直接写 VW 也归绝对", lu.parse_vaddr("直接写VW100") == (lu.VADDR_ABS, None))
check("不碰 V 区先判", lu.parse_vaddr("库里不碰V区") == (lu.VADDR_NONE, None))
check("不涉及也归不碰", lu.parse_vaddr("不涉及") == (lu.VADDR_NONE, None))
check("寻址不确定", lu.parse_vaddr("不确定") == (lu.VADDR_UNK, None))
check("寻址空", lu.parse_vaddr("")[0] is None)
check("寻址认不出", lu.parse_vaddr("看着办")[0] is None)

check("先备份再给新版本号", lu.parse_rev("先备份再给新版本号") == (lu.REV_BACKUP, None))
check("改名也认", lu.parse_rev("改名另存") == (lu.REV_BACKUP, None))
check("同名同位置直接重建",
      lu.parse_rev("同名同位置直接重建") == (lu.REV_OVERWRITE, None))
check("覆盖也认", lu.parse_rev("直接覆盖") == (lu.REV_OVERWRITE, None))
check("没改过版", lu.parse_rev("没改过版") == (lu.REV_NA, None))
check("改版不确定", lu.parse_rev("不确定") == (lu.REV_UNK, None))
check("改版空", lu.parse_rev("")[0] is None)
check("改版认不出", lu.parse_rev("常规")[0] is None)

check("一切正常", lu.parse_result("一切正常") == (lu.RES_OK, None))
check("创建不出来", lu.parse_result("创建不出来") == (lu.RES_FAIL, None))
check("看不见先于成功判",
      lu.parse_result("创建成功但项目树看不见") == (lu.RES_HIDE, None))
check("能看见不算看不见", lu.parse_result("能看见但编译报错") == (lu.RES_COMPILE, None))
check("编译报错", lu.parse_result("编译报错") == (lu.RES_COMPILE, None))
check("还没试", lu.parse_result("还没试") == (lu.RES_NOTYET, None))
check("结果不确定", lu.parse_result("不确定") == (lu.RES_UNK, None))
check("结果空", lu.parse_result("")[0] is None)
check("结果认不出", lu.parse_result("看不出")[0] is None)

check("正常", lu.parse_verdict("正常") == ("正常", None))
check("不正常不被「正常」吃掉", lu.parse_verdict("不正常") == ("有风险", None))
check("有风险", lu.parse_verdict("有风险") == ("有风险", None))
check("有问题也归有风险", lu.parse_verdict("有问题") == ("有风险", None))
check("结论不确定", lu.parse_verdict("不确定") == ("不确定", None))
check("结论空", lu.parse_verdict("")[0] is None)
check("结论认不出", lu.parse_verdict("还行")[0] is None)

# ================================================================ 3 逐码
print("---- 3 逐码 ----")
check("LU0 认不出结论", codes([row(verdict="还行")]) == ["LU0"])
check("LU0 认不出启动方式", codes([row(admin="随便点的")]) == ["LU0"])
check("LU0 认不出结果", codes([row(result="看不出")]) == ["LU0"])
check("LU0 空着不算填错", codes([row(admin="")]) == [])

check("LU1 普通双击", codes([row(admin="普通双击", result="创建不出来")]) == ["LU1"])
check("LU1 文案讲启动方式不是账号",
      "启动方式" in texts([row(admin="普通双击")])
      and "账号" in texts([row(admin="普通双击")]))
check("LU1 文案引官方原话",
      "必须具有管理员权限才能创建用户定义的库"
      in texts([row(admin="普通双击")]))

check("LU2 调用方工程", codes([row(proj="调用库的项目")]) == ["LU2"])
check("LU2 空项目", codes([row(proj="新建的空项目")]) == ["LU2"])
check("LU2 文案讲没有源码", "没有库的源码" in texts([row(proj="调用库的项目")]))
check("LU2 空项目文案讲组件列表空",
      "组件" in texts([row(proj="新建的空项目")]))

check("LU3 含主程序", codes([row(block="含主程序")]) == ["LU3"])
check("LU3 文案引官方原话",
      "只有子程序、中断程序可以被创建为指令库" in texts([row(block="含主程序")]))

check("LU4 只有中断程序", codes([row(block="只有中断程序")]) == ["LU4"])
check("LU4 文案讲 ATCH", "ATCH" in texts([row(block="只有中断程序")]))
check("LU4 文案引官方原话",
      "不能直接添加中断例程" in texts([row(block="只有中断程序")]))
check("子程序加中断程序不报 LU4", codes([row(block="子程序加中断程序")]) == [])

check("LU5 文件夹不一致", codes([row(folder="不一致")]) == ["LU5"])
check("LU5 文案引官方原话",
      "为同一文件夹" in texts([row(folder="不一致")]))
check("LU5 第二条成因：没重开",
      codes([row(folder="一致", refresh="没重开", result="创建成功但项目树看不见")])
      == ["LU5"])
check("LU5 没重开文案讲刷新库",
      "刷新库" in texts([row(refresh="没重开", result="创建成功但项目树看不见")]))
check("文件夹一致又没动过不报 LU5", codes([row(folder="一致", refresh="没动过")]) == [])

check("LU6 在原项目里调用", codes([row(use="还在原项目里直接调用")]) == ["LU6"])
check("LU6 文案引官方原话",
      "必须关闭从中创建库的项目" in texts([row(use="还在原项目里直接调用")]))
check("LU6 结果正常也报", codes([row(use="还在原项目里直接调用",
                                    result="一切正常")]) == ["LU6"])

check("LU7 绝对地址", codes([row(vaddr="有绝对地址")]) == ["LU7"])
check("LU7 文案引官方原话",
      "不能正常生成库指令" in texts([row(vaddr="有绝对地址")]))
check("库里不碰 V 区不报 LU7", codes([row(vaddr="库里不碰V区")]) == [])

check("LU8 同名重建", codes([row(rev="同名同位置直接重建")]) == ["LU8"])
check("LU8 是 WARN", [f["severity"] for f, b, e in [run([row(rev="同名同位置直接重建")])]
                      for f in f] == ["WARN"])
check("LU8 文案讲版本号不管用",
      "判重看的是文件名与位置" in texts([row(rev="同名同位置直接重建")]))
check("LU8 文案引官方原话",
      "之后，原始库将无法使用" in texts([row(rev="同名同位置直接重建")]))

check("LU9 结论正常但建不出来",
      codes([row(result="创建不出来", verdict="正常")]) == ["LU9"])
check("LU9 结论正常且有别的原因",
      codes([row(admin="普通双击", result="创建不出来", verdict="正常")])
      == ["LU1", "LU9"])
check("LU9 只有不符时也报",
      codes([row(result="还没试", verdict="正常")]) == ["LU9"])
check("LU9 文案讲改成有风险", "改成有风险" in texts([row(result="创建不出来",
                                                       verdict="正常")]))

# ================================================================ 4 叠加
print("---- 4 叠加 ----")
two = codes([row(admin="普通双击", proj="调用库的项目", result="创建不出来")])
check("LU1 与 LU2 可同时命中", two == ["LU1", "LU2"], str(two))
three = codes([row(admin="普通双击", block="含主程序", vaddr="有绝对地址")])
check("LU1 LU3 LU7 可同时命中", three == ["LU1", "LU3", "LU7"], str(three))
four = codes([row(folder="不一致", use="还在原项目里直接调用",
                  rev="同名同位置直接重建", result="创建成功但项目树看不见")])
check("LU5 LU6 LU8 可同时命中", four == ["LU5", "LU6", "LU8"], str(four))
check("含主程序只报 LU3 不报 LU4",
      codes([row(block="含主程序")]) == ["LU3"])
check("LU8 与 LU9 可同时命中",
      codes([row(rev="同名同位置直接重建", verdict="正常")]) == ["LU8", "LU9"])

# ================================================================ 5 不误伤
print("---- 5 不误伤 ----")
check("干净行零问题零判不了", run([row()]) == ([], [], ""))
check("干净行退 0", run_main(["check", str(write([row()]))])[0] == 0)
check("三种干净行都不误伤",
      codes([row(), row(block="子程序加中断程序", refresh="重开过软件",
                        rev="先备份再给新版本号"),
             row(vaddr="库里不碰V区")]) == [])
check("重开过软件不报 LU5",
      codes([row(refresh="重开过软件", result="创建成功但项目树看不见")]) == [])
check("结果正常不报 LU9", codes([row(verdict="正常")]) == [])
check("库里不碰 V 区也不报 LU7",
      codes([row(vaddr="库里不碰V区", verdict="正常")]) == [])
check("空备注不影响", codes([row(note="")]) == [])
check("没有粗体出现在 render 里",
      "**" not in lu.render([], [], [{"_row": 1, "_obj": "x"}]))

# ================================================================ 6 判不了
print("---- 6 判不了 ----")
check("启动方式不确定", len(blinds([row(admin="不确定")])) == 1)
check("工程不确定", len(blinds([row(proj="不确定")])) == 1)
check("块不确定", len(blinds([row(block="不确定")])) == 1)
check("文件夹没核对", len(blinds([row(folder="没核对")])) == 1)
check("调用不确定", len(blinds([row(use="不确定")])) == 1)
check("寻址不确定", len(blinds([row(vaddr="不确定")])) == 1)
check("改版不确定", len(blinds([row(rev="不确定")])) == 1)
check("结果不确定", len(blinds([row(result="不确定")])) == 1)
check("还没试算判不了", len(blinds([row(result="还没试")])) == 1)
check("八项都对结果不对算判不了",
      len(blinds([row(result="创建不出来")])) == 1
      and codes([row(result="创建不出来")]) == [])
b_unk = blinds([row(folder="一致", refresh="不确定",
                     result="创建成功但项目树看不见")])
check("看不见但重开不确定算判不了", len(b_unk) == 1, str(b_unk))
check("这条判不了要指向重开", "重开" in b_unk[0], b_unk[0])
check("判不了退 2", run_main(["check", str(write([row(result="还没试")]))])[0] == 2)
two_blind = blinds([row(admin="不确定", obj="设备Y"),
                    row(result="创建不出来", obj="设备Z")])
check("前一行判不了不影响后一行单独判不了", len(two_blind) == 2, str(two_blind))
check("后一行那条讲八项都对", "八项前置条件都对" in two_blind[1], str(two_blind))
check("判不了不写进问题", run([row(result="还没试")])[0] == [])

# ================================================================ 7 输出
print("---- 7 输出 ----")
p_ok = write([row()])
check("干净退 0", run_main(["check", str(p_ok)])[0] == 0)
p_bad = write([row(admin="普通双击")])
check("有问题退 1", run_main(["check", str(p_bad)])[0] == 1)
check("文件不存在退 3", run_main(["check", str(TMP / "nope.csv")])[0] == 3)
p_miss = write([["A", "一切正常"]], header=["设备", "结果"])
code_miss, out_miss = run_main(["check", str(p_miss)])
check("表头缺列退 3", code_miss == 3)
check("表头缺列讲缺哪个", "缺列" in out_miss and "结论" in out_miss)
code_json, out_json = run_main(["check", str(p_bad), "--json"])
obj = json.loads(out_json)
check("--json 可解析", obj["rows"] == 1)
check("--json 有 findings", len(obj["findings"]) == 1)
check("--json 有 boundary", len(obj["boundary"]) == 8)
check("--json 有 codes", obj["codes"]["LU8"] == "WARN")
code_map, out_map = run_main(["check", str(p_bad), "--map"])
check("--map 前置说明", "十条码" in out_map)
check("--map 退 1", code_map == 1)
check("map 子命令退 0", run_main(["map"])[0] == 0)
check("paths 子命令退 0", run_main(["paths"])[0] == 0)
check("map 无粗体", "**" not in run_main(["map"])[1])
check("paths 无粗体", "**" not in run_main(["paths"])[1])
check("map 无裸盲区", "盲区" not in run_main(["map"])[1])
map_txt = run_main(["map"])[1]
check("map 讲 V2.2 的界面变化", "V2.2" in map_txt and "打开库文件夹" in map_txt)
check("map 讲十条码", "九、十条码" in map_txt)
check("map 讲判定先后", "LU0 -> LU1" in map_txt)
check("paths 无裸盲区", "盲区" not in run_main(["paths"])[1])

mix = [row(rev="同名同位置直接重建", obj="设备Y"), row(admin="普通双击", obj="设备X")]
f_mix, b_mix, _ = run(mix)
out_mix = lu.render(f_mix, b_mix, [1, 2])
check("WARN 排在 ERROR 之后",
      out_mix.index("[WARN]") > out_mix.index("[ERROR]"), out_mix[:120])
check("render 头部有行数", "核对 2 行" in lu.render(f_mix, b_mix, [1, 2]))

# ================================================================ 8 demo
print("---- 8 demo ----")
p_demo = TMP / "demo.csv"
code_demo, out_demo = run_main(["demo"])
check("demo 退 0", code_demo == 0)
p_demo.write_text(out_demo, encoding="utf-8")
rs_demo, err_demo = lu.load_rows(p_demo)
check("demo 能读", err_demo == "" and len(rs_demo) == 29, err_demo)
f_demo, b_demo = lu.check(rs_demo)
check("demo 二十四条问题", len(f_demo) == 24, str(len(f_demo)))
check("demo 五条判不了", len(b_demo) == 5, str(len(b_demo)))
demo_codes = {x["code"] for x in f_demo}
check("demo 十条码全覆盖", demo_codes == set(lu.CHECK_CODES),
      str(sorted(set(lu.CHECK_CODES) - demo_codes)))
check("demo 只有 LU8 是 WARN",
      {x["code"] for x in f_demo if x["severity"] == "WARN"} == {"LU8"})
check("demo 退 1", run_main(["check", str(p_demo)])[0] == 1)
check("demo 表头十二列", lu._DEMO_HEADER.split(",") == COLS,
      str(lu._DEMO_HEADER))
check("demo 每行十二格", all(len(r) == 12 for r in lu._demo_rows()))

# ================================================================ 9 读表
print("---- 9 读表 ----")
alias = ["设备", "启动", "工程", "块", "文件夹", "重开", "调用", "寻址", "改版",
         "现象", "判断", "说明"]
f_a, b_a, err_a = run([row()], header=alias)
check("别名表头能读", err_a == "" and f_a == [], err_a)
p_gbk = TMP / "gbk.csv"
p_gbk.write_bytes(csv_text([row(admin="普通双击")]).encode("gbk"))
rs_g, err_g = lu.load_rows(p_gbk)
check("gbk 能读", err_g == "" and len(rs_g) == 1, err_g)
p_bom = TMP / "bom.csv"
p_bom.write_bytes(b"\xef\xbb\xbf" + csv_text([row()]).encode("utf-8"))
rs_b, err_b = lu.load_rows(p_bom)
check("BOM 能读", err_b == "" and len(rs_b) == 1, err_b)
p_empty = TMP / "empty.csv"
p_empty.write_text("", encoding="utf-8")
check("空文件报没内容", "没有内容" in lu.load_rows(p_empty)[1])
p_head = TMP / "head.csv"
p_head.write_text(",".join(COLS) + "\n", encoding="utf-8")
check("只有表头报没数据行", "没有数据行" in lu.load_rows(p_head)[1])
rs_noobj, _e = lu.load_rows(write([row(obj="")]))
check("空对象名兜底用行号", rs_noobj[0]["_obj"] == "1", str(rs_noobj[0]["_obj"]))
check("空行被跳过",
      lu.load_rows(write([], raw=",".join(COLS) + "\n\n" + ",".join(row()) + "\n"))[0]
      != [])

# ================================================================ 10 文档与编码
print("---- 10 文档与编码 ----")
check("文档讲管理员权限", "必须具有管理员权限" in DOC)
check("文档讲只有子程序和中断程序", "只有子程序、中断程序可以被创建为指令库" in DOC)
check("文档讲中断不能直接添加", "不能直接添加中断例程" in DOC)
check("文档讲两处文件夹同一个", "为同一文件夹" in DOC)
check("文档讲必须关闭原项目", "必须关闭从中创建库的项目" in DOC)
check("文档讲绝对寻址建不出库", "不能正常生成库指令" in DOC)
check("文档讲覆盖原库", "原始库将无法使用" in DOC)
check("文档讲 V2.2 界面变化", "取消了\"添加/删除库\"" in DOC
      or "取消「添加/删除库」" in DOC or "取消" in DOC)
check("文档讲 .smartlib", ".smartlib" in DOC)
check("文档有十条码表", all(f"| {c} |" in DOC for c in lu.CHECK_CODES))
check("文档有来源表", "## 来源" in DOC)
check("文档有边界节", "## 十、不判什么" in DOC)
check("脚本无盘符绝对路径", "C:\\" not in SRC and "C:/" not in SRC)
check("脚本是纯 LF",
      (ROOT / "scripts" / "user_lib_check.py").read_bytes().count(b"\r\n") == 0)
check("参考页是 CRLF",
      (ROOT / "references" / "user-lib.md").read_bytes().count(b"\r\n") > 0)
check("参考页是 CRLF 到底",
      (ROOT / "references" / "user-lib.md").read_bytes().count(b"\r\n")
      == (ROOT / "references" / "user-lib.md").read_bytes().count(b"\n"))
check("脚本不写文件", "write_text" not in SRC and "write_bytes" not in SRC)
check("脚本不联网", "urllib" not in SRC and "requests" not in SRC
      and "socket" not in SRC)
check("SEEN 覆盖到九条以上", len(SEEN) >= 9, str(sorted(SEEN)))

# ================================================================ 汇总
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
