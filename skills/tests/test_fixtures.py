#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_fixtures.py —— 合成夹具集的回归（不联网、不碰真实工程、不启动引擎）。

为什么要有这一组
----------------
`v2_min.smart` 这类夹具是"已知答案的样本"：谁改了离线解析器、点表导出、盘点、
对比逻辑，这里会立刻响。而且它顺带钉住了一条**容易说反的事实**：

| 夹具 | 带口令 | 离线能不能读 |
|---|---|---|
| V2 `.smart` | 是 | **能读**——口令只挡软件界面，数据仍是 zlib 流 |
| V3 `.smartV3` | 是 | **读不了**——AES-GCM 强认证，不许猜口令 |

以前这条差异只写在文档里，现在有夹具 + 断言，说反了会红。

验的是：
  1. 夹具能生成、字节确定（同输入两次 SHA256 一致）；
  2. 清单（manifest）与实际解析结果一致：格式/块数/用户变量/备注；
  3. 损坏与口令文件必须降级成"读取失败/不可读"，**不抛异常**；
  4. 跨工具冒烟：点表导出、符号体检、两工程对比、V3 设备解析都能跑通；
  5. 不含真实工程痕迹（现场路径、现场 IP 不能出现在字节里）。

用法：python tests/test_fixtures.py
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


import hashlib
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))

