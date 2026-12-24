# -*- coding: utf-8 -*-
"""
机票预订对话系统 - 主入口 (交互式命令行)
运行: python main.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from src.dialogue import DialogueSystem


def main():
    print("=" * 60)
    print("  基于传统 NLP 架构的机票预订对话系统")
    print("  (无大语言模型: jieba + sklearn + 有限状态机 + 模板NLG)")
    print("=" * 60)
    model = input("选择意图分类模型 [nb/svm，默认 nb]: ").strip() or "nb"
    ds = DialogueSystem(model=model if model in ("nb", "svm") else "nb")
    ds.start()
    print("\n提示：输入 '退出' 或 'quit' 结束对话。\n")
    while True:
        user = input("用户: ").strip()
        if not user:
            continue
        if user.lower() in ("退出", "quit", "exit", "q"):
            print("系统: 再见，祝您生活愉快！")
            break
        ds.step(user)
        print()


if __name__ == "__main__":
    main()
