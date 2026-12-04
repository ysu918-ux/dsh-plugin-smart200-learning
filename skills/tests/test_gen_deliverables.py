#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_gen_deliverables.py —— 三个交付物生成器的回归（纯离线）。

钉八件事：

1. **`io` 的校验**：全角地址、空地址、空名称、名称重名、地址重复各自被拒一次，
   干净行原样通过；排序按「分区 → 字节 → 位」；表名留空补「符号表」。
2. **`io` 的输出形态**：默认八列（六列导入 + 模块 + 点位类型），`--no-meta`
   只剩六列，且列名与 `symbol_import.py` 的契约一致（表名/名称/地址/数据类型/
   注释/保持）。
3. **`bom` 的归并**：同型号合并数量；CPU / 扩展模块 / 信号板分别计数；
   V3.3 起可选型号走分支并给订货号；目录里没有的型号进「要拦的行」。
4. **`bom` 不借 V2 功耗**：G2 的 `DE08` / `DR08` / `AE01` 必须落进「未核实」，
   绝不能拿 `power_budget.MODULES` 里 V2 同名的 105 mA / 120 mA / 50 mA。
5. **`sysblock` 的五节**：保持区、PID、HSC、PTO、通信口，各节都出现；
   保持区上限来自 claims；SR24 上配 PTO 轴要提示「配不出来」。
6. **退码**：干净 0 / 有被拒或型号认不出 1 / 输入错 3；`demo` 退 0。
7. **只读**：不写文件（除了 `--out` 指定的那个）、不联网、不碰设备、纯 LF。
8. **文档一致**：`references/gen-deliverables.md` 有五个二级标题、三个子命令
   都出现、CRLF。

跑法：python tests/test_gen_deliverables.py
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
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import gen_deliverables as gd  # noqa: E402

