#Это парсер — программа, которая берёт токены (от лексера) и строит из них дерево AST,
# а если что-то не так — собирает список ошибок.

from __future__ import annotations

from typing import List, Optional

from funny.ast_nodes import (
    Program, FuncDef, Param, Block,
    Assign, If, While, Assert, Assume, Return,
    IntLit, Bool, Var, ArrayGet, Call, Unary, Binary,
)
from funny.lexer_adapter import Token


SYNC_VALUES = {";", "}"}
SYNC_KINDS = {"FUNCTION"}


class ParserError(Exception): #ошибка с позицией
    def __init__(self, line: int, col: int, message: str):
        super().__init__(f"SyntaxError: line {line} col {col}: {message}")
        self.line = line
        self.col = col
        self.message = message


class Parser:
    def __init__(self, tokens: List[Token]):
        self.tokens = tokens #список токенов
        self.pos = 0 #номер текущего токена (курсор)
        self.errors: List[ParserError] = [] #список ошибок, которые встретились при разборе

    # посмотреть текущий токен, не съедая
    def peek(self) -> Optional[Token]:
        if self.pos < len(self.tokens):
            return self.tokens[self.pos]
        return None

    # съесть токен и сдвинуть курсор (pos += 1)
    def advance(self) -> Token:
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    # проверить, совпадает ли текущий токен
    def check(self, kind: Optional[str] = None,
              value: Optional[str] = None) -> bool:
        tok = self.peek()
        if tok is None:
            return False
        if kind is not None and tok.kind != kind:
            return False
        if value is not None and tok.value != value:
            return False
        return True

    # проверить, совпадает ли текущий токен, и если да — съесть его
    def match(self, kind: Optional[str] = None,
              value: Optional[str] = None) -> Optional[Token]:
        if self.check(kind, value):
            return self.advance()
        return None

    # потребовать: если не совпадает — бросить ParserError
    def expect(self, kind: Optional[str] = None,
               value: Optional[str] = None,
               what: str = "") -> Token:
        tok = self.peek()
        if tok is None:
            line, col = self._last_pos()
            raise ParserError(line, col,
                              f"expected {what or kind or value}, got EOF")
        if (kind is not None and tok.kind != kind) or \
           (value is not None and tok.value != value):
            raise ParserError(
                tok.line, tok.col,
                f"expected {what or kind or value}, got {tok.value!r} "
                f"(token kind {tok.kind})"
            )
        return self.advance()

    # получить позицию последнего токена
    def _last_pos(self):
        if self.tokens:
            t = self.tokens[-1]
            return t.line, t.col
        return 1, 1

#режим паники. При ошибке пропускает мусор до безопасного места и продолжает разбор, чтобы собрать сразу все ошибки.
    def recover(self, top_level: bool = False):
        if self.check(value=";"):
            self.advance()
            return
        if self.check(value="}"):
            if top_level:
                self.advance()
            return
        while self.pos < len(self.tokens):
            tok = self.tokens[self.pos]
            if tok.kind in SYNC_KINDS:
                return
            if tok.value in SYNC_VALUES:
                if tok.value == "}" and not top_level:
                    return
                self.advance()
                return
            self.advance()
#
    def _error(self, line: int, col: int, message: str,
               top_level: bool = False):
        self.errors.append(ParserError(line, col, message))
        self.recover(top_level)

#Вся программа: список функций. Корень дерева.
    def parse_program(self) -> Program:
        funcs: List[FuncDef] = []
        while self.peek() is not None:
            if self.check(kind="FUNCTION"):
                try:
                    funcs.append(self.parse_funcdef())
                except ParserError as e:# ошибка в функции — записали, восстановились, идём дальше
                    self.errors.append(e)
                    self.recover(top_level=True)
            else:# на верхнем уровне ожидаем только 'function'
                tok = self.peek()
                self._error(tok.line, tok.col,
                            f"expected 'function', got {tok.value!r}",
                            top_level=True)
        if not funcs:# если ни одной функции не разобралось — это тоже ошибка
            self.errors.append(ParserError(
                1, 1, "empty program: expected at least one function"))
        return Program(funcs=funcs, line=1, col=1)

