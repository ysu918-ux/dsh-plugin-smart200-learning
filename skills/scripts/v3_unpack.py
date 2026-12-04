#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v3_unpack.py — V3 `.smartV3` 工程离线只读解包（不启动软件、不联网、不连 PLC）。

依据公开逆向文档（wpyoga/s7-200-smart-project-file，V3.x 格式文档）实现：
  · 文件头 256 B：4 B 空 + 12 B 版本串(R03.xx) + 104 B 空 + 2 B 保护标志 + 134 B 空
  · 其后为 AES-256-GCM 密文，末尾 16 B 为 GCM 认证标签
  · 未设密码的工程用默认口令 `SMART200_V3_PRJ_KEY` 的 SHA-256 派生密钥
  · IV / AAD 为固定常量；解出的是标准 zip，条目名为 GBK

能离线拿到什么（本机两例 .smartV3 实测）：
  ✅ 全局符号表 / UDT / 状态图 / 设备元数据（XML 明文）
  ✅ 块清单与各块二进制体积（MAIN/SBR/INT/FB/MC_*）
  ❌ 块的指令逻辑（.poubin 二进制段布局未逆向完）
  ❌ 数据块内容、系统块配置
  ❌ 设了密码保护的工程（GCM 强认证，无法绕过，不做猜测）

用法：
  python v3_unpack.py info   "工程.smartV3"
  python v3_unpack.py list   "工程.smartV3"
  python v3_unpack.py extract "工程.smartV3" --out ./unpacked [--force]
  python v3_unpack.py symbols "工程.smartV3" [--table "I/O 变量"] [--json]

退出码：0 成功；3 输入错（参数、路径、不是 V3 工程、缺 cryptography、工程设了密码或解密失败）。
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
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

IV = bytes.fromhex("95A634684A46A970EE907649")
AAD = bytes.fromhex("4A14B3A57BC9F492EB46879462EFB9C6")
DEFAULT_PASS = b"SMART200_V3_PRJ_KEY"
HEADER_LEN = 256
TAG_LEN = 16
FLAG_CLEAR = b"\x00\x02"
FLAG_LOCKED = b"\x00\x01"


def _aead():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        print("降级：缺少 cryptography，无法离线解密。pip install cryptography", file=sys.stderr)
        raise SystemExit(3)
    return AESGCM


def decode_name(info: zipfile.ZipInfo) -> str:
    """zip 条目名是 GBK；zipfile 无 UTF-8 标志时按 cp437 解码，需回转。"""
    raw = info.filename
    if info.flag_bits & 0x800:
        return raw
    try:
        return raw.encode("cp437").decode("gbk")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return raw


def is_locked(project: Path) -> bool:
    """只看 2 字节保护标志：口令工程离线解不开，与「格式不对」分开。"""
    with project.open("rb") as fh:
        head = fh.read(HEADER_LEN)
    return len(head) >= 122 and head[120:122] == FLAG_LOCKED


def load(project: Path) -> tuple[str, bytes, zipfile.ZipFile]:
    raw = project.read_bytes()
    if len(raw) < HEADER_LEN + TAG_LEN:
        print(f"不是 V3 工程：文件太小（{len(raw)} B）", file=sys.stderr)
        raise SystemExit(3)
    header = raw[:HEADER_LEN]
    version = header[4:16].rstrip(b"\x00").decode("ascii", "replace")
    if not version.startswith("R03"):
        print(f"不是 V3 工程：版本串为 '{version}'（V2 应为 R02，请用 V2 离线解析）", file=sys.stderr)
        raise SystemExit(3)
    flags = header[120:122]
    if flags == FLAG_LOCKED:
        print("该工程设了密码保护：离线无法解密（AES-GCM 强认证，不做口令猜测）。"
              "请用软件打开后另存为不加密副本，或走引擎注入导出。", file=sys.stderr)
        raise SystemExit(3)
    body = raw[HEADER_LEN:]
    ct, tag = body[:-TAG_LEN], body[-TAG_LEN:]
    key = hashlib.sha256(DEFAULT_PASS).digest()
    try:
        plain = _aead()(key).decrypt(IV, ct + tag, AAD)
    except Exception as exc:  # noqa: BLE001
        print(f"解密失败：{type(exc).__name__}（工程可能被口令保护或格式版本不支持）", file=sys.stderr)
        raise SystemExit(3)
    try:
        return version, flags, zipfile.ZipFile(io.BytesIO(plain))
    except zipfile.BadZipFile as exc:
        print(f"解密后不是 zip：{exc}", file=sys.stderr)
        raise SystemExit(3)


def blocks_of(names: list[str]) -> list[str]:
    out = []
    for n in names:
        if n.lower().endswith(".poubin"):
            out.append(Path(n).stem)
    return sorted(out)