PASS = 0
FAIL = 0
DOC = (ROOT / "references" / "gen-deliverables.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "gen_deliverables.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="gendlv_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


def write(text: str, enc: str = "utf-8") -> Path:
    _n[0] += 1
    p = TMP / f"t{_n[0]}.csv"
    p.write_text(text, encoding=enc)
    return p


def run(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = gd.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


IO_HEAD = "表名,名称,地址,数据类型,注释,保持,模块,点位类型"


def io_table(*rows: str) -> str:
    return "\n".join([IO_HEAD, *rows]) + "\n"


def cfg_table(*rows: dict) -> str:
    """按 constraint_check 的列名填配置表，不用手数逗号。"""
    import constraint_check as cc
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([cc.COL_ALIAS[k][1] for k in cc.DEMO_COLS])
    for r in rows:
        w.writerow([r.get(k, "") for k in cc.DEMO_COLS])
    return buf.getvalue()


# ---------------------------------------------------------------- 1. io 校验
print("--- 1. io 校验 ---")
clean = io_table(
    "符号表,StartBtn,I0.0,BOOL,启动按钮,,CPU,DI",
    "符号表,LampRun,Q0.0,BOOL,运行指示灯,否,CPU,DO",
    "符号表,PartCount,VW100,INT,产量计数,是,,V",
)
c, out = run("io", str(write(clean)))
check("干净点表退 0", c == 0, f"rc={c}")
check("干净点表报可导入 3 行", "可导入 3 行" in out and "被拒 0 行" in out)
check("按符号表分节", "按符号表分：" in out and "符号表：3 行" in out)
check("给出 symbol_import 的用法", "symbol_import.py plan" in out
      and "symbol_import.py apply" in out)
check("说明「保持」是三态", "三态" in out and "沿用原值" in out)

bad = io_table(
    "符号表,StartBtn,I0.0,BOOL,正常行,,CPU,DI",
    "符号表,StartBtn,I0.2,BOOL,重名行,,CPU,DI",
    "符号表,Dup,Q0.0,BOOL,第一次,,CPU,DO",
    "符号表,Dup2,Q0.0,BOOL,地址重复,,CPU,DO",
    "符号表,全角,Ｉ0.3,BOOL,全角地址,,CPU,DI",
    "符号表,,I0.4,BOOL,名称为空,,CPU,DI",
    "符号表,NoAddr,,BOOL,地址为空,,CPU,DI",
    "符号表,乱写,ZZ9,BOOL,认不出,,CPU,DI",
)
c, out = run("io", str(write(bad)))
check("有被拒行退 1", c == 1, f"rc={c}")
check("重名被拒", "重名" in out)
check("地址重复被拒", "重复" in out)
check("全角地址被拒", "全角" in out)
check("空名称被拒", "名称为空" in out)
check("空地址被拒", "地址为空" in out)
check("认不出的地址被拒", "认不出" in out)
check("认不出的分区被拒", "分区" in out)
check("只有两行可导入", "可导入 2 行" in out, out[:120])

c, out = run("io", str(write("表名,名称,地址\n符号表,A,I0.0\n")))
check("少列也能跑（只认名称与地址）", c == 0, f"rc={c}")

c, out = run("io", str(write("名称,地址\nA,I0.0\n")))
check("没有表名列补「符号表」", c == 0)

c, out = run("io", str(write("名称\nA\n")))
check("缺地址列退 3", c == 3, f"rc={c}")

c, out = run("io", str(TMP / "不存在.csv"))
check("文件不存在退 3", c == 3, f"rc={c}")

c, out = run("io", str(write("")))
check("空文件退 3", c == 3, f"rc={c}")

# ---------------------------------------------------------------- 2. io 输出
print("--- 2. io 输出形态 ---")
outp = TMP / "sym.csv"
c, out = run("io", str(write(clean)), "--out", str(outp))
check("--out 写文件成功", c == 0 and outp.exists())
text = outp.read_text(encoding="utf-8-sig")
head = text.splitlines()[0]
check("默认八列", head.split(",") == list(gd.IO_COLS), head)
check("前六列是导入契约",
      head.split(",")[:6] == ["表名", "名称", "地址", "数据类型", "注释", "保持"])
check("地址被转成大写", ",Q0.0," in text)
rows = list(csv.reader(io.StringIO(text)))[1:]
addrs = [r[2] for r in rows]
check("按分区与字节排序", addrs == ["I0.0", "Q0.0", "VW100"], str(addrs))
check("输出是 utf-8-sig（Excel 不乱码）",
      outp.read_bytes()[:3] == b"\xef\xbb\xbf")

outp2 = TMP / "sym6.csv"
c, out = run("io", str(write(clean)), "--out", str(outp2), "--no-meta")
head2 = outp2.read_text(encoding="utf-8-sig").splitlines()[0]
check("--no-meta 只剩六列", len(head2.split(",")) == 6, head2)

c, out = run("io", str(write(io_table("符号表,A,I0.0,BOOL,注,,"))), "--no-meta")
check("--no-meta 打屏也是六列", "模块" not in out.split("边界")[0])

# ---------------------------------------------------------------- 3. bom 归并
print("--- 3. bom 归并 ---")
cfg = cfg_table(
    {"kind": "CPU", "name": "CPU1", "fw": "V3.3", "model": "SR24",
     "retain_kb": "20"},
    {"kind": "模块", "name": "EM1", "model": "DE08"},
    {"kind": "模块", "name": "EM2", "model": "DE08"},
    {"kind": "模块", "name": "EM3", "model": "DR08"},
    {"kind": "模块", "name": "SB1", "model": "AE01"},
)
c, out = run("bom", str(write(cfg)))
check("bom 干净表退 0", c == 0, f"rc={c}")
check("bom 报型号行数", "4 个型号行" in out, out[:100])
check("bom 分类计数", "CPU 1 台" in out and "扩展模块 3 个" in out
      and "信号板 1 个" in out)
check("bom 同型号合并数量", "DE08 × 2" in out or "× 2" in out, out[:300])

outb = TMP / "bom.csv"
c, out = run("bom", str(write(cfg)), "--out", str(outb))
bt = outb.read_text(encoding="utf-8-sig")
brows = list(csv.reader(io.StringIO(bt)))
check("bom 表头九列", brows[0] == list(gd.BOM_COLS), str(brows[0]))
qty = {r[2]: r[4] for r in brows[1:]}
check("DE08 数量是 2", qty.get("DE08") == "2", str(qty))
check("DR08 的订货号来自目录",
      any(r[2] == "DR08" and r[3].startswith("6ES7288") for r in brows[1:]),
      str(brows[1:]))
check("CPU 行类别是 CPU", any(r[1] == "CPU" for r in brows[1:]))

# V3.3 起可选分支
cfg32 = cfg_table(
    {"kind": "CPU", "name": "CPU1", "fw": "V3.2", "model": "ST32"},
    {"kind": "模块", "name": "EM1", "model": "DT08"},
)
c, out = run("bom", str(write(cfg32)))
check("V3.2 下 DT08 走「V3.3 起可选」", "V3.3 起可选" in out, out[:300])
check("有要拦的行退 1", c == 1, f"rc={c}")
check("给出 V3.3 的订货号", "6ES7288-2DT08-0AA1" in out)

c, out = run("bom", str(write(cfg_table(
    {"kind": "CPU", "name": "C1", "fw": "V3.3", "model": "SR24"},
    {"kind": "模块", "name": "M1", "model": "ZZ99"}))))
check("目录里没有的型号进要拦的行", "需人工确认" in out and c == 1)

# ---------------------------------------------------------------- 4. 不借 V2 功耗
print("--- 4. 不借 V2 功耗 ---")
c, out = run("bom", str(write(cfg)))
check("G2 的 DE08 落进未核实", "DE08 × 2" in out.split("未核实")[1]
      if "未核实" in out else False, out[:400])
check("G2 的 DR08 落进未核实", "DR08 × 1" in out.split("未核实")[1]
      if "未核实" in out else False)
check("绝不出现 V2 的 105 mA", "105 mA" not in out)
check("绝不出现 V2 的 120 mA", "120 mA" not in out)
check("绝不出现 V2 的 50 mA", "50 mA" not in out)
check("明说「不计入合计」", "不计入合计" in out)
check("边界写明不借 V2 数字", "不借它的数字" in out)

key = gd._power_key("DE08", True)
check("G2 型号只查 _V33 键", key is None, str(key))
check("非 G2 型号才按原名查", gd._power_key("DR16", False) == "DR16")

# ---------------------------------------------------------------- 5. sysblock
print("--- 5. sysblock ---")
# sysblock 要的是「带轴 / HSC / PID / 通信口」的整张配置表，用工具自带的样本
c, out = run("sysblock", str(write(gd._demo_cfg_csv())))
check("sysblock 退 0", c == 0, f"rc={c}")
for sec in ("## 一、保持区", "## 二、PID 回路分配",
            "## 三、高速计数器通道与引脚", "## 四、PTO 轴与占用的输出点",
            "## 五、通信端口与要调的库", "## 边界"):
    check(f"有「{sec.strip('# ')}」这一节", sec in out)
check("保持区上限来自 claims（SR24 40 KB）", "40 KB" in out
      and "spec.sr24.retain_area_kb" in out)
check("写出表里填的需求值", "20 KB" in out)
check("建议口径标 inferred", "inferred" in out)
check("SR24 配 PTO 轴提示配不出来", "配不出来" in out)
check("PID 上限来自 claims", "16 路" in out and "spec.sr24.pid_loops" in out)

cfg2 = cfg_table(
    {"kind": "CPU", "name": "CPU1", "fw": "V3.2", "model": "ST32"},
    {"kind": "轴", "name": "X轴", "axis": "PTO", "q": "Q0.0,Q0.1",
     "use": "PTO"},
    {"kind": "轴", "name": "E1", "axis": "编码器"},
    {"kind": "HSC", "name": "H6", "ch": "6", "pin": "I0.6"},
    {"kind": "PID", "name": "P0", "loop": "0"},
    {"kind": "通信口", "name": "端口0", "port": "0", "role": "主站"},
)
c, out = run("sysblock", str(write(cfg2)))
check("ST32 保持区上限标未核实", "未核实" in out)
check("HSC 表里有 HSC6", "| HSC6 |" in out)
check("PTO 表里有轴", "| X轴 |" in out)
check("端口表给出主站库", "MBUS_CTRL" in out)

c, out = run("sysblock", str(write("类别,名称\n轴,A1\n")))
check("没有 CPU 行时提示未核实", "没有「类别=CPU」" in out)

c, out = run("sysblock", str(TMP / "没有.csv"))
check("sysblock 文件不存在退 3", c == 3, f"rc={c}")

# ---------------------------------------------------------------- 6. demo 与退码
print("--- 6. demo 与退码 ---")
c, out = run("demo", "io")
check("demo io 退 0", c == 0)
check("demo io 八行", len(out.strip().splitlines()) == 9,
      str(len(out.strip().splitlines())))
c, out = run("demo", "bom")
check("demo bom 十一行", len(out.strip().splitlines()) == 12,
      str(len(out.strip().splitlines())))
c, out = run("demo", "sysblock")
check("demo sysblock 与 bom 同一份", "类别,名称,固件,型号" in out)

p = write(gd._demo_io())
c, out = run("io", str(p))
check("demo 点表跑出来有被拒行", c == 1 and "被拒 3 行" in out, out[:120])

# ---------------------------------------------------------------- 7. 只读
print("--- 7. 只读 ---")
check("不联网", not any(x in SRC for x in ("socket", "urllib", "requests",
                                          "http://", "https://")))
check("不连设备", not any(x in SRC for x in ("snap7", "connect_to", "s7client")))
check("源码是纯 LF",
      b"\r\n" not in (ROOT / "scripts" / "gen_deliverables.py").read_bytes())
check("没有第三方依赖",
      not any(x in SRC for x in ("import numpy", "import pandas")))
check("只写 --out 指定的文件",
      SRC.count("write_text(") == 2 and "os.remove" not in SRC,
      str(SRC.count("write_text(")))
check("数字不新造：从 claims 与 catalog 读",
      "_claims.value(" in SRC and "_claims.catalog(" in SRC)
check("与 constraint_check 共用归一化", "_cc.normalize(" in SRC)
check("BOUNDARY 里没有 markdown 粗体",
      "**" not in re.search(r"BOUNDARY = \[(.*?)\n\]", SRC, re.S).group(1))

# ---------------------------------------------------------------- 8. 文档
print("--- 8. 文档 ---")
check("文档五个二级标题", len(re.findall(r"^## ", DOC, re.M)) == 5,
      str(len(re.findall(r"^## ", DOC, re.M))))
check("文档点名三个子命令",
      all(f"`{x}`" in DOC for x in ("io", "bom", "sysblock")))
check("文档写清 io 的六列契约", "表名,名称,地址,数据类型,注释,保持" in DOC)
check("文档写清不借 V2 功耗", "不借" in DOC and "V2" in DOC)
check("文档写清 2 不用", "不用 2" in DOC or "不使用 2" in DOC)
check("文档是 CRLF",
      b"\r\n" in (ROOT / "references" / "gen-deliverables.md").read_bytes())

# ---------------------------------------------------------------- 汇总
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(1 if FAIL else 0)
