"""Парсер: исходник → AST.

AST:
    Num(value)              Bool(value)
    Var(name)               Call(name, args)
    Bin(op, left, right)    Un(op, expr)
    Assign(name, expr)
    If(cond, then, else_)   While(cond, body)
    Return(expr|None)       Block(stmts)   Program(stmts)
"""
from dataclasses import dataclass, field
from typing import Optional
from .lexer import Token, tokenize


# ---- узлы AST ----
@dataclass
class Num: value: int
@dataclass
class Bool: value: bool
@dataclass
class Var: name: str
@dataclass
class Bin: op: str; left: object; right: object
@dataclass
class Un: op: str; expr: object
@dataclass
class Assign: name: str; expr: object
@dataclass
class If: cond: object; then: object; else_: Optional[object] = None
@dataclass
class While: cond: object; body: object
@dataclass
class Return: expr: Optional[object] = None
@dataclass
class Call: name: str; args: list = field(default_factory=list)
@dataclass
class Block: stmts: list = field(default_factory=list)
@dataclass
class Program: stmts: list = field(default_factory=list)


class Parser:
    def __init__(self, toks: list[Token]):
        self.toks = toks
        self.pos = 0

    # ---- базовые утилиты ----
    def peek(self) -> Token: return self.toks[self.pos]
    def next(self) -> Token:
        t = self.toks[self.pos]; self.pos += 1; return t
    def eat(self, kind: str, value: str | None = None) -> Token:
        t = self.peek()
        if t.kind != kind or (value is not None and t.value != value):
            want = f"{kind}({value})" if value else kind
            raise SyntaxError(f"Line {t.line}: expected {want}, got {t.kind}({t.value!r})")
        return self.next()

    # ---- верхний уровень ----
    def parse_program(self) -> Program:
        stmts = []
        while self.peek().kind != "eof":
            stmts.append(self.parse_stmt())
        return Program(stmts)

    def parse_block(self) -> Block:
        self.eat("op", "{")
        stmts = []
        while not (self.peek().kind == "op" and self.peek().value == "}"):
            stmts.append(self.parse_stmt())
        self.eat("op", "}")
        return Block(stmts)

    # ---- операторы ----
    def parse_stmt(self):
        t = self.peek()
        if t.kind == "kw":
            if t.value == "var":
                self.next()
                name = self.eat("ident").value
                self.eat("op", ";")
                return Assign(name, Num(0))
            if t.value == "if":
                return self.parse_if()
            if t.value == "while":
                return self.parse_while()
            if t.value == "return":
                self.next()
                if self.peek().kind == "op" and self.peek().value == ";":
                    self.next()
                    return Return(None)
                e = self.parse_expr()
                self.eat("op", ";")
                return Return(e)
        if t.kind == "op" and t.value == "{":
            return self.parse_block()
        # x = expr ;
        if (t.kind == "ident"
                and self.toks[self.pos + 1].kind == "op"
                and self.toks[self.pos + 1].value == "="):
            name = self.next().value
            self.next()  # '='
            e = self.parse_expr()
            self.eat("op", ";")
            return Assign(name, e)
        # выражение как оператор
        e = self.parse_expr()
        self.eat("op", ";")
        return e

    def parse_if(self) -> If:
        self.eat("kw", "if")
        self.eat("op", "(")
        cond = self.parse_expr()
        self.eat("op", ")")
        then = self.parse_block() if (self.peek().kind == "op" and self.peek().value == "{") \
               else self.parse_stmt()
        else_ = None
        if self.peek().kind == "kw" and self.peek().value == "else":
            self.next()
            else_ = self.parse_block() if (self.peek().kind == "op" and self.peek().value == "{") \
                    else self.parse_stmt()
        return If(cond, then, else_)

    def parse_while(self) -> While:
        self.eat("kw", "while")
        self.eat("op", "(")
        cond = self.parse_expr()
        self.eat("op", ")")
        body = self.parse_block() if (self.peek().kind == "op" and self.peek().value == "{") \
               else self.parse_stmt()
        return While(cond, body)

    # ---- выражения ----
    def parse_expr(self): return self.parse_cmp()

    def parse_cmp(self):
        left = self.parse_add()
        while self.peek().kind == "op" and self.peek().value in ("==","!=","<","<=",">",">="):
            op = self.next().value
            right = self.parse_add()
            left = Bin(op, left, right)
        return left

    def parse_add(self):
        left = self.parse_mul()
        while self.peek().kind == "op" and self.peek().value in ("+","-"):
            op = self.next().value
            right = self.parse_mul()
            left = Bin(op, left, right)
        return left

    def parse_mul(self):
        left = self.parse_unary()
        while self.peek().kind == "op" and self.peek().value in ("*","/"):
            op = self.next().value
            right = self.parse_unary()
            left = Bin(op, left, right)
        return left

    def parse_unary(self):
        if self.peek().kind == "op" and self.peek().value == "-":
            self.next()
            return Un("-", self.parse_unary())
        return self.parse_atom()

    def parse_atom(self):
        t = self.peek()
        if t.kind == "num":
            self.next(); return Num(int(t.value))
        if t.kind == "kw" and t.value in ("true", "false"):
            self.next(); return Bool(t.value == "true")
        if t.kind == "ident":
            self.next()
            if self.peek().kind == "op" and self.peek().value == "(":
                self.next()
                args = []
                if not (self.peek().kind == "op" and self.peek().value == ")"):
                    args.append(self.parse_expr())
                    while self.peek().kind == "op" and self.peek().value == ",":
                        self.next(); args.append(self.parse_expr())
                self.eat("op", ")")
                return Call(t.value, args)
            return Var(t.value)
        if t.kind == "op" and t.value == "(":
            self.next()
            e = self.parse_expr()
            self.eat("op", ")")
            return e
        raise SyntaxError(f"Line {t.line}: unexpected token {t.kind}({t.value!r})")


def parse(src: str) -> Program:
    return Parser(tokenize(src)).parse_program()


def parse_file(path: str) -> Program:
    with open(path, encoding="utf-8") as f:
        return parse(f.read())