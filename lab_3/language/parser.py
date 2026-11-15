"""Минимальный парсер для подмножества языка HW3.

Покрывает: int/bool/string/void, функции, var, if/else, while, return,
вызовы, бинарные и унарные операторы, блоки { ... }.
Возвращает Program (см. ast_nodes.py). У каждого узла и выражения
заполнено поле .span = Span(line, col).

Синтаксические ошибки — SyntaxError с атрибутами .lineno и .offset (col).
"""

import re

from .ast_nodes import (
    Span, Program, FuncDecl, Param, Block, VarDecl, Assign, Return,
    If, While, IntLit, BoolLit, StringLit, VarRef, BinOp, UnaryOp, Call,
)
from .lang_types import INT, BOOL, STRING, VOID


def _syntax_error(msg: str, line: int, col: int) -> SyntaxError:
    e = SyntaxError(msg)
    e.lineno = line
    e.offset = col
    return e


# ─────────────────────────── лексер ───────────────────────────

TOKEN_RE = re.compile(r"""
    (?P<WS>\s+)
  | (?P<LINE_COMMENT>//[^\n]*)
  | (?P<INT>\d+)
  | (?P<STRING>"(?:[^"\\]|\\.)*")
  | (?P<ID>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<OP><=|>=|==|!=|&&|\|\||->|[-+*/<>=!(){},;:])
""", re.VERBOSE)

KEYWORDS = {
    "var", "func", "return", "if", "else", "while",
    "int", "bool", "string", "void", "true", "false",
}


class Token:
    __slots__ = ("kind", "value", "span")

    def __init__(self, kind, value, line, col):
        self.kind = kind
        self.value = value
        self.span = Span(line, col)

    def __repr__(self):
        return f"{self.kind}({self.value!r})"


def tokenize(src: str):
    tokens = []
    line, col, i = 1, 1, 0
    while i < len(src):
        m = TOKEN_RE.match(src, i)
        if not m:
            raise _syntax_error(f"unexpected character {src[i]!r}", line, col)
        kind = m.lastgroup
        text = m.group()
        if kind in ("WS", "LINE_COMMENT"):
            pass
        elif kind == "ID" and text in KEYWORDS:
            tokens.append(Token(text, text, line, col))
        else:
            tokens.append(Token(kind, text, line, col))
        nl = text.count("\n")
        if nl:
            line += nl
            col = len(text) - text.rfind("\n")
        else:
            col += len(text)
        i = m.end()
    tokens.append(Token("EOF", "", line, col))
    return tokens


# ─────────────────────────── парсер ───────────────────────────

