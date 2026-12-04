#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""deploy_awl.py — 把 AWL 文本部署成一个真工程，并用**三方证据**判定成败。

⚠ 这个脚本会启动 MicroWIN 实例（`pure_cli=false`），单次约 6～20 秒，跑完自动清场。

为什么需要它：上游 `autoflow.deploy` 的五关把 `COMPILE ret=0` 当硬门槛，
但本机实测（2026-11-27，V2.8 引擎）：

    deploy 日志：IMPORTPOU ret=0 → COMPILE ret=-1(0xffffffff) out=65535,65535
    deploy 判定：stage2_compile = FAIL  → 提前返回，后续三关全 null
    独立 VALIDATE：MAIN  nets=1  invalid=[]  all_valid=true  completed=true

也就是说 **COMPILE 的 -1 在这个引擎版本上是假阴性**：程序本身是有效的，
上游却据此判定失败并中止。更麻烦的是它中止后走的是 `SAVE` 分支——
而 `SAVE` 不保存变量表，所以带 `symbols=` 的部署会**静默丢符号**。

于是本工具不复用那套判定，而是三方交叉：

  1. 引擎日志（IMPORTPOU / SAVE 的 ret）
  2. **独立 VALIDATE**（POU_IsValidNet 真值，只读、不导入不编译）
  3. **离线读回**（`v2_unpack` / `v3_unpack` 重新解析落盘文件：块清单、符号名）

三条都对才算通过。任何一条对不上就明说哪一条不对，不笼统说"成功/失败"。

安全约定：
  · `--project` 只当**模板**，永远不原地改：先复制到临时工作目录，改的是副本；
  · 结果写到 `--out`（默认与 AWL 同目录），原工程字节不动；
  · 引擎调用走 `quiet_engine`（隐藏启动 + 前后 PID 差集清 `commL8Host.exe`）。

用法：
  python deploy_awl.py main.awl --project 底座.smart --out 生成.smart
  python deploy_awl.py main.awl sub.awl --project 底座.smart --symbols "启动=I0.0,停止=I0.1"
  python deploy_awl.py main.awl --project 底座.smart --json

退出码：0 三方证据全过；1 有任一条不过；2 参数/依赖/读取错误；3 缺 smart200_mcp。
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
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def _parse_symbols(text: str | None) -> dict[str, str]:
    """`"启动=I0.0,停止=I0.1"` → {"启动": "I0.0", "停止": "I0.1"}。"""
    out: dict[str, str] = {}
    for part in (text or "").split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise ValueError(f"符号格式应为 名称=地址：{part}")
        name, addr = part.split("=", 1)
        out[name.strip()] = addr.strip()
    return out