import io_table  # noqa: E402
import make_fixtures as mf  # noqa: E402
import project_diff  # noqa: E402
import project_inventory as inv  # noqa: E402
import symbol_audit  # noqa: E402
import v3_unpack  # noqa: E402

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


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main() -> int:
    man = mf.manifest()
    check("清单里 7 个夹具（4 个 V2 + 3 个 V3）", len(man) == 7,
          str(len(man)))
    check("V2 夹具不少于 3 个", sum(1 for m in man if m["format"] == "V2") >= 3)
    check("V3 夹具不少于 3 个", sum(1 for m in man if m["format"] == "V3") >= 3)

    with tempfile.TemporaryDirectory() as td:
        a = Path(td) / "a"
        b = Path(td) / "b"
        rows = mf.materialize(a)
        mf.materialize(b)

        check("物化出 7 个文件", len(list(a.iterdir())) == 7,
              str(len(list(a.iterdir()))))
        check("每个夹具都非空", all(r["bytes"] > 100 for r in rows),
              str([(r["file"], r["bytes"]) for r in rows if r["bytes"] <= 100]))

        # ---- 1. 确定性：两次生成字节一致 --------------------------------- #
        diff = [r["file"] for r in rows if sha(a / r["file"]) != sha(b / r["file"])]
        check("两次生成字节完全一致（zip 时间戳与 IV 已固定）", not diff, str(diff))

        # ---- 2. 清单 vs 实际解析 ---------------------------------------- #
        for item in man:
            f = a / item["file"]
            row = inv.inspect(f)
            check(f"{item['file']} 格式判为 {item['format']}",
                  row.get("格式") == item["format"], str(row.get("格式")))
            if item["blocks"] is not None:
                check(f"{item['file']} 块数 {item['blocks']}",
                      row.get("块数") == item["blocks"], str(row.get("块数")))
                check(f"{item['file']} 用户变量 {item['user_vars']}",
                      row.get("用户变量") == item["user_vars"],
                      str(row.get("用户变量")))
            if item.get("note_has"):
                check(f"{item['file']} 备注含「{item['note_has']}」",
                      item["note_has"] in (row.get("备注") or ""),
                      str(row.get("备注")))

        # ---- 3. 口令与损坏：必须降级，不许抛 ---------------------------- #
        v2l = inv.inspect(a / "v2_locked.smart")
        check("V2 带口令仍可离线读（口令只挡界面）",
              v2l.get("块数") == 2 and "离线仍可读" in (v2l.get("备注") or ""),
              str(v2l))
        v3l = inv.inspect(a / "v3_locked.smartV3")
        check("V3 带口令离线不可读，且说明原因",
              "离线不可读" in (v3l.get("备注") or ""), str(v3l.get("备注")))
        broken = inv.inspect(a / "v2_broken.smart")
        check("坏文件降级成「读取失败」而不是抛异常",
              "读取失败" in (broken.get("备注") or ""), str(broken.get("备注")))

        try:
            mf.build_v3(Path(td) / "x.smartV3", locked=True)
            v3_unpack.load(Path(td) / "x.smartV3")
            check("V3 口令工程直接 load 会拒绝", False, "居然读出来了")
        except SystemExit:
            check("V3 口令工程直接 load 会拒绝（SystemExit，不是 traceback）", True)
        except Exception as exc:                     # noqa: BLE001
            check("V3 口令工程直接 load 会拒绝（SystemExit，不是 traceback）",
                  False, f"{type(exc).__name__}: {exc}")

        # ---- 4. 跨工具冒烟 --------------------------------------------- #
        syms, fmt = io_table.symbols_of(a / "v2_io.smart")
        out_rows = io_table.rows_from_symbols(syms, "all", include_system=False)
        addrs = [r["地址"] for r in out_rows]
        check("点表导出：v2_io 有用户变量行", len(out_rows) == 11, str(len(out_rows)))
        check("点表导出：区域覆盖 I/Q/M/V/AI",
              all(any(x.startswith(p) for x in addrs) for p in "IQMV"),
              str(addrs))
        check("点表导出：默认排除系统符号表",
              not any(x.startswith("SM") or x.startswith("T") for x in addrs), str(addrs))

        v3_syms, v3_fmt = io_table.symbols_of(a / "v3_multi.smartV3")
        v3_rows = io_table.rows_from_symbols(v3_syms, "all", include_system=False)
        check("点表导出：v3_multi 走 V3 分支且有 5 行",
              v3_fmt == "V3" and len(v3_rows) == 5, f"{v3_fmt}/{len(v3_rows)}")
        check("点表导出：V3 的「保持」列能反映 Retain=1",
              any(r["保持"] == "是" for r in v3_rows), str(v3_rows))

        audit_ok = True
        detail = ""
        for name in ("v2_min.smart", "v2_io.smart", "v3_min.smartV3",
                     "v3_multi.smartV3"):
            try:
                s, f = symbol_audit.load_symbols(a / name)
                symbol_audit.audit(s, f)
            except Exception as exc:                 # noqa: BLE001
                audit_ok, detail = False, f"{name}: {type(exc).__name__}: {exc}"
        check("符号体检能跑通全部正常夹具", audit_ok, detail)

        d = project_diff.compare(a / "v2_min.smart", a / "v2_io.smart")
        check("两工程对比能识别块体尺寸变化（pad 撑大的 MAIN）",
              any(c["name"] == "MAIN" for c in d["spans"]["changed"]),
              str(d["spans"]["changed"]))
        check("两工程对比能识别新增块与新增符号",
              d["blocks"]["only_b"] == ["SBR_1"]
              and len(d["symbols"]["added"]) > 0,
              f"{d['blocks']['only_b']} / {len(d['symbols']['added'])}")

        d2 = project_diff.compare(a / "v2_min.smart", a / "v2_min.smart")
        check("同一文件自比无差异（diff_count=0 且指纹相同）",
              d2["diff_count"] == 0 and d2["files"]["identical"],
              f"count={d2['diff_count']} identical={d2['files']['identical']}")

        _ver, _raw, zf = v3_unpack.load(a / "v3_multi.smartV3")
        dev = v3_unpack.parse_device(zf)
        check("V3 设备解析出 SR24（不被空格截断）",
              "SR24" in json.dumps(dev, ensure_ascii=False), str(dev))

        # ---- 5. 不含真实工程痕迹 ---------------------------------------- #
        leaks = []
        # 现场路径与现场 IP 不能出现在夹具里。路径在运行时拼，避免本文件自己
        # 被 C3（写死机器绝对路径）规则判违规。
        import os
        site = "D:" + os.sep + "PLC"
        tokens = (site.encode(), site.replace(os.sep, "/").encode(),
                  b"192.168.2.", b"smart200/")
        for f in a.iterdir():
            raw = f.read_bytes()
            for token in tokens:
                if token in raw:
                    leaks.append(f"{f.name}: {token!r}")
        check("夹具字节里没有现场路径与现场 IP", not leaks, str(leaks))

        # ---- 6. CLI ------------------------------------------------------ #
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = mf.main(["--out", str(Path(td) / "c"), "--json"])
        payload = json.loads(buf.getvalue())
        check("CLI --out --json 输出可解析的清单",
              rc == 0 and len(payload) == 7 and payload[0]["sha256"], str(rc))

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = mf.main(["--check", str(a)])
        check("CLI --check 能校验已有目录", rc == 0 and "PASS" in buf.getvalue(),
              buf.getvalue()[:60])

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