def parse_device(zf: zipfile.ZipFile) -> dict[str, str]:
    """从 `.devproj`（XML 明文）取设备配置：CPU 型号 / CPU 固件 / 建工程的软件版本。

    上游曾断言"离线拿不到当前 CPU 型号，工程存的是模块 ID"——这一条对 V3 不成立：
    `devproj` 的 `<device DeviceType="CPU ST40">` 与 `<DeviceVer>V03.02.00_00.00.00.00</DeviceVer>`
    都是明文。注意它是**工程里配的型号**，不是从 PLC 读回来的型号。
    """
    import re

    target = next((i for i in zf.infolist() if i.filename.endswith(".devproj")), None)
    if target is None:
        return {}
    try:
        text = zf.read(target).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return {}
    out: dict[str, str] = {}
    m = re.search(r"<device\b([^>]*)>", text)
    if m:
        for key in ("DeviceType", "name", "MajorVersion", "MinorVersion", "BuildNumber"):
            mm = re.search(rf'{key}="([^"]*)"', m.group(1))
            if mm:
                out[key] = mm.group(1)
    for tag in ("DeviceVer", "creation", "TimeOBCompiled", "TimeDBCompiled", "TimeModify"):
        mm = re.search(rf"<{tag}>([^<]*)</{tag}>", text)
        if mm:
            out[tag] = mm.group(1)
    return out


def parse_types(zf: zipfile.ZipFile) -> dict[str, list[dict]]:
    """从 `m_aUdtTable.xml` 取类型库：数组类型 + FB/UDT 接口定义。

    这个文件名叫"UDT 表"，实际装的是**类型库**：`TypeArray`（如 `REAL[4]`）与
    `TypeFBUserDef`（如 `MC_Power`），后者带 `UserDefElement` 子元素就是成员表。
    属性 `size` 是**成员个数**，不是字节数（实测 11 个成员 → size=11）。
    """
    target = next((i for i in zf.infolist() if i.filename.endswith("m_aUdtTable.xml")), None)
    if target is None:
        return {"arrays": [], "types": []}
    try:
        root = ET.fromstring(zf.read(target))
    except ET.ParseError:
        return {"arrays": [], "types": []}
    arrays: list[dict] = []
    types: list[dict] = []
    for node in root:
        name = node.get("name", "")
        if node.tag == "TypeArray":
            arrays.append({"name": name, "size": node.get("size", ""),
                           "base": node.get("baseclass", "")})
            continue
        members = [{
            "name": el.get("iecname", ""),
            "type": el.get("type", ""),
            "kind": el.get("vartype", ""),
        } for el in node]
        types.append({"name": name, "class": node.get("typeclass", ""),
                      "size": node.get("size", ""), "members": members})
    return {"arrays": arrays, "types": types}


def cmd_info(project: Path) -> int:
    version, flags, zf = load(project)
    infos = zf.infolist()
    names = [decode_name(i) for i in infos]
    print(f"工程：{project.name}（{project.stat().st_size} B）")
    print(f"  版本串：{version}")
    print(f"  保护标志：{flags.hex()}（00 02=未加密，00 01=口令保护）")
    dev = parse_device(zf)
    if dev.get("DeviceType"):
        print(f"  CPU 型号：{dev['DeviceType']}（工程里配的，不是从 PLC 读回的）")
    if dev.get("DeviceVer"):
        print(f"  CPU 固件：{dev['DeviceVer']}")
    if dev.get("creation"):
        print(f"  建工程的软件版本：{dev['creation']}")
    if dev.get("TimeOBCompiled"):
        print(f"  上次编译：OB {dev['TimeOBCompiled']}"
              + (f" / DB {dev['TimeDBCompiled']}" if dev.get("TimeDBCompiled") else ""))
    print(f"  zip 条目：{len(infos)}")
    print(f"  程序块（{len(blocks_of(names))}）：{', '.join(blocks_of(names)) or '无'}")
    sym = [i for i in infos if i.filename.endswith("m_mGlbVarTables.xml")]
    if sym:
        rows = parse_symbols(zf, sym[0])
        filled = [r for r in rows if r["name"]]
        print(f"  符号表：{len({r['table'] for r in rows})} 张，命名变量 {len(filled)} 个")
    print("  说明：离线只能读符号表/UDT/元数据与块清单，块内指令逻辑需引擎导出 AWL。")
    return 0


def cmd_list(project: Path) -> int:
    _, _, zf = load(project)
    for info in zf.infolist():
        print(f"{info.file_size:>8} B  {decode_name(info)}")
    return 0