def _offline(path: Path) -> dict:
    """落盘文件离线读回：块清单 + 用户符号名。读不了不抛异常，返回 error。"""
    import symbol_audit as sa
    import v2_unpack as v2
    import v3_unpack as v3

    try:
        head = path.read_bytes()[:4]
        if head in v2.MAGIC:
            _meta, body = v2.load(path)
            blocks = [b["name"] for b in v2.parse_blocks(body)]
            symbols = v2.parse_symbols(body)
        else:
            _ver, _flags, zf = v3.load(path)
            names = [v3.decode_name(i) for i in zf.infolist()]
            blocks = v3.blocks_of(names)
            tgt = next((i for i in zf.infolist()
                        if i.filename.endswith("m_mGlbVarTables.xml")), None)
            symbols = v3.parse_symbols(zf, tgt) if tgt else []
        user = sorted({s["name"] for s in symbols
                       if s.get("name") and s.get("table", "") not in sa.SYSTEM_TABLES})
        return {"blocks": blocks, "user_symbols": user,
                "size": path.stat().st_size}
    except SystemExit as exc:
        return {"error": f"离线读取失败（exit {exc.code}）"}
    except Exception as exc:  # noqa: BLE001
        return {"error": f"离线读取失败：{type(exc).__name__}"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="把 AWL 部署成工程（只改副本；引擎日志 + 独立 VALIDATE + 离线读回三方交叉）")
    ap.add_argument("awl", nargs="+", type=Path, help="AWL 文件（主程序可放任意位置，会自动前置）")
    ap.add_argument("--project", type=Path, required=True, help="模板工程（只读，不会原地改）")
    ap.add_argument("--out", type=Path, help="结果工程路径（默认与第一个 AWL 同目录）")
    ap.add_argument("--symbols", help='符号表，如 "启动=I0.0,停止=I0.1"')
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--timeout", type=int, default=180, help="引擎调用超时秒数（默认 180）")
    args = ap.parse_args(argv)

    for f in args.awl:
        if not f.is_file():
            print(f"AWL 不存在：{f}", file=sys.stderr)
            return 2
    if not args.project.is_file():
        print(f"模板工程不存在：{args.project}", file=sys.stderr)
        return 2
    try:
        symbols = _parse_symbols(args.symbols)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    try:
        import quiet_engine
        from smart200_mcp import autoflow
    except ImportError as exc:
        print(f"缺依赖：{exc}。需要本机装有 smart200_mcp（用 SMART200_PY 指定解释器）。",
              file=sys.stderr)
        return 3

    out = args.out or (args.awl[0].parent / (args.project.stem + "_生成" + args.project.suffix))
    work = Path(tempfile.mkdtemp(prefix="deployawl-"))
    target = work / args.project.name
    shutil.copy2(args.project, target)          # 只在副本上动手，模板工程字节不变
    src_size = args.project.stat().st_size

    report: dict = {
        "pure_cli": False,
        "template": str(args.project),
        "working_copy": str(target),
        "out": str(out),
        "awl": [str(f) for f in args.awl],
        "symbols_requested": symbols,
        "stage": {},
    }

    t0 = time.time()
    try:
        dep = quiet_engine.run(
            lambda: autoflow.deploy([str(f) for f in args.awl],
                                    project_path=str(target), symbols=symbols or None)
        )
    except Exception as exc:  # noqa: BLE001
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["elapsed_s"] = round(time.time() - t0, 1)
        print(json.dumps(report, ensure_ascii=False, indent=2) if args.json
              else f"部署抛异常：{report['error']}", file=sys.stderr)
        return 1
    report["elapsed_s"] = round(time.time() - t0, 1)
    report["stage"]["deploy"] = {k: dep.get(k) for k in
                                 ("stage1_structure", "stage2_compile", "stage3_engine_validate",
                                  "stage4_roundtrip", "stage5_persisted", "passed")}
    report["stage"]["deploy_log"] = (dep.get("detail") or {}).get("log")

    # ---- 第 2 条证据：独立 VALIDATE（不信 COMPILE 的返回值）----
    blocks = list(((dep.get("detail") or {}).get("blocks") or {}).values())
    if blocks:
        t1 = time.time()
        try:
            val = quiet_engine.run(lambda: autoflow.validate_project(str(target), blocks))
            report["stage"]["validate"] = val
        except Exception as exc:  # noqa: BLE001
            report["stage"]["validate"] = {"error": f"{type(exc).__name__}: {exc}"}
        report["elapsed_s"] = round(report["elapsed_s"] + time.time() - t1, 1)

    # ---- 第 3 条证据：离线读回落盘文件 ----
    offline = _offline(target)
    report["stage"]["offline"] = offline
    offline_ok = ("error" not in offline
                  and all(b in offline.get("blocks", []) for b in blocks)
                  and all(n in offline.get("user_symbols", []) for n in symbols))
    report["stage"]["offline_ok"] = offline_ok

    validate_ok = bool((report["stage"].get("validate") or {}).get("all_valid"))
    report["verdict"] = {
        "program_imported": all(b in (offline.get("blocks") or []) for b in blocks) if blocks else False,
        "program_valid": validate_ok,
        "symbols_persisted": offline_ok if symbols else None,
        "upstream_passed": bool(dep.get("passed")),
    }
    report["ok"] = bool(blocks) and validate_ok and offline_ok

    # 落盘：把改好的副本写到 out
    shutil.copy2(target, out)
    report["written"] = str(out)
    report["template_untouched"] = args.project.stat().st_size == src_size

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        v = report["verdict"]
        print(f"模板：{args.project}（{src_size} B，未被改动：{report['template_untouched']}）")
        print(f"AWL：{len(args.awl)} 个，块：{', '.join(blocks) or '—'}")
        print(f"引擎日志：")
        for line in (report["stage"].get("deploy_log") or []):
            print(f"  {line}")
        print(f"上游五关：{report['stage']['deploy']}")
        val = report["stage"].get("validate") or {}
        print(f"独立 VALIDATE：all_valid={val.get('all_valid')}  "
              f"blocks={json.dumps(val.get('blocks'), ensure_ascii=False)}")
        print(f"离线读回：块 {offline.get('blocks')}  用户符号 {offline.get('user_symbols')}")
        print(f"\n判定：程序导入={v['program_imported']}  程序有效={v['program_valid']}  "
              f"符号落盘={v['symbols_persisted']}")
        if not v["upstream_passed"] and v["program_valid"]:
            print("注意：上游五关判 FAIL，但独立 VALIDATE 说程序有效——"
                  "本机 V2.8 引擎的 `COMPILE ret=-1` 是假阴性，不能当唯一判据。")
        if symbols and not v["symbols_persisted"]:
            print("注意：符号**没有**落盘。V2.8 的 SAVE 不保存变量表、SAVEAS 会崩，"
                  "带 symbols 的部署在这条路径上会静默丢符号；请改用软件里手工改，"
                  "或换 V3 工程走 SAVEAS。")
        print(f"\n已写出：{out}（{report['elapsed_s']}s，引擎实例 {2 if blocks else 1} 次）")
    return 0 if report["ok"] else 1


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
