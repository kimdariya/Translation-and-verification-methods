"""CLI HW3: программа → аннотированный AST (JSON) + список семантических ошибок.

python main.py <file.lang> [--ast-only] [--json] [--semantic]

  (по умолчанию)  AST (JSON) → stdout, ошибки → stderr
  --json          один JSON {"ast": ..., "errors": [...]} → stdout
  --ast-only      только AST, ошибки не печатаются и не влияют на код возврата
  --semantic      принимается для совместимости (анализ запускается всегда)

Коды возврата: 0 — ошибок нет, 1 — синтаксические/семантические ошибки, 2 — usage/файл.
"""

import json
import sys

from language.checker import SemanticChecker
from language.parser import parse


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    flags = {a for a in argv[1:] if a.startswith("--")}
    if len(args) != 1:
        print("usage: python main.py <file.lang> [--ast-only] [--json] [--semantic]",
              file=sys.stderr)
        return 2

    path = args[0]
    try:
        with open(path, "r", encoding="utf-8") as f:
            src = f.read()
    except OSError as e:
        print(f"{path}: cannot read file: {e}", file=sys.stderr)
        return 2

    try:
        program = parse(src)
    except SyntaxError as e:
        line = getattr(e, "lineno", None) or "?"
        col = getattr(e, "offset", None) or "?"
        print(f"{path}:{line}:{col}: syntax error: {e.msg if e.msg else e}",
              file=sys.stderr)
        return 1

    ast, errors = SemanticChecker().run(program)

    if "--json" in flags:
        print(json.dumps({"ast": ast.to_dict(),
                          "errors": [e.to_dict() for e in errors]},
                         indent=2, ensure_ascii=False))
    else:
        print(json.dumps(ast.to_dict(), indent=2, ensure_ascii=False))

    if "--ast-only" in flags:
        return 0

    if errors:
        print("\n=== Errors ===", file=sys.stderr)
        for e in errors:
            print(f"{path}:{e.span}: error[{e.code}]: {e.message}", file=sys.stderr)
        return 1
    print("OK: no semantic errors", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
