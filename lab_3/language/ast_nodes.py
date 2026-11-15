"""Узлы AST + аннотации типов (поле .type у выражений, resolved_type у var)."""

from dataclasses import dataclass, field
from typing import List, Optional, Any


@dataclass
class Span:
    line: int
    col: int
    def __str__(self): return f"{self.line}:{self.col}"


def _s(t) -> Optional[str]:
    return str(t) if t is not None else None


class Node:
    span: Span
    def to_dict(self) -> dict:
        raise NotImplementedError


# ─── выражения ───

@dataclass
class Expr(Node):
    span: Span
    type: Optional[Any] = None      # заполняет checker


@dataclass
class IntLit(Expr):
    value: int = 0
    def to_dict(self):
        return {"node": "IntLit", "value": self.value,
                "type": _s(self.type), "span": str(self.span)}


@dataclass
class BoolLit(Expr):
    value: bool = False
    def to_dict(self):
        return {"node": "BoolLit", "value": self.value,
                "type": _s(self.type), "span": str(self.span)}


@dataclass
class StringLit(Expr):
    value: str = ""
    def to_dict(self):
        return {"node": "StringLit", "value": self.value,
                "type": _s(self.type), "span": str(self.span)}


@dataclass
class VarRef(Expr):
    name: str = ""
    def to_dict(self):
        return {"node": "VarRef", "name": self.name,
                "type": _s(self.type), "span": str(self.span)}


@dataclass
class BinOp(Expr):
    op: str = ""
    left: Optional[Expr] = None
    right: Optional[Expr] = None
    def to_dict(self):
        return {"node": "BinOp", "op": self.op,
                "type": _s(self.type), "span": str(self.span),
                "left": self.left.to_dict() if self.left else None,
                "right": self.right.to_dict() if self.right else None}


@dataclass
class UnaryOp(Expr):
    op: str = ""
    operand: Optional[Expr] = None
    def to_dict(self):
        return {"node": "UnaryOp", "op": self.op,
                "type": _s(self.type), "span": str(self.span),
                "operand": self.operand.to_dict() if self.operand else None}


@dataclass
class Call(Expr):
    name: str = ""
    args: List[Expr] = field(default_factory=list)
    def to_dict(self):
        return {"node": "Call", "name": self.name,
                "type": _s(self.type), "span": str(self.span),
                "args": [a.to_dict() for a in self.args]}


# ─── инструкции ───

@dataclass
class Stmt(Node):
    span: Span = None


@dataclass
class VarDecl(Stmt):
    name: str = ""
    declared_type: Optional[Any] = None
    init: Optional[Expr] = None
    resolved_type: Optional[Any] = None     # итоговый тип (в т.ч. выведенный)
    def to_dict(self):
        return {"node": "VarDecl", "name": self.name,
                "declared_type": _s(self.declared_type),
                "type": _s(self.resolved_type),
                "span": str(self.span),
                "init": self.init.to_dict() if self.init else None}


@dataclass
class Assign(Stmt):
    name: str = ""
    value: Optional[Expr] = None
    type: Optional[Any] = None              # тип целевой переменной
    def to_dict(self):
        return {"node": "Assign", "name": self.name,
                "type": _s(self.type), "span": str(self.span),
                "value": self.value.to_dict() if self.value else None}


@dataclass
class Return(Stmt):
    value: Optional[Expr] = None
    def to_dict(self):
        return {"node": "Return", "span": str(self.span),
                "value": self.value.to_dict() if self.value else None}


@dataclass
class If(Stmt):
    cond: Optional[Expr] = None
    then_branch: Optional[Stmt] = None
    else_branch: Optional[Stmt] = None
    def to_dict(self):
        return {"node": "If", "span": str(self.span),
                "cond": self.cond.to_dict() if self.cond else None,
                "then": self.then_branch.to_dict() if self.then_branch else None,
                "else": self.else_branch.to_dict() if self.else_branch else None}


@dataclass
class While(Stmt):
    cond: Optional[Expr] = None
    body: Optional[Stmt] = None
    def to_dict(self):
        return {"node": "While", "span": str(self.span),
                "cond": self.cond.to_dict() if self.cond else None,
                "body": self.body.to_dict() if self.body else None}


@dataclass
class Block(Stmt):
    stmts: List[Stmt] = field(default_factory=list)
    def to_dict(self):
        return {"node": "Block", "span": str(self.span),
                "stmts": [s.to_dict() for s in self.stmts]}


@dataclass
class Param:
    name: str
    type: Any
    span: Span


@dataclass
class FuncDecl(Stmt):
    name: str = ""
    params: List[Param] = field(default_factory=list)
    ret_type: Any = None
    body: Optional[Block] = None
    sig: Optional[Any] = None               # FuncType, заполняет checker
    def to_dict(self):
        return {"node": "FuncDecl", "name": self.name,
                "params": [{"name": p.name, "type": _s(p.type),
                            "span": str(p.span)} for p in self.params],
                "ret": _s(self.ret_type),
                "type": _s(self.sig),
                "span": str(self.span),
                "body": self.body.to_dict() if self.body else None}


@dataclass
class Program(Node):
    decls: List[Stmt] = field(default_factory=list)
    def to_dict(self):
        return {"node": "Program", "decls": [d.to_dict() for d in self.decls]}
