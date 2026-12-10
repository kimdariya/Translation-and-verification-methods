"""
AST Nodes for the Funny Language (T0 -> T1 -> Final + Verification Contracts).
Supports:
- Types: int, bool, int[], array<int>
- Functions with requires, ensures, named/unnamed returns, tuples
- Statements: assignment (including parallel), if/else, while (with invariant), return, assert, assume, expr
- Expressions: int/bool literals, variables, old(x), array literals/alloc/length/index/with, unary/binary ops, calls, quantifiers
"""

from dataclasses import dataclass, field
from typing import List, Optional


@dataclass(frozen=True)
class FunnyType:
    name: str
    elem_type: Optional["FunnyType"] = None

    def is_array(self) -> bool:
        return self.name in ("int[]", "array")

    def jvm_descriptor(self) -> str:
        if self.name == "int":
            return "I"
        if self.name == "bool":
            return "Z"
        if self.is_array():
            return "Lfunny/runtime/ImmutableIntArray;"
        raise ValueError(f"Unsupported JVM descriptor for type: {self.name}")

    def __str__(self) -> str:
        if self.name == "array" and self.elem_type is not None:
            return f"array<{self.elem_type}>"
        return self.name


TYPE_INT = FunnyType("int")
TYPE_BOOL = FunnyType("bool")
TYPE_INT_ARRAY = FunnyType("int[]")


@dataclass
class Expr:
    line: int = 1
    col: int = 1
    inferred_type: Optional[FunnyType] = field(default=None, init=False, repr=False)


@dataclass
class IntLit(Expr):
    value: int = 0


@dataclass
class BoolLit(Expr):
    value: bool = False


@dataclass
class VarExpr(Expr):
    name: str = ""


@dataclass
class OldExpr(Expr):
    expr: Optional[Expr] = None


@dataclass
class ArrayLit(Expr):
    elements: List[Expr] = field(default_factory=list)


@dataclass
class ArrayAlloc(Expr):
    size: Optional[Expr] = None


@dataclass
class ArrayLength(Expr):
    array: Optional[Expr] = None


@dataclass
class ArrayIndex(Expr):
    array: Optional[Expr] = None
    index: Optional[Expr] = None


@dataclass
class ArrayWith(Expr):
    array: Optional[Expr] = None
    index: Optional[Expr] = None
    value: Optional[Expr] = None


@dataclass
class UnaryOp(Expr):
    op: str = ""
    operand: Optional[Expr] = None


@dataclass
class BinOp(Expr):
    op: str = ""
    left: Optional[Expr] = None
    right: Optional[Expr] = None


@dataclass
class CallExpr(Expr):
    callee: str = ""
    args: List[Expr] = field(default_factory=list)


@dataclass
class QuantifierExpr(Expr):
    kind: str = "forall"  # 'forall' or 'exists'
    var_name: str = ""
    var_type: FunnyType = TYPE_INT
    body: Optional[Expr] = None


@dataclass
class Stmt:
    line: int = 1
    col: int = 1


@dataclass
class AssignStmt(Stmt):
    targets: List[str] = field(default_factory=list)
    values: List[Expr] = field(default_factory=list)
    desugared_from_index: bool = False


@dataclass
class IfStmt(Stmt):
    cond: Optional[Expr] = None
    then_body: List[Stmt] = field(default_factory=list)
    else_body: List[Stmt] = field(default_factory=list)


@dataclass
class WhileStmt(Stmt):
    cond: Optional[Expr] = None
    invariants: List[Expr] = field(default_factory=list)
    body: List[Stmt] = field(default_factory=list)


@dataclass
class ReturnStmt(Stmt):
    values: List[Expr] = field(default_factory=list)


@dataclass
class AssertStmt(Stmt):
    kind: str = "assert"  # 'assert' or 'assume'
    cond: Optional[Expr] = None


@dataclass
class ExprStmt(Stmt):
    expr: Optional[Expr] = None


@dataclass
class ParamSpec:
    name: str
    typ: FunnyType
    line: int = 1
    col: int = 1


@dataclass
class ReturnSpec:
    name: Optional[str]
    typ: FunnyType
    line: int = 1
    col: int = 1


@dataclass
class FunctionDef:
    name: str
    params: List[ParamSpec]
    returns: List[ReturnSpec]
    body: List[Stmt]
    requires: List[Expr] = field(default_factory=list)
    ensures: List[Expr] = field(default_factory=list)
    line: int = 1
    col: int = 1


@dataclass
class Module:
    name: str
    functions: List[FunctionDef]