#Одна функция: function имя(параметры) returns имя { тело }.
    def parse_funcdef(self) -> FuncDef:
        start = self.expect(kind="FUNCTION", what="'function'")
        name = self.expect(kind="IDENT", what="function name")
        self.expect(value="(", what="'('")
        params = self.parse_params()
        self.expect(value=")", what="')'")
        self.expect(kind="RETURNS", what="'returns'")
        ret_name_tok = self.expect(kind="IDENT", what="return value name")

        requires = None
        ensures = None
        if self.check(kind="IDENT", value="requires"):
            self.advance()
            requires = self.parse_expr()
        if self.check(kind="IDENT", value="ensures"):
            self.advance()
            ensures = self.parse_expr()

        body = self.parse_block()
        return FuncDef(#создан узел FuncDef
            name=name.value, params=params,
            returns_name=ret_name_tok.value,
            returns_type=None,
            requires=requires, ensures=ensures, body=body,
            line=start.line, col=start.col,
        )

#Список параметров. Пустой, если следующего IDENT нет.
    def parse_params(self) -> List[Param]:
        params: List[Param] = []
        if not self.check(kind="IDENT"):
            return params
        tok = self.advance()
        params.append(Param(name=tok.value, type=None,
                            line=tok.line, col=tok.col))
        while self.match(value=","):
            tok = self.expect(kind="IDENT", what="parameter name")
            params.append(Param(name=tok.value, type=None,
                                line=tok.line, col=tok.col))
        return params

#Блок { инструкция; инструкция; ... }.
    def parse_block(self) -> Block:
        start = self.expect(value="{", what="'{'")
        stmts: List = []
        while (not self.check(value="}") and not self.check(kind="FUNCTION")
               and self.peek() is not None):
            try:
                stmts.append(self.parse_stmt())
            except ParserError as e:
                self.errors.append(e)
                self.recover()
                if self.peek() is None:
                    break
        self.expect(value="}", what="'}'")
        return Block(stmts=stmts, line=start.line, col=start.col)


    # Инструкции

    def parse_stmt(self): #одна инструкция, ключевое место выбора правила.По одному следующему токену — какое правило применить. Это LL(1).
        tok = self.peek()
        if tok is None:
            raise ParserError(*self._last_pos(),"unexpected EOF in statement")

        if tok.kind == "IF":
            return self.parse_if()
        if tok.kind == "WHILE":
            return self.parse_while()
        if tok.kind == "ASSERT":
            self.advance()
            expr = self.parse_expr()
            self.expect(value=";", what="';'")
            return Assert(cond=expr, line=tok.line, col=tok.col)
        if tok.kind == "ASSUME":
            self.advance()
            expr = self.parse_expr()
            self.expect(value=";", what="';'")
            return Assume(cond=expr, line=tok.line, col=tok.col)
        if tok.kind == "IDENT" and tok.value == "return":
            self.advance()
            value = None
            if not self.check(value=";"):
                value = self.parse_expr()
            self.expect(value=";", what="';'")
            return Return(value=value, line=tok.line, col=tok.col)
        if tok.value == "{":
            return self.parse_block()
        if tok.kind == "IDENT":
            return self.parse_assign()

        raise ParserError(tok.line, tok.col,
                          f"unexpected token {tok.value!r} at statement start")

    def parse_if(self) -> If: #
        start = self.expect(kind="IF", what="'if'")
        self.expect(value="(", what="'('")
        cond = self.parse_expr()
        self.expect(value=")", what="')'")
        then = self.parse_stmt()
        otherwise = None
        if self.match(kind="ELSE"):
            otherwise = self.parse_stmt()
        return If(cond=cond, then=then, otherwise=otherwise,
                  line=start.line, col=start.col)

    def parse_while(self) -> While:
        start = self.expect(kind="WHILE", what="'while'")
        self.expect(value="(", what="'('")
        cond = self.parse_expr()
        self.expect(value=")", what="')'")
        body = self.parse_stmt()
        return While(cond=cond, body=body, line=start.line, col=start.col)

#Присваивание: lvalue = выражение
    def parse_assign(self) -> Assign:
        start_tok = self.peek()
        lvalue = self.parse_lvalue()
        self.expect(value="=", what="'='")
        value = self.parse_expr()
        self.expect(value=";", what="';'")
        return Assign(target=lvalue, value=value,
                      line=start_tok.line, col=start_tok.col)

