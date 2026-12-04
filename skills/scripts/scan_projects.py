#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scan_projects.py — 扫描 S7-200 SMART 工程库，按主题分类，回答"有没有 XX 的例子"。

纯本地、只读、免付费。不解析 .smart 二进制内容，只按文件名分类（二进制不可文本解析）。
默认扫描 D:/PLC/smart200/，可用 --root 覆盖；路径运行时探测，不写死盘符做逻辑判断。

用法：
  python scan_projects.py                          # 全库按主题汇总
  python scan_projects.py 高速计数                  # 查某关键词
  python scan_projects.py Modbus --json            # 机器可读
  python scan_projects.py --versions               # 看 V2/V3 分布
  python scan_projects.py --dirs                   # 看目录职责

退出码：0 正常；2 根目录不存在；3 无匹配结果。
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
import sys
from collections import defaultdict
from pathlib import Path

DEFAULT_ROOT = Path("D:/PLC/smart200")

# 主题规则：(名称, 关键词元组)。顺序决定归属优先级——先匹配到的优先。
TOPICS = [
    ("通信", ("modbus", "tcp", "profinet", "get put", "getput", "主站", "从站",
              "变频器", "pro练习")),
    ("高速计数与中断", ("高速计数", "编码器", "中断", "高速中断")),
    ("运动与脉冲", ("脉冲", "运动控制", "步进", "伺服", "转矩", "速度控制", "Z轴", "插补",
                    "G2", "三角形", "三菱", "图形", "轴")),
    ("数据运算", ("四则", "取反", "wand", "wor", "wxor", "shrb", "表格", "抛物", "弧度",
                  "三角函数", "画个方块", "时钟", "运行时间", "购物", "转化")),
    ("定时器顺序", ("定时器", "闪烁", "顺启", "先入信号", "红绿灯", "喷泉", "彩灯", "顺序控制")),
    ("基础逻辑", ("点动", "自锁", "互锁", "7个灯", "星三角", "小车", "洗衣机", "搅拌机",
                  "售货机", "灌装机", "污水处理厂", "实践项目", "循环控制灯")),
    ("模拟量与PID", ("模拟量", "scale", "pid", "实时采集")),
]

DIR_HINTS = {
    "smart200项目": "主练习库（绝大多数 .smart 工程都在这里）",
    "笔记": "PDF/DOCX 手册与向导说明，含灌装机资料附件",
    "图片": "约 160 张软件/微信截图，按日期命名",
    "备份_20261013": "通信类工程早期备份（Modbus RTU/TCP 主站从站）",
}


def classify(name: str) -> str:
    low = name.lower()
    for topic, kws in TOPICS:
        if any(k.lower() in low for k in kws):
            return topic
    return "其他"


def scan(root: Path) -> list[dict]:
    out: list[dict] = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        if p.suffix.lower() in (".smart", ".smartlib", ".smartv3"):
            out.append({
                "name": p.stem,
                "path": str(p),
                "kind": p.suffix.lower(),
                "topic": classify(p.stem),
                "dir": p.parent.name,
            })
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="扫描 S7-200 SMART 工程库并按主题分类")
    ap.add_argument("keyword", nargs="?", help="按文件名关键词过滤")
    ap.add_argument("--root", default=str(DEFAULT_ROOT), help="工程库根目录")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--versions", action="store_true", help="统计 V2/V3 工程分布")
    ap.add_argument("--dirs", action="store_true", help="列出目录职责")
    args = ap.parse_args()

    root = Path(args.root)
    if not root.exists():
        print(f"根目录不存在：{root}", file=sys.stderr)
        return 2

    if args.dirs:
        for d, hint in DIR_HINTS.items():
            print(f"{d:<20} {hint}")
        return 0

    items = scan(root)
    if args.keyword:
        kw = args.keyword.lower()
        items = [x for x in items if kw in x["name"].lower()]
        if not items:
            print(f"没有匹配「{args.keyword}」的工程", file=sys.stderr)
            return 3

    if args.versions:
        stat = defaultdict(int)
        for x in items:
            stat[x["kind"]] += 1
        for k in sorted(stat):
            print(f"{k:<12} {stat[k]}")
        return 0

    if args.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return 0

    if args.keyword:
        print(f"匹配「{args.keyword}」：{len(items)} 个")
        for x in items:
            print(f"  [{x['topic']}] {x['name']}")
            print(f"      {x['path']}")
        return 0

    by_topic: dict[str, list[str]] = defaultdict(list)
    for x in items:
        by_topic[x["topic"]].append(x["name"])
    print(f"共 {len(items)} 个工程文件\n")
    for topic in [t[0] for t in TOPICS] + ["其他"]:
        names = by_topic.get(topic, [])
        if not names:
            continue
        print(f"## {topic}（{len(names)}）")
        for n in names:
            print(f"  - {n}")
        print()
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
