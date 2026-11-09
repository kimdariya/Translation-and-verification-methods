# ast_nodes.py находятся описания всех видов узлов дерева!!!

# Парсер читает токены
#        ↓
# Создаёт объекты-узлы из этого файла
#        ↓
# Собирает их в дерево (Program → FuncDef → Block → ...)
#        ↓
# Дерево умеет:
#   .to_dict()  → JSON
#   print()     → красивый текст


# Парсер идёт по токенам и создаёт объекты-узлы из ast_nodes.py, соединяя их в дерево.
# ast_nodes.py — это каталог того, какие узлы бывают и какие поля у них есть.
# _to_dict превращает готовое дерево в словарь (JSON), добавляя каждому узлу поле "kind" с именем класса.

from __future__ import annotations

from dataclasses import dataclass, field, is_dataclass
from typing import Any, List, Optional


def _to_dict(obj: Any) -> Any:
    if is_dataclass(obj) and not isinstance(obj, type):
        result = {"kind": type(obj).__name__}
        for f in obj.__dataclass_fields__:
            result[f] = _to_dict(getattr(obj, f))
        return result
    if isinstance(obj, list):
        return [_to_dict(x) for x in obj]
    return obj


def _indent_repr(obj: Any, indent: int = 0) -> str:
    pad = "  " * indent
    if is_dataclass(obj) and not isinstance(obj, type):
        name = type(obj).__name__
        scalars = []
        children = []
        for f in obj.__dataclass_fields__:
            v = getattr(obj, f)
            if is_dataclass(v) and not isinstance(v, type):
                children.append((f, v))
            elif isinstance(v, list) and v and is_dataclass(v[0]):
                children.append((f, v))
            else:
                scalars.append((f, v))
        head = f"{pad}{name}"
        if scalars:
            head += "(" + ", ".join(f"{k}={v!r}" for k, v in scalars) + ")"
        lines = [head]
        for fname, v in children:
            lines.append(f"{pad}  .{fname}:")
            if isinstance(v, list):
                for item in v:
                    lines.append(_indent_repr(item, indent + 2))
            else:
                lines.append(_indent_repr(v, indent + 2))
        return "\n".join(lines)
    return f"{pad}{obj!r}"


class Node:
    def to_dict(self) -> dict:
        return _to_dict(self)

    def __repr__(self) -> str:
        return _indent_repr(self)


@dataclass
class Program(Node):
    funcs: List["FuncDef"] = field(default_factory=list)
    line: int = 0
    col: int = 0


@dataclass
class Type(Node):
    name: str = "int"
    is_array: bool = False
    line: int = 0
    col: int = 0


@dataclass
class Param(Node):
    name: str = ""
    type: Optional[Type] = None
    line: int = 0
    col: int = 0


@dataclass
class FuncDef(Node):
    name: str = ""
    params: List[Param] = field(default_factory=list)
    returns_name: str = ""
    returns_type: Optional[Type] = None
    requires: Optional["Node"] = None
    ensures: Optional["Node"] = None
    body: Optional["Block"] = None
    line: int = 0
    col: int = 0


@dataclass
class Block(Node):
    stmts: List[Node] = field(default_factory=list)
    line: int = 0
    col: int = 0


@dataclass
class Assign(Node):
    target: Node = None
    value: "Node" = None
    line: int = 0
    col: int = 0


@dataclass
class If(Node):
    cond: "Node" = None
    then: "Node" = None
    otherwise: Optional["Node"] = None
    line: int = 0
    col: int = 0


@dataclass
class While(Node):
    cond: "Node" = None
    body: "Node" = None
    line: int = 0
    col: int = 0


@dataclass
class Assert(Node):
    cond: "Node" = None
    line: int = 0
    col: int = 0


@dataclass
class Assume(Node):
    cond: "Node" = None
    line: int = 0
    col: int = 0


@dataclass
class Return(Node):
    value: Optional["Node"] = None
    line: int = 0
    col: int = 0


@dataclass
class IntLit(Node):
    value: int = 0
    line: int = 0
    col: int = 0


@dataclass
class Bool(Node):
    value: bool = False
    line: int = 0
    col: int = 0


@dataclass
class Var(Node):
    name: str = ""
    line: int = 0
    col: int = 0


@dataclass
class ArrayGet(Node):
    name: str = ""
    index: "Node" = None
    line: int = 0
    col: int = 0


@dataclass
class Call(Node):
    name: str = ""
    args: List["Node"] = field(default_factory=list)
    line: int = 0
    col: int = 0


@dataclass
class Unary(Node):
    op: str = ""
    operand: "Node" = None
    line: int = 0
    col: int = 0


@dataclass
class Binary(Node):
    op: str = ""
    left: "Node" = None
    right: "Node" = None
    line: int = 0
    col: int = 0