"""Простой интерпретатор линейного IR (для проверки семантической эквивалентности до/после оптимизаций)."""
from __future__ import annotations
from .ir import IRFunction, Instr, Temp, Var, Const, Label


class IRRuntimeError(Exception):
    pass


def run_ir(fn: IRFunction, env: dict[str, int] | None = None, max_steps: int = 10000) -> int | None:
    """Выполняет IRFunction. Возвращает значение return или None.
    env — начальные значения переменных (для функций с параметрами, если понадобится).
    """
    store: dict[str, int] = dict(env or {})
    labels: dict[str, int] = {}
    for i, ins in enumerate(fn.instrs):
        if ins.op == "LABEL":
            labels[str(ins.dest)] = i

    pc = 0
    steps = 0
    while 0 <= pc < len(fn.instrs):
        steps += 1
        if steps > max_steps:
            raise IRRuntimeError("exceeded max_steps (possible infinite loop)")
        ins = fn.instrs[pc]

        def val(a) -> int:
            if isinstance(a, Const):
                return a.value
            if isinstance(a, (Temp, Var)):
                name = str(a)
                if name not in store:
                    # неинициализированная переменная — 0 (как var x;)
                    store[name] = 0
                return store[name]
            raise IRRuntimeError(f"cannot take value of {a!r}")

        if ins.op == "LABEL":
            pc += 1
            continue
        if ins.op == "CONST":
            store[str(ins.dest)] = val(ins.args[0])
            pc += 1
            continue
        if ins.op == "COPY":
            store[str(ins.dest)] = val(ins.args[0])
            pc += 1
            continue
        if ins.op in ("ADD", "SUB", "MUL", "DIV"):
            a, b = val(ins.args[0]), val(ins.args[1])
            if ins.op == "ADD":
                r = a + b
            elif ins.op == "SUB":
                r = a - b
            elif ins.op == "MUL":
                r = a * b
            else:
                r = a // b if b != 0 else 0
            store[str(ins.dest)] = r
            pc += 1
            continue
        if ins.op in ("EQ", "NE", "LT", "LE", "GT", "GE"):
            a, b = val(ins.args[0]), val(ins.args[1])
            ops = {
                "EQ": a == b, "NE": a != b, "LT": a < b,
                "LE": a <= b, "GT": a > b, "GE": a >= b,
            }
            store[str(ins.dest)] = int(ops[ins.op])
            pc += 1
            continue
        if ins.op == "NEG":
            store[str(ins.dest)] = -val(ins.args[0])
            pc += 1
            continue
        if ins.op == "JMP":
            tgt = str(ins.args[0])
            if tgt not in labels:
                raise IRRuntimeError(f"unknown label {tgt}")
            pc = labels[tgt]
            continue
        if ins.op == "BRZ":
            cond = val(ins.args[0])
            tgt = str(ins.args[1])
            if cond == 0:
                if tgt not in labels:
                    raise IRRuntimeError(f"unknown label {tgt}")
                pc = labels[tgt]
            else:
                pc += 1
            continue
        if ins.op == "RET":
            if not ins.args:
                return None
            return val(ins.args[0])
        if ins.op == "CALL":
            # учебный интерпретатор: внешние функции не поддерживаем,
            # возвращаем 0 (достаточно для тестов без реальных вызовов)
            store[str(ins.dest)] = 0
            pc += 1
            continue
        raise IRRuntimeError(f"unsupported op {ins.op}")

    return None
