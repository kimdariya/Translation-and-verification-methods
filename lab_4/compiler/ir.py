"""Формат IR (трёхадресный код).

Вывод:
    t1 = const 5
    t2 = x
    t2 = t1 + t3
    t2 = -t1
    t2 = t1 == t3
    L1:
    goto L1
    if t1 == 0 goto L1
    t1 = call f(a, b)
    return t1
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Union


@dataclass(frozen=True)
class Temp:
    name: str
    def __str__(self): return self.name


@dataclass(frozen=True)
class Var:
    name: str
    def __str__(self): return self.name


@dataclass(frozen=True)
class Const:
    value: int
    def __str__(self): return str(self.value)


@dataclass(frozen=True)
class Label:
    name: str
    def __str__(self): return self.name


Operand = Union[Temp, Var, Const, Label]

BINOPS = {"ADD":"+","SUB":"-","MUL":"*","DIV":"/",
          "EQ":"==","NE":"!=","LT":"<","LE":"<=","GT":">","GE":">="}


@dataclass
class Instr:
    op: str
    dest: Operand | None = None
    args: list[Operand] = field(default_factory=list)

    def __str__(self):
        if self.op == "LABEL":
            return f"{self.dest}:"
        if self.op == "JMP":
            return f"    goto {self.args[0]}"
        if self.op == "BRZ":
            return f"    if {self.args[0]} == 0 goto {self.args[1]}"
        if self.op == "RET":
            return f"    return {self.args[0]}" if self.args else "    return"
        if self.op == "CALL":
            argstr = ", ".join(str(a) for a in self.args[1:])
            return f"    {self.dest} = call {self.args[0]}({argstr})"
        if self.op == "COPY":
            return f"    {self.dest} = {self.args[0]}"
        if self.op == "CONST":
            return f"    {self.dest} = const {self.args[0]}"
        if self.op == "NEG":
            return f"    {self.dest} = -{self.args[0]}"
        sym = BINOPS.get(self.op, self.op)
        return f"    {self.dest} = {self.args[0]} {sym} {self.args[1]}"


@dataclass
class IRFunction:
    name: str
    params: list[str] = field(default_factory=list)
    instrs: list[Instr] = field(default_factory=list)
    _counter: int = 0

    def new_temp(self) -> Temp:
        self._counter += 1
        return Temp(f"t{self._counter}")

    def new_label(self, prefix="L") -> Label:
        self._counter += 1
        return Label(f"{prefix}{self._counter}")

    def emit(self, instr: Instr):
        self.instrs.append(instr)

    def to_text(self) -> str:
        head = f"function {self.name}({', '.join(self.params)}):"
        body = "\n".join(str(i) for i in self.instrs)
        return f"{head}\n{body}"

    def to_json(self) -> dict:
        def op2j(o):
            if o is None:
                return None
            if isinstance(o, Const):
                return {"kind": "Const", "value": o.value}
            return {"kind": type(o).__name__, "value": o.name}
        return {
            "name": self.name,
            "params": self.params,
            "instrs": [
                {"op": i.op, "dest": op2j(i.dest), "args": [op2j(a) for a in i.args]}
                for i in self.instrs
            ],
        }