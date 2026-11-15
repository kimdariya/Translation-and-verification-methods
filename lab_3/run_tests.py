"""Раннер тестов HW3.

Запуск:   python run_tests.py            — прогнать всё
          python run_tests.py --update   — перегенерировать эталоны (expected/)

Три блока:
  1. INLINE_POSITIVE / INLINE_NEGATIVE — короткие программы и ожидаемые КОДЫ ошибок;
  2. tests/cases/positive/*.lang — AST сверяется с tests/expected/positive/*.json;
  3. tests/cases/negative/*.lang — ошибки сверяются с tests/expected/negative/*.err.
Дополнительно для каждой ошибки проверяется, что у неё есть позиция и сообщение.
"""

import glob
import json
import os
import sys

from language.parser import parse
from language.checker import SemanticChecker

HERE = os.path.dirname(os.path.abspath(__file__))
TESTS = os.path.join(HERE, "tests")
CASES = os.path.join(TESTS, "cases")
EXPECTED = os.path.join(TESTS, "expected")

INLINE_POSITIVE = {
    "basic_types": 'var x: int = 1; var y: bool = true; var s: string = "hi";',
    "func_call": "func add(a: int, b: int) -> int { return a + b; } var z: int = add(1, 2);",
    "control_flow": "func f(n: int) -> int { if (n > 0) { return n; } else { return 0; } }",
    "infer_local": "var a = 42; var b = a + 1;",
    "forward_call": "func f() -> int { return g(); } func g() -> int { return 1; }",
    "global_after_fn": "var g: int = 1; func f() -> int { return g; }",
    "assign_infers": "var a; a = 1; var b: int = a;",
}

INLINE_NEGATIVE = {
    "unknown_name":   ("var x: int = y;", ["E001"]),
    "redeclare":      ("var x: int = 1; var x: int = 2;", ["E002"]),
    "type_mismatch":  ('var x: int = "str";', ["E003"]),
    "arg_count":      ("func f(a: int) -> int { return a; } var x: int = f(1, 2);", ["E008"]),
    "arg_type":       ("func f(a: int) -> int { return a; } var x: int = f(true);", ["E003"]),
    "return_mismatch": ('func f() -> int { return "no"; }', ["E003"]),
    "cond_not_bool":  ("if (1) { }", ["E003"]),
    "use_before":     ("var x: int; var y: int = x;", ["E004"]),
    # новые
    "undeclared_later": ("var y: int = x; var x: int = 1;", ["E001"]),
    "return_outside": ("return 1;", ["E005"]),
    "cannot_infer":   ("var a;", ["E006"]),
    "infer_conflict": ('var a = 1; a = "s";', ["E003"]),
    "assign_func":    ("func f() -> int { return 1; } f = 1;", ["E007"]),
    "call_non_func":  ("var x: int = 1; var y: int = x(1);", ["E007"]),
    "missing_return": ("func f() -> int { }", ["E010"]),
    "void_value":     ("func p() -> void { } var x: int = p();", ["E003"]),
    "stmt_call_unknown": ("foo(1);", ["E001"]),
    "no_cascade_unary": ("if (-y) { }", ["E001"]),
    "two_not_five":   ("var r: int = 0; r = y + 1 + z;", ["E001", "E001"]),
}


def run(src):
    _, errors = SemanticChecker().run(parse(src))
    return errors


def check_diag_quality(errs):
    """Каждая ошибка: код, непустой текст, позиция line>=1, col>=1."""
    for e in errs:
        if not (e.code and e.message and e.span.line >= 1 and e.span.col >= 1):
            return f"ошибка без позиции/текста: {e}"
    return None


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def main():
    update = "--update" in sys.argv
    total = failed = 0

    def ok(name): print(f"[ ok ] {name}")
    def fail(name, *lines):
        nonlocal failed
        failed += 1
        print(f"[FAIL] {name}")
        for l in lines:
            print(f"        {l}")

    # ── 1. inline ──
    for name, src in INLINE_POSITIVE.items():
        total += 1
        errs = run(src)
        if errs:
            fail(f"inline-positive/{name}: неожиданные ошибки", *map(str, errs))
        else:
            ok(f"inline-positive/{name}")

    for name, (src, expected) in INLINE_NEGATIVE.items():
        total += 1
        errs = run(src)
        got = sorted(e.code for e in errs)
        bad = check_diag_quality(errs)
        if got != sorted(expected) or bad:
            fail(f"inline-negative/{name}: ожидали {expected}, получили {got}",
                 *(map(str, errs)), *( [bad] if bad else []))
        else:
            ok(f"inline-negative/{name}")

    # ── 2/3. файловые тесты ──
    os.makedirs(os.path.join(EXPECTED, "positive"), exist_ok=True)
    os.makedirs(os.path.join(EXPECTED, "negative"), exist_ok=True)

    for path in sorted(glob.glob(os.path.join(CASES, "positive", "*.lang"))):
        name = os.path.basename(path)[:-5]
        total += 1
        program = parse(read(path))
        _, errs = SemanticChecker().run(program)
        if errs:
            fail(f"{name}: неожиданные ошибки", *map(str, errs))
            continue
        actual = json.dumps(program.to_dict(), indent=2, ensure_ascii=False) + "\n"
        gold = os.path.join(EXPECTED, "positive", name + ".json")
        if update:
            open(gold, "w", encoding="utf-8").write(actual)
        if not os.path.exists(gold) or read(gold) != actual:
            fail(f"{name}: аннотированный AST не совпал с эталоном {name}.json")
        elif '"type": null' in actual.replace('"declared_type": null', ''):
            # у выражений/объявлений не должно остаться неаннотированных узлов
            fail(f"{name}: в AST остались узлы с type=null")
        else:
            ok(name)

    for path in sorted(glob.glob(os.path.join(CASES, "negative", "*.lang"))):
        name = os.path.basename(path)[:-5]
        total += 1
        errs = run(read(path))
        actual = "".join(f"{e}\n" for e in errs)
        gold = os.path.join(EXPECTED, "negative", name + ".err")
        if update:
            open(gold, "w", encoding="utf-8").write(actual)
        bad = check_diag_quality(errs)
        if not errs:
            fail(f"{name}: ожидались ошибки, получено 0")
        elif bad:
            fail(f"{name}: {bad}")
        elif not os.path.exists(gold) or read(gold) != actual:
            fail(f"{name}: ошибки не совпали с {name}.err", "получено:", *actual.splitlines())
        else:
            ok(f"{name} ({len(errs)} err)")

    print(f"\n{total - failed}/{total} прошло")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
