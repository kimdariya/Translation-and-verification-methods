"""Локальные оптимизации: const-prop, algebraic, DCE, CSE."""
from abc import ABC, abstractmethod
from .ir import IRFunction, Instr, Temp, Var, Const

ARITH = {"ADD", "SUB", "MUL", "DIV"}
CMP   = {"EQ", "NE", "LT", "LE", "GT", "GE"}


class Pass(ABC):
    name = "pass"
    @abstractmethod
    def run(self, fn: IRFunction) -> IRFunction: ...


class PassManager:
    def __init__(self, passes: list[Pass]):
        self.passes = passes

    def run(self, fn: IRFunction) -> IRFunction:
        for p in self.passes:
            fn = p.run(fn)
        return fn


def _subst(args, env):
    return [env[str(a)] if isinstance(a, (Temp, Var)) and str(a) in env else a
            for a in args]


# ---------- 1. Распространение и свёртка констант ----------
class ConstProp(Pass):
    name = "constprop"

    def run(self, fn):
        env: dict[str, Const] = {}
        out: list[Instr] = []
        for ins in fn.instrs:
            if ins.op == "LABEL":
                env.clear(); out.append(ins); continue
            if ins.op in ("JMP", "BRZ", "RET"):
                out.append(Instr(ins.op, ins.dest, _subst(ins.args, env)))
                env.clear(); continue

            args = _subst(ins.args, env)
            ins = Instr(ins.op, ins.dest, args)

            # арифметика
            if ins.op in ARITH and all(isinstance(a, Const) for a in ins.args):
                a, b = ins.args[0].value, ins.args[1].value
                v = {"ADD": a + b, "SUB": a - b, "MUL": a * b,
                     "DIV": (a // b if b != 0 else 0)}[ins.op]
                new = Instr("CONST", ins.dest, [Const(v)])
                if isinstance(ins.dest, (Temp, Var)):
                    env[str(ins.dest)] = Const(v)
                out.append(new); continue

            # унарный минус
            if ins.op == "NEG" and isinstance(ins.args[0], Const):
                v = -ins.args[0].value
                new = Instr("CONST", ins.dest, [Const(v)])
                if isinstance(ins.dest, (Temp, Var)):
                    env[str(ins.dest)] = Const(v)
                out.append(new); continue

            # сравнения
            if ins.op in CMP and all(isinstance(a, Const) for a in ins.args):
                a, b = ins.args[0].value, ins.args[1].value
                v = int({"EQ": a == b, "NE": a != b, "LT": a < b,
                         "LE": a <= b, "GT": a > b, "GE": a >= b}[ins.op])
                new = Instr("CONST", ins.dest, [Const(v)])
                if isinstance(ins.dest, (Temp, Var)):
                    env[str(ins.dest)] = Const(v)
                out.append(new); continue

            # запоминаем константы: CONST и COPY из константы — для Temp и Var
            if ins.op == "CONST" and isinstance(ins.dest, (Temp, Var)):
                env[str(ins.dest)] = ins.args[0]
            elif (ins.op == "COPY"
                  and isinstance(ins.dest, (Temp, Var))
                  and isinstance(ins.args[0], Const)):
                env[str(ins.dest)] = ins.args[0]
            elif isinstance(ins.dest, (Temp, Var)):
                env.pop(str(ins.dest), None)

            out.append(ins)

        fn.instrs = out
        return fn


# ---------- 2. Алгебраические упрощения ----------
class Algebraic(Pass):
    name = "algebraic"

    def run(self, fn):
        fn.instrs = [self._simp(i) for i in fn.instrs]
        return fn

    def _simp(self, ins):
        if len(ins.args) != 2:
            return ins
        a, b = ins.args
        if ins.op == "ADD":
            if isinstance(a, Const) and a.value == 0: return Instr("COPY", ins.dest, [b])
            if isinstance(b, Const) and b.value == 0: return Instr("COPY", ins.dest, [a])
        if ins.op == "SUB":
            if isinstance(b, Const) and b.value == 0: return Instr("COPY", ins.dest, [a])
        if ins.op == "MUL":
            if isinstance(a, Const) and a.value == 1: return Instr("COPY", ins.dest, [b])
            if isinstance(b, Const) and b.value == 1: return Instr("COPY", ins.dest, [a])
            if isinstance(a, Const) and a.value == 0: return Instr("CONST", ins.dest, [Const(0)])
            if isinstance(b, Const) and b.value == 0: return Instr("CONST", ins.dest, [Const(0)])
        if ins.op == "DIV":
            if isinstance(b, Const) and b.value == 1: return Instr("COPY", ins.dest, [a])
        return ins


# ---------- 3. Локальный DCE ----------
class DCE(Pass):
    name = "dce"

    def run(self, fn):
        changed = True
        while changed:
            changed = False
            used: set[str] = set()
            for ins in fn.instrs:
                for a in ins.args:
                    if isinstance(a, (Temp, Var)):
                        used.add(str(a))
            out = []
            for ins in fn.instrs:
                # удаляем определения Temp/Var, которые нигде не читаются
                if (isinstance(ins.dest, (Temp, Var))
                        and str(ins.dest) not in used
                        and ins.op not in ("CALL", "LABEL", "JMP", "BRZ", "RET")):
                    changed = True
                    continue
                out.append(ins)
            fn.instrs = out
        return fn


# ---------- 4. CSE в пределах блока ----------
class CSE(Pass):
    name = "cse"

    def run(self, fn):
        out: list[Instr] = []
        avail: dict[tuple, Temp] = {}
        for ins in fn.instrs:
            if ins.op == "LABEL":
                avail.clear(); out.append(ins); continue
            if ins.op in ("JMP", "BRZ", "RET", "CALL"):
                out.append(ins); avail.clear(); continue
            if (ins.op in ARITH or ins.op in CMP) and len(ins.args) == 2:
                if any(isinstance(a, Const) for a in ins.args):
                    out.append(ins); continue
                key = (ins.op, str(ins.args[0]), str(ins.args[1]))
                if key in avail and isinstance(ins.dest, Temp):
                    out.append(Instr("COPY", ins.dest, [avail[key]]))
                    continue
                if isinstance(ins.dest, Temp):
                    avail[key] = ins.dest
            out.append(ins)
        fn.instrs = out
        return fn