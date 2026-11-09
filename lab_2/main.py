from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from funny.lexer_adapter import load_transitions, tokenize, LexError
from funny.parser import parse


def default_transitions_path() -> str:
    candidates = [
        os.path.normpath(os.path.join(HERE, "..", "hw_1", "output",
                                      "transitions.py")),
        os.path.normpath(os.path.join(HERE, "..", "..", "hw_1", "output",
                                      "transitions.py")),
        os.path.normpath(os.path.join(HERE, "..", "..", "output",
                                      "transitions.py")),
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return ""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Funny parser (LL(1))")
    ap.add_argument("file", help="path to .funny source file")
    ap.add_argument("--format", choices=["json", "text"], default="text")
    ap.add_argument("--transitions", default=None)
    args = ap.parse_args(argv)

    trans_path = args.transitions or default_transitions_path()
    if not trans_path or not os.path.isfile(trans_path):
        print("error: transitions.py not found.", file=sys.stderr)
        return 1

    with open(args.file, "r", encoding="utf-8") as f:
        text = f.read()

    try:
        trans = load_transitions(trans_path)
    except Exception as e:
        print(f"error: failed to load transitions: {e}", file=sys.stderr)
        return 1

    try:
        tokens = tokenize(text, trans)
    except LexError as e:
        print(str(e), file=sys.stderr)
        return 1

    program, errors = parse(tokens)

    if args.format == "json":
        print(json.dumps(program.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(program)

    if errors:
        print("\n--- diagnostics ---", file=sys.stderr)
        for e in errors:
            print(str(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())