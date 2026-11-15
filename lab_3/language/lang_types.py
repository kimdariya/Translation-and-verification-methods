"""Модель типов и унификация для подмножества int/bool/string/void/func."""

from dataclasses import dataclass
from typing import Optional, Tuple


class Type:
    def __str__(self): return self.__class__.__name__
    def __repr__(self): return self.__str__()


@dataclass(frozen=True)
class IntType(Type):
    def __str__(self): return "int"


@dataclass(frozen=True)
class BoolType(Type):
    def __str__(self): return "bool"


@dataclass(frozen=True)
class StringType(Type):
    def __str__(self): return "string"


@dataclass(frozen=True)
class VoidType(Type):
    """Тип «ничего»: только как тип возврата функции."""
    def __str__(self): return "void"


@dataclass(frozen=True)
class FuncType(Type):
    params: Tuple[Type, ...]
    ret: Type
    def __str__(self):
        return "(" + ", ".join(map(str, self.params)) + ") -> " + str(self.ret)


class ErrorType(Type):
    """Тип-заглушка после ошибки: глушит каскадные сообщения."""
    def __str__(self): return "<error>"


class UnknownType(Type):
    """Тип локальной переменной до вывода (бонус)."""
    def __str__(self): return "<unknown>"


INT = IntType()
BOOL = BoolType()
STRING = StringType()
VOID = VoidType()
ERROR = ErrorType()
UNKNOWN = UnknownType()


def unify(a: Type, b: Type) -> Optional[Type]:
    """Общий тип a и b, либо None, если типы несовместимы.

    ERROR поглощает всё (нет каскада), UNKNOWN принимает тип второго
    аргумента (это и есть вывод типа), FuncType унифицируется рекурсивно.
    """
    if isinstance(a, ErrorType) or isinstance(b, ErrorType):
        return ERROR
    if isinstance(a, UnknownType):
        return b
    if isinstance(b, UnknownType):
        return a
    if type(a) is not type(b):
        return None
    if isinstance(a, FuncType):
        if len(a.params) != len(b.params):
            return None
        params = []
        for pa, pb in zip(a.params, b.params):
            u = unify(pa, pb)
            if u is None:
                return None
            params.append(u)
        ret = unify(a.ret, b.ret)
        if ret is None:
            return None
        return FuncType(tuple(params), ret)
    return a
