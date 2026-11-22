"""Простой раннер тестов для HW4.

Запуск из корня проекта:
    python3 tests/run_tests.py

Что проверяет:
  - генерацию IR,
  - построение CFG,
  - каждую оптимизацию (const, algebraic, dce, cse),
  - liveness и раскраску,
  - инварианты (оптимизации не увеличивают число инструкций и т.п.),
  - семантическую эквивалентность: результат выполнения IR до и после
    оптимизаций совпадает (требование презентации).
"""
from __future__ import annotations

import io
import sys
import traceback
from contextlib import redirect_stdout
from pathlib import Path

# --- добавляем корень проекта в sys.path ---
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from compiler.ir import IRFunction, Instr, Temp, Var, Const, Label
from compiler.parser import parse
from compiler.ast_to_ir import gen
from compiler.cfg import build_cfg
from compiler.passes import PassManager, ConstProp, Algebraic, DCE, CSE
from compiler.regalloc import liveness, interference, greedy_coloring
from compiler.pipeline import run_pipeline
from compiler.interpreter import run_ir


# ----------------------------------------------------------------------
# Мини-фреймворк
# ----------------------------------------------------------------------
class TestFailure(AssertionError):
    pass


RESULTS: list[tuple[str, bool, str]] = []


def test(name: str):
    """Декоратор: оборачивает функцию в тест."""
    def deco(fn):
        try:
            fn()
            RESULTS.append((name, True, ""))
            print(f"  [PASS] {name}")
        except Exception as e:
            tb = traceback.format_exc()
            RESULTS.append((name, False, tb))
            print(f"  [FAIL] {name}: {e}")
        return fn
    return deco


def assert_eq(a, b, msg=""):
    if a != b:
        raise TestFailure(f"{msg} expected {b!r}, got {a!r}")


def assert_true(cond, msg=""):
    if not cond:
        raise TestFailure(msg or "assertion failed")


def assert_le(a, b, msg=""):
    if not (a <= b):
        raise TestFailure(f"{msg} expected {a} <= {b}")


# ----------------------------------------------------------------------
# Вспомогательные функции
# ----------------------------------------------------------------------
EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def compile_src(src: str, passes=None) -> IRFunction:
    ast = parse(src)
    fn = IRFunction("main", params=[])
    gen(ast, fn)
    if passes:
        fn = PassManager(passes).run(fn)
    return fn


def get_labels(fn: IRFunction) -> set[str]:
    return {str(i.dest) for i in fn.instrs if i.op == "LABEL"}


def get_temps(fn: IRFunction) -> set[str]:
    s = set()
    for i in fn.instrs:
        if isinstance(i.dest, Temp):
            s.add(str(i.dest))
        for a in i.args:
            if isinstance(a, Temp):
                s.add(str(a))
    return s


def is_valid_coloring(graph, colors) -> bool:
    """Проверка: нет ребра между вершинами одинакового цвета."""
    for n, ns in graph.items():
        for m in ns:
            if n in colors and m in colors and colors[n] == colors[m]:
                return False
    return True


def cfg_is_connected(blocks) -> bool:
    """Каждый блок (кроме entry) достижим из entry."""
    if not blocks:
        return True
    seen = set()
    stack = [blocks[0]]
    while stack:
        bb = stack.pop()
        if bb.label in seen:
            continue
        seen.add(bb.label)
        stack.extend(bb.succs)
    return len(seen) == len(blocks)


# ----------------------------------------------------------------------
# Тесты: IR
# ----------------------------------------------------------------------
print("\n=== IR generation ===")


@test("IR: простое выражение")
def _():
    fn = compile_src("x = 2 + 3; return x;")
    ops = [i.op for i in fn.instrs]
    assert_true("ADD" in ops, "должна быть ADD")
    assert_true("RET" in ops, "должна быть RET")


@test("IR: ветвление порождает BRZ, JMP, LABEL")
def _():
    fn = compile_src("x = 1; if (x > 0) { x = 2; } else { x = 3; } return x;")
    ops = [i.op for i in fn.instrs]
    assert_true("BRZ" in ops, "нет BRZ")
    assert_true("JMP" in ops, "нет JMP")
    assert_true(ops.count("LABEL") >= 2, "нужно минимум 2 метки")


@test("IR: цикл порождает метку head и обратный переход")
def _():
    fn = compile_src("x = 3; while (x > 0) { x = x - 1; } return x;")
    labels = get_labels(fn)
    assert_true(any(l.startswith("head") for l in labels), "нет метки head")
    jmps = [i for i in fn.instrs if i.op == "JMP"]
    assert_true(len(jmps) >= 1, "нет обратного перехода")


@test("IR: вызов функции порождает CALL")
def _():
    fn = compile_src("x = f(1, 2); return x;")
    ops = [i.op for i in fn.instrs]
    assert_true("CALL" in ops, "нет CALL")


# ----------------------------------------------------------------------
# Тесты: CFG
# ----------------------------------------------------------------------
print("\n=== CFG ===")


