"""
Recursive Descent Parser for the Funny Language.
Performs T0 desugaring:
- `a[i] = v;` (where `a` is an identifier) is desugared into `a = a.with(i, v);`
  with `desugared_from_index=True` so semantic analysis can distinguish array-param mutation
  from local array functional update.
Supports:
- Functions with or without leading `fun`
- Any order of `returns`, `requires`, and `ensures` before `{`
- Parenthesized and unparenthesized comma-separated return specs (`returns a:int, b:int`)
- Single-statement or block bodies in `if` / `else` / `while`
- Top-level formula definitions: `name(params) => expr;`
- Quantifiers with `|` (`forall (k: int | cond -> body)`) or `.` (`forall k: int. body`)
"""

from typing import List, Optional
from .ast_nodes import (
    FunnyType, TYPE_INT, TYPE_BOOL, TYPE_INT_ARRAY,
    Expr, IntLit, BoolLit, VarExpr, OldExpr, ArrayLit, ArrayAlloc,
    ArrayLength, ArrayIndex, ArrayWith, UnaryOp, BinOp, CallExpr, QuantifierExpr,
    Stmt, AssignStmt, IfStmt, WhileStmt, ReturnStmt, AssertStmt, ExprStmt,
    ParamSpec, ReturnSpec, FunctionDef, Module
)
from .lexer import Token


class ParseError(Exception):
    def __init__(self, message: str, line: int, col: int):
        super().__init__(f"{line}:{col}: ParseError: {message}")
        self.line = line
        self.col = col