class Parser:
    def __init__(self, tokens):
        self.toks = tokens
        self.pos = 0

    # --- утилиты ---
    def peek(self, offset=0):
        i = min(self.pos + offset, len(self.toks) - 1)
        return self.toks[i]

    def at(self, kind, value=None):
        t = self.peek()
        return t.kind == kind and (value is None or t.value == value)

    def fail(self, msg, t=None):
        t = t or self.peek()
        return _syntax_error(msg, t.span.line, t.span.col)

    @staticmethod
    def show(t):
        return "end of file" if t.kind == "EOF" else repr(t.value)

    def eat(self, kind, value=None):
        t = self.peek()
        if not self.at(kind, value):
            expected = value if value is not None else kind
            raise self.fail(f"expected {expected!r}, got {self.show(t)}", t)
        self.pos += 1
        return t

    # --- верхний уровень ---
    def parse_program(self) -> Program:
        decls = []
        while not self.at("EOF"):
            decls.append(self.parse_top())
        return Program(decls=decls)

    def parse_top(self):
        if self.at("func"):
            return self.parse_func()
        return self.parse_stmt()

    # --- типы ---
    def parse_type(self):
        if self.at("int"):    self.pos += 1; return INT
        if self.at("bool"):   self.pos += 1; return BOOL
        if self.at("string"): self.pos += 1; return STRING
        if self.at("void"):   self.pos += 1; return VOID
        t = self.peek()
        raise self.fail(f"expected type, got {self.show(t)}", t)

    # --- функции ---
    def parse_func(self) -> FuncDecl:
        kw = self.eat("func")
        name = self.eat("ID").value
        self.eat("OP", "(")
        params = []
        if not self.at("OP", ")"):
            while True:
                pname = self.eat("ID")
                self.eat("OP", ":")
                ptype = self.parse_type()
                params.append(Param(pname.value, ptype, pname.span))
                if self.at("OP", ","):
                    self.pos += 1
                    continue
                break
        self.eat("OP", ")")
        self.eat("OP", "->")
        ret = self.parse_type()
        body = self.parse_block()
        return FuncDecl(name=name, params=params, ret_type=ret,
                        body=body, span=kw.span)

    def parse_block(self) -> Block:
        lb = self.eat("OP", "{")
        stmts = []
        while not self.at("OP", "}"):
            stmts.append(self.parse_stmt())
        self.eat("OP", "}")
        return Block(stmts=stmts, span=lb.span)

    # --- инструкции ---
    def parse_stmt(self):
        if self.at("var"):     return self.parse_var()
        if self.at("return"):  return self.parse_return()
        if self.at("if"):      return self.parse_if()
        if self.at("while"):   return self.parse_while()
        if self.at("OP", "{"): return self.parse_block()
        # присваивание: ID '=' expr ';'
        if (self.at("ID")
                and self.peek(1).kind == "OP"
                and self.peek(1).value == "="):
            name = self.eat("ID")
            self.eat("OP", "=")
            value = self.parse_expr()
            self.eat("OP", ";")
            return Assign(name=name.value, value=value, span=name.span)
        # выражение-инструкция (например, вызов): expr ';'
        e = self.parse_expr()
        self.eat("OP", ";")
        return e

    def parse_var(self) -> VarDecl:
        kw = self.eat("var")
        name = self.eat("ID")
        dtype = None
        if self.at("OP", ":"):
            self.pos += 1
            dtype = self.parse_type()
        init = None
        if self.at("OP", "="):
            self.pos += 1
            init = self.parse_expr()
        self.eat("OP", ";")
        return VarDecl(name=name.value, declared_type=dtype,
                       init=init, span=kw.span)

    def parse_return(self) -> Return:
        kw = self.eat("return")
        value = None
        if not self.at("OP", ";"):
            value = self.parse_expr()
        self.eat("OP", ";")
        return Return(value=value, span=kw.span)

    def parse_if(self) -> If:
        kw = self.eat("if")
        self.eat("OP", "(")
        cond = self.parse_expr()
        self.eat("OP", ")")
        then = self.parse_stmt()
        els = None
        if self.at("else"):
            self.pos += 1
            els = self.parse_stmt()
        return If(cond=cond, then_branch=then, else_branch=els, span=kw.span)

    def parse_while(self) -> While:
        kw = self.eat("while")
        self.eat("OP", "(")
        cond = self.parse_expr()
        self.eat("OP", ")")
        body = self.parse_stmt()
        return While(cond=cond, body=body, span=kw.span)

    # --- выражения: приоритеты ---
    def parse_expr(self):
        return self.parse_or()

    def _binary(self, sub, ops):
        left = sub()
        while self.peek().kind == "OP" and self.peek().value in ops:
            op = self.eat("OP")
            right = sub()
            left = BinOp(op=op.value, left=left, right=right, span=op.span)
        return left

    def parse_or(self):  return self._binary(self.parse_and, ("||",))
    def parse_and(self): return self._binary(self.parse_eq, ("&&",))
    def parse_eq(self):  return self._binary(self.parse_cmp, ("==", "!="))
    def parse_cmp(self): return self._binary(self.parse_add, ("<", ">", "<=", ">="))
    def parse_add(self): return self._binary(self.parse_mul, ("+", "-"))
    def parse_mul(self): return self._binary(self.parse_unary, ("*", "/"))

    def parse_unary(self):
        if self.at("OP", "-") or self.at("OP", "!"):
            op = self.eat("OP")
            operand = self.parse_unary()
            return UnaryOp(op=op.value, operand=operand, span=op.span)
        return self.parse_primary()

    def parse_primary(self):
        t = self.peek()
        if t.kind == "INT":
            self.pos += 1
            return IntLit(value=int(t.value), span=t.span)
        if t.kind == "STRING":
            self.pos += 1
            raw = t.value[1:-1]
            value = raw.replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")
            return StringLit(value=value, span=t.span)
        if t.kind == "true":
            self.pos += 1
            return BoolLit(value=True, span=t.span)
        if t.kind == "false":
            self.pos += 1
            return BoolLit(value=False, span=t.span)
        if t.kind == "ID":
            self.pos += 1
            name = t.value
            if self.at("OP", "("):
                self.pos += 1
                args = []
                if not self.at("OP", ")"):
                    args.append(self.parse_expr())
                    while self.at("OP", ","):
                        self.pos += 1
                        args.append(self.parse_expr())
                self.eat("OP", ")")
                return Call(name=name, args=args, span=t.span)
            return VarRef(name=name, span=t.span)
        if self.at("OP", "("):
            self.pos += 1
            e = self.parse_expr()
            self.eat("OP", ")")
            return e
        raise self.fail(f"unexpected token {self.show(t)}", t)


def parse(src: str) -> Program:
    """Точка входа: текст программы → Program."""
    return Parser(tokenize(src)).parse_program()
