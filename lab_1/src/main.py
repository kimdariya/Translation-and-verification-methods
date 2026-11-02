import sys
import os

# Добавляем папку src в путь, чтобы импорты работали
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tokens import TOKENS
from lexer_core import build_dfa, dump_dfa


def main():
    print("Building DFA...")
    dfa, before, after = build_dfa(TOKENS)

    print(f"DFA states before minimization: {before}")
    print(f"DFA states after minimization:  {after}")
    print(f"Trap state: {dfa.trap}")

    # Надёжный путь к папке output (рядом с src)
    base_dir = os.path.dirname(os.path.abspath(__file__))
    out_dir = os.path.join(base_dir, "..", "output")
    os.makedirs(out_dir, exist_ok=True)

    json_path = os.path.join(out_dir, "dfa.json")
    py_path = os.path.join(out_dir, "transitions.py")

    dump_dfa(dfa, json_path, py_path)
    print(f"Saved: {json_path}")
    print(f"Saved: {py_path}")


if __name__ == "__main__":
    main()