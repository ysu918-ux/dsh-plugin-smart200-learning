#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_unpack_info.py — 解包工具的信息提取回归（CPU 型号 / CPU 固件 / 类型库）。

背景：上游断言"离线拿不到当前 CPU 型号（工程存的是模块 ID），改由 UI 层读"。
实测**两种格式都能离线拿到**：
  · V3 `devproj` 明文 XML 里有 `<device DeviceType="CPU ST40">` 与 `<DeviceVer>V03.00.01_..`
  · V2 解压体里有结构化记录 `[u16 长度][型号][0x00][u16 长度][固件 Vxx.xx.xx_..]`

但必须说清：这是**工程里配的型号**，不是从 PLC 读回来的型号。两者可能不一致
（上游遇到过工程配 ST20、实际硬件 ST32 的现场件）。所以断言里也验"标注口径"。

这里不造完整工程文件，只喂最小字节片段与最小 zip，跑得快也不依赖本机真实工程。

用法：python tests/test_unpack_info.py
退出码：0 全通过；1 有失败。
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


import io
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import v2_unpack as v2  # noqa: E402
import v3_unpack as v3  # noqa: E402


def devproj_zip(xml: str, entry: str = "工程/工程.devproj") -> zipfile.ZipFile:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(entry, xml)
    buf.seek(0)
    return zipfile.ZipFile(buf)


def main() -> int:
    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  {detail}" if not cond else ""))
        if not cond:
            failures += 1

    # ---------- V2：结构化 CPU 记录 ----------
    body = b"\x08\x00CPU ST30\x00" + b"\x15\x00" + b"V02.05.01_00.00.01.00"
    cpu = v2._parse_cpu(body)
    check("V2 取到型号", cpu.get("cpu_model") == "CPU ST30", str(cpu))
    check("V2 取到 CPU 固件", cpu.get("cpu_firmware") == "V02.05.01_00.00.01.00", str(cpu))

    for model in ("CPU SR60", "CPU CR40", "CPU ST20"):
        raw = b"\x08\x00" + model.encode() + b"\x00" + b"\x15\x00" + b"V02.08.00_00.00.00.00"
        got = v2._parse_cpu(raw)
        check(f"V2 识别 {model}", got.get("cpu_model") == model, str(got))

    check("V2 无型号串时返回空", v2._parse_cpu(b"\x00" * 64) == {}, str(v2._parse_cpu(b"\x00" * 64)))

    # 只有型号、后面没有固件串（截断），不能崩也不能瞎编
    partial = v2._parse_cpu(b"\x08\x00CPU ST40\x00")
    check("V2 只有型号时也返回型号", partial.get("cpu_model") == "CPU ST40", str(partial))
    check("V2 固件缺失时不编造", "cpu_firmware" not in partial, str(partial))

    # ---------- V3：devproj XML ----------
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<device version="31" name="夹具工程" MajorVersion="302" MinorVersion="0" '
        'BuildNumber="0" DeviceType="CPU ST32">'
        '<creation>V03.02.00.00_00.00.00.02</creation>'
        '<DeviceVer>V03.02.00_00.00.00.00</DeviceVer>'
        '<TimeOBCompiled>2026-11-20 17:43:04.656</TimeOBCompiled>'
        '<TimeDBCompiled>2026-11-20 17:02:45.878</TimeDBCompiled>'
        '</device>'
    )
    dev = v3.parse_device(devproj_zip(xml))
    check("V3 取到 CPU 型号", dev.get("DeviceType") == "CPU ST32", str(dev))
    check("V3 取到 CPU 固件", dev.get("DeviceVer") == "V03.02.00_00.00.00.00", str(dev))
    check("V3 取到建工程的软件版本", dev.get("creation") == "V03.02.00.00_00.00.00.02", str(dev))
    check("V3 取到上次编译时间", dev.get("TimeOBCompiled", "").startswith("2026-11-20"), str(dev))
    check("V3 型号名不被空格截断", " " in dev.get("DeviceType", ""), str(dev))

    check("V3 没有 devproj 时返回空", v3.parse_device(devproj_zip("<x/>", entry="a/b.xml")) == {})

    # ---------- V3：类型库（m_aUdtTable.xml） ----------
    typelist = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<Typelist>'
        '<TypeArray name="REAL[4]" size="4" typeclass="Array" baseclass="REAL"/>'
        '<TypeFBUserDef name="FB_0" size="0" typeclass="Userdef"/>'
        '<TypeFBUserDef name="MC_Power" size="3" typeclass="Userdef">'
        '<UserDefElement iecname="Axis" type="SYS_AXIS*" vartype="VAR"/>'
        '<UserDefElement iecname="Enable" type="BOOL" vartype="VAR"/>'
        '<UserDefElement iecname="ErrorID" type="WORD" vartype="VAR"/>'
        '</TypeFBUserDef>'
        '</Typelist>'
    )
    lib = v3.parse_types(devproj_zip(typelist, entry="工程/m_aUdtTable.xml"))
    check("类型库取到数组类型", [a["name"] for a in lib["arrays"]] == ["REAL[4]"], str(lib["arrays"]))
    check("数组元素个数与基类型",
          lib["arrays"][0]["size"] == "4" and lib["arrays"][0]["base"] == "REAL", str(lib["arrays"]))
    names = [t["name"] for t in lib["types"]]
    check("类型库取到 FB 定义", names == ["FB_0", "MC_Power"], str(names))
    check("FB 成员表完整",
          [m["name"] for m in lib["types"][1]["members"]] == ["Axis", "Enable", "ErrorID"],
          str(lib["types"][1]["members"]))
    check("成员类型带出来",
          [m["type"] for m in lib["types"][1]["members"]] == ["SYS_AXIS*", "BOOL", "WORD"],
          str(lib["types"][1]["members"]))
    check("size 当成员数不当字节数", lib["types"][1]["size"] == "3", str(lib["types"][1]))
    check("空 FB 不崩且成员为空",
          lib["types"][0]["members"] == [], str(lib["types"][0]))
    check("没有类型库文件时返回空",
          v3.parse_types(devproj_zip("<x/>", entry="a/b.xml")) == {"arrays": [], "types": []})

    # ---------- 口径：必须说"工程里配的"，不能说成"从 PLC 读回的" ----------
    src = (ROOT / "scripts" / "v2_unpack.py").read_text(encoding="utf-8")
    src3 = (ROOT / "scripts" / "v3_unpack.py").read_text(encoding="utf-8")
    check("V2 输出带'不是从 PLC 读回的'口径", "不是从 PLC 读回的" in src)
    check("V3 输出带'不是从 PLC 读回的'口径", "不是从 PLC 读回的" in src3)

    print(f"合计 23 项：PASS {23 - failures} / FAIL {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