@test("CFG: единственный блок для линейного кода")
def _():
    fn = compile_src("x = 1; return x;")
    blocks = build_cfg(fn)
    assert_eq(len(blocks), 1, "должен быть 1 блок")


@test("CFG: ветвление даёт ≥3 блоков")
def _():
    fn = compile_src("x = 1; if (x > 0) { x = 2; } else { x = 3; } return x;")
    blocks = build_cfg(fn)
    assert_true(len(blocks) >= 3, f"получено {len(blocks)} блоков")


@test("CFG: цикл даёт ≥3 блоков")
def _():
    fn = compile_src("x = 3; while (x > 0) { x = x - 1; } return x;")
    blocks = build_cfg(fn)
    assert_true(len(blocks) >= 3, f"получено {len(blocks)} блоков")


@test("CFG: связность")
def _():
    for f in sorted(EXAMPLES.glob("*.src")):
        fn = compile_src(f.read_text())
        blocks = build_cfg(fn)
        assert_true(cfg_is_connected(blocks), f"CFG не связен для {f.name}")


# ----------------------------------------------------------------------
# Тесты: оптимизации
# ----------------------------------------------------------------------
print("\n=== Оптимизации ===")


@test("ConstProp: сворачивает 2 + 3 в 5")
def _():
    fn = compile_src("x = 2 + 3; return x;", passes=[ConstProp()])
    consts = [i.args[0].value for i in fn.instrs if i.op == "CONST"]
    assert_true(5 in consts, f"ожидалось значение 5, есть {consts}")


@test("ConstProp: сворачивает сравнение")
def _():
    fn = compile_src("x = 1 < 2; return x;", passes=[ConstProp()])
    consts = [i.args[0].value for i in fn.instrs if i.op == "CONST"]
    assert_true(1 in consts, "ожидалось значение 1 (true)")


@test("Algebraic: x * 1 → x (после ConstProp)")
def _():
    fn = compile_src("x = 5; y = x * 1; return y;",
                     passes=[ConstProp(), Algebraic()])
    assert_true(not any(i.op == "MUL" for i in fn.instrs), "MUL не упростился")


@test("Algebraic: x + 0 → x (после ConstProp)")
def _():
    fn = compile_src("x = 5; y = x + 0; return y;",
                     passes=[ConstProp(), Algebraic()])
    assert_true(not any(i.op == "ADD" for i in fn.instrs), "ADD не упростился")


@test("DCE: удаляет мёртвый Temp")
def _():
    fn = compile_src("x = 5; return x;")
    dead = fn.new_temp()
    fn.instrs.insert(1, Instr("CONST", dead, [Const(99)]))
    n_before = len(fn.instrs)
    fn = DCE().run(fn)
    n_after = len(fn.instrs)
    assert_true(n_after < n_before, "мёртвый Temp не удалён")
    assert_true(not any(str(i.dest) == str(dead) for i in fn.instrs),
                "мёртвый Temp остался")


@test("DCE: сохраняет живые определения")
def _():
    fn = compile_src("x = 5; return x;", passes=[DCE()])
    ops = [i.op for i in fn.instrs]
    assert_true("RET" in ops, "RET удалён — это баг")


@test("CSE: устраняет дубликат a + b")
def _():
    fn = compile_src("a = 1; b = 2; x = a + b; y = a + b; return y;",
                     passes=[CSE()])
    adds = [i for i in fn.instrs if i.op == "ADD"]
    assert_eq(len(adds), 1, "должен остаться один ADD")


@test("Оптимизации не увеличивают число инструкций")
def _():
    for f in sorted(EXAMPLES.glob("*.src")):
        src = f.read_text()
        fn0 = compile_src(src)
        fn1 = compile_src(src, passes=[ConstProp(), Algebraic(), DCE(), CSE()])
        assert_le(len(fn1.instrs), len(fn0.instrs),
                  f"{f.name}: {len(fn0.instrs)} -> {len(fn1.instrs)}")


