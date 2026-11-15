"""Демо к вопросу защиты: r = y + 1 + z даёт ровно 2 ошибки, а не 5.

Запуск:  python3 demo.py
Показывает тип каждой части выражения и список ошибок, затем проверяет,
что ошибок ровно 2 (по одной на 'y' и на 'z').
"""

import sys

from language.parser import parse
from language.checker import SemanticChecker

SRC = """var r: int = 0;
r = y + 1 + z;
"""


def show(expr, depth=0):
    """Печатает дерево выражения с типами, назначенными анализатором."""
    pad = "    " * depth
    name = type(expr).__name__
    extra = getattr(expr, "name", None) or getattr(expr, "op", None) \
        or getattr(expr, "value", "")
    print(f"{pad}{name} {extra}  ->  тип: {expr.type}   (позиция {expr.span})")
    for child in (getattr(expr, "left", None), getattr(expr, "right", None)):
        if child is not None:
            show(child, depth + 1)


def main():
    print("Программа:")
    for i, line in enumerate(SRC.splitlines(), 1):
        print(f"  {i}| {line}")

    program = parse(SRC)
    _, errors = SemanticChecker().run(program)

    print("\nТипы частей выражения  y + 1 + z  (ERROR = «фиктивный» тип после ошибки):")
    assign = program.decls[1]
    show(assign.value)

    print("\nОшибки:")
    for e in errors:
        print(f"  {e}")

    print(f"\nВсего ошибок: {len(errors)}")
    ok = (len(errors) == 2
          and [e.code for e in errors] == ["E001", "E001"]
          and [str(e.span) for e in errors] == ["2:5", "2:13"])
    print("РЕЗУЛЬТАТ: ровно 2 ошибки (E001 для y и для z) — каскада нет"
          if ok else "РЕЗУЛЬТАТ: НЕОЖИДАННЫЙ вывод!")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())