class Parser:
    def __init__(self, tokens: List[Token]):
        self.tokens = tokens
        self.pos = 0

    def peek(self, offset: int = 0) -> Token:
        idx = self.pos + offset
        if idx >= len(self.tokens):
            return self.tokens[-1]
        return self.tokens[idx]

    def match(self, kind: str) -> Optional[Token]:
        if self.peek().kind == kind:
            tok = self.peek()
            self.pos += 1
            return tok
        return None

    def expect(self, kind: str, msg: Optional[str] = None) -> Token:
        tok = self.peek()
        if tok.kind != kind:
            raise ParseError(msg or f"Expected {kind}, got {tok.kind} ('{tok.value}')", tok.line, tok.col)
        self.pos += 1
        return tok

    def _is_formula_def(self) -> bool:
        if self.peek().kind != "IDENT" or self.peek(1).kind != "LPAREN":
            return False
        depth = 0
        i = self.pos + 1
        while i < len(self.tokens):
            k = self.tokens[i].kind
            if k == "LPAREN":
                depth += 1
            elif k == "RPAREN":
                depth -= 1
                if depth == 0:
                    return i + 1 < len(self.tokens) and self.tokens[i + 1].kind == "FAT_ARROW"
            elif k == "EOF":
                return False
            i += 1
        return False

    def parse_module(self, name: str = "FunnyModule") -> Module:
        functions: List[FunctionDef] = []
        formulas: List[FunctionDef] = []
        while self.peek().kind != "EOF":
            if self.peek().kind == "KW_FUN":
                functions.append(self.parse_function(require_fun_keyword=True))
            elif self._is_formula_def():
                formulas.append(self.parse_formula())
            elif self.peek().kind == "IDENT" and self.peek(1).kind == "LPAREN":
                functions.append(self.parse_function(require_fun_keyword=False))
            else:
                tok = self.peek()
                raise ParseError(f"Expected 'fun', got {tok.kind} ('{tok.value}')", tok.line, tok.col)

        mod = Module(name=name, functions=functions + formulas)
        setattr(mod, "formulas", formulas)
        return mod

    def parse_formula(self) -> FunctionDef:
        name_tok = self.expect("IDENT", "Expected formula name")
        params = self.parse_param_list()
        self.expect("FAT_ARROW", "Expected '=>' in formula definition")
        body_expr = self.parse_expr()
        self.expect("SEMI", "Expected ';' after formula definition")
        ret_typ = body_expr.inferred_type or TYPE_BOOL
        return FunctionDef(
            name=name_tok.value,
            params=params,
            returns=[ReturnSpec(name=None, typ=ret_typ, line=name_tok.line, col=name_tok.col)],
            body=[ReturnStmt(values=[body_expr], line=body_expr.line, col=body_expr.col)],
            line=name_tok.line,
            col=name_tok.col,
        )

    def parse_param_list(self) -> List[ParamSpec]:
        self.expect("LPAREN", "Expected '(' after function name")
        params: List[ParamSpec] = []
        if self.peek().kind != "RPAREN":
            while True:
                p_name = self.expect("IDENT", "Expected parameter name")
                self.expect("COLON", "Expected ':' after parameter name")
                p_typ = self.parse_type()
                params.append(ParamSpec(name=p_name.value, typ=p_typ, line=p_name.line, col=p_name.col))
                if not self.match("COMMA"):
                    break
        self.expect("RPAREN", "Expected ')' after parameter list")
        return params

    def parse_function(self, require_fun_keyword: bool = True) -> FunctionDef:
        if require_fun_keyword:
            start_tok = self.expect("KW_FUN", "Expected 'fun'")
            name_tok = self.expect("IDENT", "Expected function name")
        else:
            name_tok = self.expect("IDENT", "Expected function name")
            start_tok = name_tok

        params = self.parse_param_list()

        returns: List[ReturnSpec] = []
        requires: List[Expr] = []
        ensures: List[Expr] = []
        while self.peek().kind in ("KW_RETURNS", "KW_REQUIRES", "KW_ENSURES"):
            if self.match("KW_RETURNS"):
                returns.extend(self.parse_return_specs())
            elif self.match("KW_REQUIRES"):
                requires.append(self.parse_expr())
            elif self.match("KW_ENSURES"):
                ensures.append(self.parse_expr())

        body = self.parse_block()
        return FunctionDef(
            name=name_tok.value,
            params=params,
            returns=returns,
            body=body,
            requires=requires,
            ensures=ensures,
            line=start_tok.line,
            col=start_tok.col,
        )

    def parse_return_specs(self) -> List[ReturnSpec]:
        specs: List[ReturnSpec] = []
        if self.match("LPAREN"):
            if self.peek().kind != "RPAREN":
                while True:
                    specs.append(self.parse_single_return_spec())
                    if not self.match("COMMA"):
                        break
            self.expect("RPAREN", "Expected ')' after return specification")
            return specs

        while True:
            specs.append(self.parse_single_return_spec())
            if not self.match("COMMA"):
                break
        return specs

    def parse_single_return_spec(self) -> ReturnSpec:
        tok = self.peek()
        if tok.kind == "IDENT" and self.peek(1).kind == "COLON":
            self.pos += 2
            typ = self.parse_type()
            return ReturnSpec(name=tok.value, typ=typ, line=tok.line, col=tok.col)
        typ = self.parse_type()
        return ReturnSpec(name=None, typ=typ, line=tok.line, col=tok.col)

    def parse_type(self) -> FunnyType:
        tok = self.peek()
        if tok.kind == "KW_INT":
            self.pos += 1
            if self.match("LBRACKET"):
                self.expect("RBRACKET", "Expected ']' in int[]")
                return TYPE_INT_ARRAY
            return TYPE_INT
        if tok.kind == "KW_BOOL":
            self.pos += 1
            if self.match("LBRACKET"):
                self.expect("RBRACKET", "Expected ']' in bool[]")
                return FunnyType("bool[]", TYPE_BOOL)
            return TYPE_BOOL
        if tok.kind == "KW_ARRAY":
            self.pos += 1
            if self.match("LT"):
                elem = self.parse_type()
                self.expect("GT", "Expected '>' after array element type")
                return FunnyType("array", elem)
            return TYPE_INT_ARRAY
        raise ParseError(f"Expected type, got {tok.kind} ('{tok.value}')", tok.line, tok.col)

    def parse_block(self) -> List[Stmt]:
        self.expect("LBRACE", "Expected '{'")
        stmts: List[Stmt] = []
        while self.peek().kind != "RBRACE":
            if self.peek().kind == "EOF":
                t = self.peek()
                raise ParseError("Unexpected EOF inside block, expected '}'", t.line, t.col)
            stmts.append(self.parse_stmt())
        self.expect("RBRACE", "Expected '}'")
        return stmts

    def parse_stmt(self) -> Stmt:
        tok = self.peek()

        if tok.kind == "KW_IF":
            self.pos += 1
            self.expect("LPAREN", "Expected '(' after 'if'")
            cond = self.parse_expr()
            self.expect("RPAREN", "Expected ')' after if condition")
            then_body = self.parse_single_or_block()
            else_body: List[Stmt] = []
            if self.match("KW_ELSE"):
                if self.peek().kind == "KW_IF":
                    else_body = [self.parse_stmt()]
                else:
                    else_body = self.parse_single_or_block()
            return IfStmt(cond=cond, then_body=then_body, else_body=else_body, line=tok.line, col=tok.col)

        if tok.kind == "KW_WHILE":
            self.pos += 1
            self.expect("LPAREN", "Expected '(' after 'while'")
            cond = self.parse_expr()
            self.expect("RPAREN", "Expected ')' after while condition")
            invariants: List[Expr] = []
            while self.match("KW_INVARIANT"):
                invariants.append(self.parse_expr())
            body = self.parse_single_or_block()
            return WhileStmt(cond=cond, invariants=invariants, body=body, line=tok.line, col=tok.col)

        if tok.kind == "KW_RETURN":
            self.pos += 1
            values: List[Expr] = []
            if self.peek().kind != "SEMI":
                while True:
                    values.append(self.parse_expr())
                    if not self.match("COMMA"):
                        break
            self.expect("SEMI", "Expected ';' after return statement")
            return ReturnStmt(values=values, line=tok.line, col=tok.col)

        if tok.kind in ("KW_ASSERT", "KW_ASSUME"):
            kind = "assert" if tok.kind == "KW_ASSERT" else "assume"
            self.pos += 1
            cond = self.parse_expr()
            self.expect("SEMI", f"Expected ';' after {kind}")
            return AssertStmt(kind=kind, cond=cond, line=tok.line, col=tok.col)

        if tok.kind == "IDENT":
            if self.peek(1).kind == "LBRACKET":
                saved_pos = self.pos
                arr_ident = self.expect("IDENT")
                self.expect("LBRACKET")
                idx_expr = self.parse_expr()
                self.expect("RBRACKET", "Expected ']' in array index assignment")
                if self.match("ASSIGN"):
                    val_expr = self.parse_expr()
                    self.expect("SEMI", "Expected ';' after array assignment")
                    with_expr = ArrayWith(
                        array=VarExpr(name=arr_ident.value, line=arr_ident.line, col=arr_ident.col),
                        index=idx_expr,
                        value=val_expr,
                        line=tok.line,
                        col=tok.col,
                    )
                    return AssignStmt(
                        targets=[arr_ident.value],
                        values=[with_expr],
                        desugared_from_index=True,
                        line=tok.line,
                        col=tok.col,
                    )
                self.pos = saved_pos

            if self.peek(1).kind in ("ASSIGN", "COMMA"):
                targets: List[str] = []
                while True:
                    id_tok = self.expect("IDENT", "Expected target variable")
                    targets.append(id_tok.value)
                    if not self.match("COMMA"):
                        break
                self.expect("ASSIGN", "Expected '=' in assignment")
                values: List[Expr] = []
                while True:
                    values.append(self.parse_expr())
                    if not self.match("COMMA"):
                        break
                self.expect("SEMI", "Expected ';' after assignment")
                return AssignStmt(targets=targets, values=values, desugared_from_index=False, line=tok.line, col=tok.col)

        expr = self.parse_expr()
        self.expect("SEMI", "Expected ';' after expression")
        return ExprStmt(expr=expr, line=tok.line, col=tok.col)

    def parse_single_or_block(self) -> List[Stmt]:
        if self.peek().kind == "LBRACE":
            return self.parse_block()
        return [self.parse_stmt()]

    def parse_expr(self) -> Expr:
        return self.parse_iff()

    def parse_iff(self) -> Expr:
        left = self.parse_implies()
        while self.peek().kind == "IFF":
            op_tok = self.peek()
            self.pos += 1
            right = self.parse_implies()
            left = BinOp(op="<->", left=left, right=right, line=op_tok.line, col=op_tok.col)
        return left

    def parse_implies(self) -> Expr:
        left = self.parse_or()
        while self.peek().kind == "ARROW":
            op_tok = self.peek()
            self.pos += 1
            right = self.parse_or()
            left = BinOp(op="->", left=left, right=right, line=op_tok.line, col=op_tok.col)
        return left

    def parse_or(self) -> Expr:
        left = self.parse_and()
        while self.peek().kind == "OROR":
            op_tok = self.peek()
            self.pos += 1
            right = self.parse_and()
            left = BinOp(op="||", left=left, right=right, line=op_tok.line, col=op_tok.col)
        return left

    def parse_and(self) -> Expr:
        left = self.parse_equality()
        while self.peek().kind == "ANDAND":
            op_tok = self.peek()
            self.pos += 1
            right = self.parse_equality()
            left = BinOp(op="&&", left=left, right=right, line=op_tok.line, col=op_tok.col)
        return left

    def parse_equality(self) -> Expr:
        left = self.parse_rel()
        while self.peek().kind in ("EQEQ", "NEQ"):
            op_tok = self.peek()
            self.pos += 1
            right = self.parse_rel()
            left = BinOp(op=op_tok.value, left=left, right=right, line=op_tok.line, col=op_tok.col)
        return left

    def parse_rel(self) -> Expr:
        left = self.parse_add()
        while self.peek().kind in ("LT", "LTE", "GT", "GTE"):
            op_tok = self.peek()
            self.pos += 1
            right = self.parse_add()
            left = BinOp(op=op_tok.value, left=left, right=right, line=op_tok.line, col=op_tok.col)
        return left

    def parse_add(self) -> Expr:
        left = self.parse_mul()
        while self.peek().kind in ("PLUS", "MINUS"):
            op_tok = self.peek()
            self.pos += 1
            right = self.parse_mul()
            left = BinOp(op=op_tok.value, left=left, right=right, line=op_tok.line, col=op_tok.col)
        return left

    def parse_mul(self) -> Expr:
        left = self.parse_unary()
        while self.peek().kind in ("STAR", "SLASH", "PERCENT"):
            op_tok = self.peek()
            self.pos += 1
            right = self.parse_unary()
            left = BinOp(op=op_tok.value, left=left, right=right, line=op_tok.line, col=op_tok.col)
        return left

    def parse_unary(self) -> Expr:
        tok = self.peek()
        if tok.kind in ("MINUS", "BANG"):
            self.pos += 1
            operand = self.parse_unary()
            return UnaryOp(op=tok.value, operand=operand, line=tok.line, col=tok.col)
        return self.parse_postfix()

    def parse_postfix(self) -> Expr:
        expr = self.parse_primary()
        while True:
            if self.match("LBRACKET"):
                idx_tok = self.peek()
                idx = self.parse_expr()
                self.expect("RBRACKET", "Expected ']' after index")
                expr = ArrayIndex(array=expr, index=idx, line=idx_tok.line, col=idx_tok.col)
            elif self.match("DOT"):
                dot_tok = self.peek()
                if self.match("KW_LENGTH"):
                    expr = ArrayLength(array=expr, line=dot_tok.line, col=dot_tok.col)
                else:
                    ident = self.expect("IDENT", "Expected member name after '.'")
                    if ident.value == "length":
                        expr = ArrayLength(array=expr, line=ident.line, col=ident.col)
                    else:
                        raise ParseError(f"Unknown member '.{ident.value}'", ident.line, ident.col)
            else:
                break
        return expr

    def parse_primary(self) -> Expr:
        tok = self.peek()

        if tok.kind == "INT":
            self.pos += 1
            return IntLit(value=int(tok.value), line=tok.line, col=tok.col)

        if tok.kind == "KW_TRUE":
            self.pos += 1
            return BoolLit(value=True, line=tok.line, col=tok.col)

        if tok.kind == "KW_FALSE":
            self.pos += 1
            return BoolLit(value=False, line=tok.line, col=tok.col)

        if tok.kind == "KW_OLD":
            self.pos += 1
            self.expect("LPAREN", "Expected '(' after 'old'")
            inner = self.parse_expr()
            self.expect("RPAREN", "Expected ')' after old expression")
            return OldExpr(expr=inner, line=tok.line, col=tok.col)

        if tok.kind in ("KW_FORALL", "KW_EXISTS"):
            q_kind = "forall" if tok.kind == "KW_FORALL" else "exists"
            self.pos += 1
            has_paren = self.match("LPAREN") is not None
            v_tok = self.expect("IDENT", "Expected quantifier bound variable")
            self.expect("COLON", "Expected ':' after quantifier variable")
            v_typ = self.parse_type()
            if self.match("PIPE"):
                body = self.parse_expr()
            else:
                self.expect("DOT", "Expected '|' or '.' after quantifier variable type")
                body = self.parse_expr()
            if has_paren:
                self.expect("RPAREN", "Expected ')' after quantifier expression")
            return QuantifierExpr(
                kind=q_kind, var_name=v_tok.value, var_type=v_typ, body=body, line=tok.line, col=tok.col
            )

        if tok.kind == "KW_NEW":
            self.pos += 1
            if self.match("KW_INT"):
                self.expect("LBRACKET", "Expected '[' after 'new int'")
                sz = self.parse_expr()
                self.expect("RBRACKET", "Expected ']' after array size")
                return ArrayAlloc(size=sz, line=tok.line, col=tok.col)
            if self.match("KW_ARRAY"):
                if self.match("LT"):
                    self.parse_type()
                    self.expect("GT", "Expected '>'")
                self.expect("LPAREN", "Expected '('")
                sz = self.parse_expr()
                self.expect("RPAREN", "Expected ')'")
                return ArrayAlloc(size=sz, line=tok.line, col=tok.col)
            raise ParseError("Expected type after 'new'", tok.line, tok.col)

        if tok.kind == "LBRACKET":
            self.pos += 1
            elems: List[Expr] = []
            if self.peek().kind != "RBRACKET":
                while True:
                    elems.append(self.parse_expr())
                    if not self.match("COMMA"):
                        break
            self.expect("RBRACKET", "Expected ']' after array literal")
            return ArrayLit(elements=elems, line=tok.line, col=tok.col)

        if tok.kind == "LPAREN":
            self.pos += 1
            inner = self.parse_expr()
            self.expect("RPAREN", "Expected ')'")
            return inner

        if tok.kind in ("IDENT", "KW_LENGTH"):
            callee = tok.value
            self.pos += 1
            if self.match("LPAREN"):
                args: List[Expr] = []
                if self.peek().kind != "RPAREN":
                    while True:
                        args.append(self.parse_expr())
                        if not self.match("COMMA"):
                            break
                self.expect("RPAREN", "Expected ')' after call arguments")
                return CallExpr(callee=callee, args=args, line=tok.line, col=tok.col)
            if tok.kind == "IDENT":
                return VarExpr(name=tok.value, line=tok.line, col=tok.col)
            raise ParseError(f"Unexpected keyword '{tok.value}'", tok.line, tok.col)

        raise ParseError(f"Unexpected token {tok.kind} ('{tok.value}') in expression", tok.line, tok.col)
