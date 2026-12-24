# -*- coding: utf-8 -*-
"""
3 个完整对话测试用例: 正常流程 / 中途修改信息 / 信息缺失补充。
记录并展示完整对话日志 (含 NLU/DST/DPL/NLG 中间输出)。
运行: python tests/test_dialogues.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from src.dialogue import DialogueSystem

CASES = [
    {
        "name": "用例一：正常预订流程",
        "desc": "一次性提供全部槽位并确认预订",
        "utterances": [
            "我要订一张从北京到上海的机票",
            "明天出发",
            "两位乘客",
            "确认",
        ],
    },
    {
        "name": "用例二：中途修改信息",
        "desc": "对话过程中修改目的地槽位",
        "utterances": [
            "我要订机票",
            "从北京到广州",
            "明天出发",
            "不对，改成到深圳",
            "一位乘客",
            "确认",
        ],
    },
    {
        "name": "用例三：信息缺失补充",
        "desc": "首轮只说去北京，后续逐步补齐槽位，考察上下文继承",
        "utterances": [
            "我要去北京",
            "明天出发",
            "从上海走",
            "一位乘客",
            "确认",
        ],
    },
]


def run_case(case):
    ds = DialogueSystem(verbose=True)
    print("\n" + "=" * 70)
    print(case["name"], "-", case["desc"])
    print("=" * 70)
    ds.start()
    for u in case["utterances"]:
        ds.step(u)
    # 保存该用例日志
    out = ROOT / "output" / f"dialogue_{case['name'].split('：')[0][-2:]}.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"case": case["name"], "desc": case["desc"],
                   "utterances": case["utterances"], "logs": ds.logs,
                   "final_state": ds.tracker.snapshot()}, f, ensure_ascii=False, indent=2)
    return out


if __name__ == "__main__":
    outputs = [run_case(c) for c in CASES]
    print("\n对话日志已保存:")
    for o in outputs:
        print("  -", o)