#Левая часть присваивания: имя или a[i].
    def parse_lvalue(self):
        tok = self.expect(kind="IDENT", what="identifier")
        if self.check(value="["):
            self.advance()
            index = self.parse_expr()
            self.expect(value="]", what="']'")
            return ArrayGet(name=tok.value, index=index,
                            line=tok.line, col=tok.col)
        return Var(name=tok.value, line=tok.line, col=tok.col)

    def parse_expr(self):
        return self.parse_or()

    def parse_or(self):
        left = self.parse_and()
        while self.check(value="||") or self.check(kind="IDENT", value="or"):
            tok = self.advance()
            right = self.parse_and()
            left = Binary(op=tok.value, left=left, right=right,
                          line=tok.line, col=tok.col)
        return left

    def parse_and(self):
        left = self.parse_eq()
        while self.check(value="&&") or self.check(kind="IDENT", value="and"):
            tok = self.advance()
            right = self.parse_eq()
            left = Binary(op=tok.value, left=left, right=right,
                          line=tok.line, col=tok.col)
        return left

    def parse_eq(self):
        left = self.parse_rel()
        while self.check(kind="EQ") or self.check(kind="NE"):
            tok = self.advance()
            right = self.parse_rel()
            left = Binary(op=tok.value, left=left, right=right,
                          line=tok.line, col=tok.col)
        return left

    def parse_rel(self):
        left = self.parse_add()
        while (self.check(kind="LE") or self.check(kind="GE")
               or self.check(kind="OP", value="<")
               or self.check(kind="OP", value=">")):
            tok = self.advance()
            right = self.parse_add()
            left = Binary(op=tok.value, left=left, right=right,
                          line=tok.line, col=tok.col)
        return left

    # чем глубже метод — тем выше приоритет его оператора.
    def parse_add(self):
        left = self.parse_mul()
        while self.check(value="+") or self.check(value="-"):
            tok = self.advance()
            right = self.parse_mul()
            left = Binary(op=tok.value, left=left, right=right,
                          line=tok.line, col=tok.col)
        return left

    def parse_mul(self):
        left = self.parse_unary()
        while self.check(value="*") or self.check(value="/"):
            tok = self.advance()
            right = self.parse_unary()
            left = Binary(op=tok.value, left=left, right=right,
                          line=tok.line, col=tok.col)
        return left

    def parse_unary(self):
        tok = self.peek()
        if tok is not None and tok.value in {"-", "!", "not"}:
            self.advance()
            operand = self.parse_unary()
            return Unary(op=tok.value, operand=operand,
                         line=tok.line, col=tok.col)
        return self.parse_postfix()

    def parse_postfix(self):
        node = self.parse_primary()
        while self.check(value="["):
            open_tok = self.advance()
            index = self.parse_expr()
            self.expect(value="]", what="']'")
            if not isinstance(node, Var):
                raise ParserError(open_tok.line, open_tok.col,
                                  "array access requires an identifier")
            node = ArrayGet(name=node.name, index=index,
                            line=node.line, col=node.col)
        return node

    def parse_primary(self):
        tok = self.peek()
        if tok is None:
            raise ParserError(*self._last_pos(),
                              "unexpected EOF in expression")

        if tok.kind == "INT":
            self.advance()
            return IntLit(value=int(tok.value), line=tok.line, col=tok.col)

        if tok.kind == "IDENT":
            self.advance()
            if tok.value in {"true", "false"}:
                return Bool(value=tok.value == "true",
                            line=tok.line, col=tok.col)
            if self.check(value="("):
                self.advance()
                args: List = []
                if not self.check(value=")"):
                    args.append(self.parse_expr())
                    while self.match(value=","):
                        args.append(self.parse_expr())
                self.expect(value=")", what="')'")
                return Call(name=tok.value, args=args,
                            line=tok.line, col=tok.col)
            return Var(name=tok.value, line=tok.line, col=tok.col)

        if tok.value == "(":
            self.advance()
            expr = self.parse_expr()
            self.expect(value=")", what="')'")
            return expr

        raise ParserError(tok.line, tok.col,
                          f"unexpected token {tok.value!r} in expression")

#Входная точка: токены → (дерево, ошибки).
def parse(tokens: List[Token]):
    p = Parser(tokens)
    program = p.parse_program()
    return program, p.errors