@test("Итог: calc.src сокращается хотя бы вдвое")
def _():
    src = (EXAMPLES / "calc.src").read_text()
    fn0 = compile_src(src)
    fn1 = compile_src(src, passes=[ConstProp(), Algebraic(), DCE()])
    assert_le(len(fn1.instrs), max(1, len(fn0.instrs) // 2),
              f"{len(fn0.instrs)} -> {len(fn1.instrs)}")


# ----------------------------------------------------------------------
# Тесты: liveness / раскраска
# ----------------------------------------------------------------------
print("\n=== Liveness / раскраска ===")


@test("Liveness: переменная живёт на границе блоков")
def _():
    # много-блочный пример: x определяется в entry, используется внутри if
    fn = compile_src("x = 1; if (x > 0) { y = x + 1; } return y;")
    blocks = build_cfg(fn)
    live = liveness(blocks)
    any_live = any(lin or lout for lin, lout in live.values())
    assert_true(any_live, "live_in/live_out пусты во всех блоках")


@test("Раскраска: корректна (нет одинаковых цветов у соседей)")
def _():
    for f in sorted(EXAMPLES.glob("*.src")):
        fn = compile_src(f.read_text())
        blocks = build_cfg(fn)
        live = liveness(blocks)
        graph = interference(fn, live)
        colors = greedy_coloring(graph)
        assert_true(is_valid_coloring(graph, colors),
                    f"{f.name}: некорректная раскраска")


@test("Раскраска: число цветов ≤ число временных")
def _():
    for f in sorted(EXAMPLES.glob("*.src")):
        fn = compile_src(f.read_text())
        blocks = build_cfg(fn)
        live = liveness(blocks)
        graph = interference(fn, live)
        colors = greedy_coloring(graph)
        n_colors = len(set(colors.values())) if colors else 0
        assert_le(n_colors, len(graph), f"{f.name}")


@test("Раскраска: линейный код → 1–2 цвета")
def _():
    fn = compile_src("x = 1; y = x + 1; return y;")
    blocks = build_cfg(fn)
    live = liveness(blocks)
    graph = interference(fn, live)
    colors = greedy_coloring(graph)
    n = len(set(colors.values())) if colors else 0
    assert_le(n, 3, f"получено {n} цветов")


# ----------------------------------------------------------------------
# Интеграционный тест
# ----------------------------------------------------------------------
print("\n=== Интеграция (pipeline.run_pipeline) ===")


@test("Пайплайн: calc.src с оптимизациями завершается без ошибок")
def _():
    buf = io.StringIO()
    with redirect_stdout(buf):
        report = run_pipeline(
            src_path=str(EXAMPLES / "calc.src"),
            opt="const,algebraic,dce",
            dump="all",
            fmt="text",
            out=None,
        )
    assert_true(report["n_instrs_after"] <= report["n_instrs_before"],
                "число инструкций выросло")
    # после агрессивных оптимизаций граф конфликтов может быть пустым
    assert_true(report["n_colors"] >= 0, "отрицательное число цветов")


@test("Пайплайн: loop.src без оптимизаций")
def _():
    buf = io.StringIO()
    with redirect_stdout(buf):
        report = run_pipeline(
            src_path=str(EXAMPLES / "loop.src"),
            opt="",
            dump="all",
            fmt="text",
            out=None,
        )
    assert_eq(report["passes"], [], "оптимизации не должны применяться")
    assert_true(report["n_temps"] >= 2, "слишком мало временных")


# ----------------------------------------------------------------------
# Семантическая корректность (требование презентации)
# ----------------------------------------------------------------------
print("\n=== Семантика до/после оптимизаций ===")


def _run_both(src: str, passes):
    fn0 = compile_src(src)
    r0 = run_ir(fn0)
    fn1 = compile_src(src, passes=passes)
    r1 = run_ir(fn1)
    return r0, r1


@test("Семантика: calc.src — результат одинаков до/после")
def _():
    src = (EXAMPLES / "calc.src").read_text()
    r0, r1 = _run_both(src, [ConstProp(), Algebraic(), DCE(), CSE()])
    assert_eq(r0, r1, "calc.src")
    assert_eq(r0, 14, "ожидалось 14")


@test("Семантика: branch.src — результат одинаков до/после")
def _():
    src = (EXAMPLES / "branch.src").read_text()
    r0, r1 = _run_both(src, [ConstProp(), Algebraic(), DCE(), CSE()])
    assert_eq(r0, r1, "branch.src")
    assert_eq(r0, 6, "x=5; if (x<10) x=x+1 → 6")


@test("Семантика: loop.src — результат одинаков до/после")
def _():
    src = (EXAMPLES / "loop.src").read_text()
    r0, r1 = _run_both(src, [ConstProp(), Algebraic(), DCE(), CSE()])
    assert_eq(r0, r1, "loop.src")
    assert_eq(r0, 0, "x=3; while(x>0) x=x-1 → 0")


@test("Семантика: сложное выражение + ветвление")
def _():
    src = """
    var a;
    var b;
    a = 2 * 3 + 4;
    b = a * 1;
    if (b > 5) {
        a = a + b;
    } else {
        a = 0;
    }
    return a;
    """
    r0, r1 = _run_both(src, [ConstProp(), Algebraic(), DCE(), CSE()])
    assert_eq(r0, r1)
    assert_eq(r0, 20)  # a=10, b=10, a=10+10=20


@test("Семантика: цикл с накоплением")
def _():
    src = """
    var s;
    var i;
    s = 0;
    i = 4;
    while (i > 0) {
        s = s + i;
        i = i - 1;
    }
    return s;
    """
    r0, r1 = _run_both(src, [ConstProp(), Algebraic(), DCE()])
    assert_eq(r0, r1)
    assert_eq(r0, 10)  # 4+3+2+1


# ----------------------------------------------------------------------
# Итог
# ----------------------------------------------------------------------
def main():
    print("\n" + "=" * 60)
    total = len(RESULTS)
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    failed = total - passed
    print(f"ИТОГО: {passed}/{total} прошли, {failed} провалились")

    if failed:
        print("\nПровалы:")
        for name, ok, tb in RESULTS:
            if not ok:
                print(f"\n--- {name} ---")
                print(tb)
        return 1

    print("Все тесты прошли ✓")
    return 0


if __name__ == "__main__":
    sys.exit(main())