def cmd_types(project: Path, as_json: bool, only: str | None) -> int:
    _, _, zf = load(project)
    lib = parse_types(zf)
    if only:
        lib["types"] = [t for t in lib["types"] if only in t["name"]]
        lib["arrays"] = [a for a in lib["arrays"] if only in a["name"]]
    if as_json:
        print(json.dumps(lib, ensure_ascii=False, indent=2))
        return 0
    if not lib["types"] and not lib["arrays"]:
        print("工程内没有类型库（m_aUdtTable.xml）或其中为空", file=sys.stderr)
        return 3
    if lib["arrays"]:
        print(f"[数组类型] {len(lib['arrays'])} 个")
        for a in lib["arrays"]:
            print(f"  {a['name']:<24} 元素 {a['size']:<6} 基类型 {a['base']}")
    for t in lib["types"]:
        print(f"\n[{t['class'] or 'Type'}] {t['name']}（{len(t['members'])} 个成员）")
        if not t["members"]:
            print("  （无成员定义）")
        for m in t["members"]:
            print(f"  {m['name']:<14} {m['type']:<14} {m['kind']}")
    print(f"\n合计 {len(lib['types'])} 个类型定义、{len(lib['arrays'])} 个数组类型")
    print("说明：这是工程里的类型库（FB/UDT 接口），不是程序逻辑；成员类型取自 type 属性。")
    return 0


def cmd_extract(project: Path, out: Path, force: bool) -> int:
    _, _, zf = load(project)
    if out.exists() and any(out.iterdir()) and not force:
        print(f"目标目录非空：{out}（确认覆盖加 --force）", file=sys.stderr)
        return 3
    out.mkdir(parents=True, exist_ok=True)
    n = 0
    for info in zf.infolist():
        rel = decode_name(info)
        target = (out / rel).resolve()
        if not str(target).startswith(str(out.resolve())):
            print(f"跳过可疑路径：{rel}", file=sys.stderr)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(zf.read(info))
        n += 1
    print(f"已解出 {n} 个条目到 {out}")
    print("提示：.poubin/.dbbin/.bin 是二进制段，指令逻辑未逆向，不要当 AWL 读。")
    return 0


def parse_symbols(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> list[dict[str, str]]:
    root = ET.fromstring(zf.read(info))
    rows: list[dict[str, str]] = []
    for table in root.iter("VarTable"):
        tname = table.get("TableName") or table.get("TableType") or ""
        for member in table.iter("Member"):
            rows.append({
                "table": tname,
                "name": member.get("Name", ""),
                "addr": member.get("Addr", ""),
                "type": member.get("DataType", ""),
                "comment": member.get("Commt", "") or member.get("Comment", ""),
                "retain": member.get("Retain", ""),
                "flags": member.get("sFlags", ""),
            })
    return rows


def cmd_symbols(project: Path, table: str | None, as_json: bool) -> int:
    _, _, zf = load(project)
    target = next((i for i in zf.infolist() if i.filename.endswith("m_mGlbVarTables.xml")), None)
    if target is None:
        print("工程内没有 m_mGlbVarTables.xml（可能未定义符号表）", file=sys.stderr)
        return 3
    rows = [r for r in parse_symbols(zf, target) if r["name"]]
    if table:
        rows = [r for r in rows if table in r["table"]]
    if as_json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    cur = None
    for r in rows:
        if r["table"] != cur:
            cur = r["table"]
            print(f"\n[{cur}]")
        extra = f"  ; {r['comment']}" if r["comment"] else ""
        print(f"  {r['name']:<16} {r['addr']:<10} {r['type']:<10}{extra}")
    print(f"\n合计 {len(rows)} 个命名变量")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="V3 .smartV3 离线只读解包")
    ap.add_argument("cmd", choices=["info", "list", "extract", "symbols", "types"], help="动作：info / list / extract / symbols / types")
    ap.add_argument("project", type=Path, help=".smart 工程文件（V3.x）")
    ap.add_argument("--out", type=Path, help="extract 的目标目录")
    ap.add_argument("--force", action="store_true", help="允许写入非空目录")
    ap.add_argument("--table", help="symbols 只看指定表名（子串匹配）")
    ap.add_argument("--json", action="store_true", help="symbols/types 输出 JSON")
    ap.add_argument("--only", help="types 只看名字含该子串的类型")
    args = ap.parse_args(argv)

    if not args.project.is_file():
        print(f"工程不存在：{args.project}", file=sys.stderr)
        return 3
    if args.cmd == "info":
        return cmd_info(args.project)
    if args.cmd == "list":
        return cmd_list(args.project)
    if args.cmd == "types":
        return cmd_types(args.project, args.json, args.only)
    if args.cmd == "extract":
        if not args.out:
            print("extract 需要 --out 目录", file=sys.stderr)
            return 3
        return cmd_extract(args.project, args.out, args.force)
    return cmd_symbols(args.project, args.table, args.json)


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
