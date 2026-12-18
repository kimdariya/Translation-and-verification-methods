"""
Semantic Analyzer & Type Checker for the Funny Language (T1).
Enforces:
- Parameters are read-only, including assignments inside loops; mutating an array parameter via indexing
  (`a[i] = v` desugared from index assignment) also raises SemanticError
- Consistent local variable types
- Type checking for arithmetic, comparisons, boolean logic, arrays, calls, length(a), and contracts
- Single-value requirement when a function call is used inside an expression
- Return arity and return type checks (including named return variables without trailing `return`)
"""

from dataclasses import dataclass, field
from typing import Dict, List
from .ast_nodes import (
    FunnyType, TYPE_INT, TYPE_BOOL, TYPE_INT_ARRAY,
    Expr, IntLit, BoolLit, VarExpr, OldExpr, ArrayLit, ArrayAlloc,
    ArrayLength, ArrayIndex, ArrayWith, UnaryOp, BinOp, CallExpr, QuantifierExpr,
    Stmt, AssignStmt, IfStmt, WhileStmt, ReturnStmt, AssertStmt, ExprStmt,
    FunctionDef, Module
)


class SemanticError(Exception):
    def __init__(self, message: str, line: int, col: int):
        super().__init__(f"{line}:{col}: SemanticError: {message}")
        self.line = line
        self.col = col


@dataclass
class FunctionSignature:
    name: str
    param_types: List[FunnyType]
    return_types: List[FunnyType]


@dataclass
class FunctionSymbolTable:
    func_name: str
    params: Dict[str, FunnyType] = field(default_factory=dict)
    locals: Dict[str, FunnyType] = field(default_factory=dict)
    return_types: List[FunnyType] = field(default_factory=list)


def _normalize_type(t: FunnyType, line: int = 1, col: int = 1) -> FunnyType:
    if t.name == "array":
        if t.elem_type == TYPE_INT:
            return TYPE_INT_ARRAY
        raise SemanticError(
            f"Only array<int> is supported, got {t}",
            line,
            col,
        )
    return t


class SemanticAnalyzer:
    def __init__(self):
        self.functions: Dict[str, FunctionSignature] = {}

    def analyze_module(self, module: Module) -> Dict[str, FunctionSymbolTable]:
        self.functions.clear()
        for fn in module.functions:
            if fn.name in self.functions:
                raise SemanticError(f"Duplicate function '{fn.name}'", fn.line, fn.col)
            self.functions[fn.name] = FunctionSignature(
                name=fn.name,
                param_types=[_normalize_type(p.typ, p.line, p.col) for p in fn.params],
                return_types=[_normalize_type(r.typ, r.line, r.col) for r in fn.returns],
            )

        tables: Dict[str, FunctionSymbolTable] = {}
        for fn in module.functions:
            tables[fn.name] = self.analyze_function(fn)
        return tables

    def analyze_function(self, fn: FunctionDef) -> FunctionSymbolTable:
        sym = FunctionSymbolTable(
            func_name=fn.name,
            return_types=[_normalize_type(r.typ, r.line, r.col) for r in fn.returns],
        )
        for p in fn.params:
            norm_t = _normalize_type(p.typ, p.line, p.col)
            if p.name in sym.params:
                raise SemanticError(f"Duplicate parameter '{p.name}'", p.line, p.col)
            sym.params[p.name] = norm_t

        for r in fn.returns:
            if r.name:
                norm_r = _normalize_type(r.typ, r.line, r.col)
                if r.name in sym.params:
                    raise SemanticError(f"Return name '{r.name}' conflicts with parameter", r.line, r.col)
                sym.locals[r.name] = norm_r

        for req in fn.requires:
            t = self.check_expr(req, sym, allow_old=False)
            if t != TYPE_BOOL:
                raise SemanticError(f"'requires' condition must be bool, got {t}", req.line, req.col)

        for ens in fn.ensures:
            t = self.check_expr(ens, sym, allow_old=True)
            if t != TYPE_BOOL:
                raise SemanticError(f"'ensures' condition must be bool, got {t}", ens.line, ens.col)

        has_explicit_return = False
        for stmt in fn.body:
            if isinstance(stmt, ReturnStmt):
                has_explicit_return = True
            self.check_stmt(stmt, sym)

        if not has_explicit_return and fn.returns:
            for r in fn.returns:
                if not r.name:
                    raise SemanticError(
                        f"Function '{fn.name}' with unnamed return must contain a 'return' statement",
                        fn.line, fn.col
                    )
                if r.name not in sym.locals:
                    raise SemanticError(
                        f"Named return '{r.name}' in function '{fn.name}' is never assigned",
                        r.line, r.col
                    )

        return sym

    def check_stmt(self, stmt: Stmt, sym: FunctionSymbolTable):
        if isinstance(stmt, AssignStmt):
            for target in stmt.targets:
                if target in sym.params:
                    if stmt.desugared_from_index and sym.params[target].is_array():
                        raise SemanticError(
                            f"Cannot mutate array parameter '{target}' (parameters are read-only)",
                            stmt.line, stmt.col
                        )
                    raise SemanticError(
                        f"Cannot assign to read-only parameter '{target}'",
                        stmt.line, stmt.col
                    )

            if len(stmt.values) == 1 and isinstance(stmt.values[0], CallExpr) and stmt.values[0].callee != "length":
                call = stmt.values[0]
                if call.callee not in self.functions:
                    raise SemanticError(f"Unknown function '{call.callee}'", call.line, call.col)
                sig = self.functions[call.callee]
                self._check_call_args(call, sig, sym)
                if len(sig.return_types) != len(stmt.targets):
                    raise SemanticError(
                        f"Function '{call.callee}' returns {len(sig.return_types)} values, "
                        f"but {len(stmt.targets)} targets were given",
                        stmt.line, stmt.col
                    )
                for target, ret_t in zip(stmt.targets, sig.return_types):
                    self._bind_or_check_var(target, ret_t, sym, stmt.line, stmt.col)
                return

            if len(stmt.targets) != len(stmt.values):
                raise SemanticError(
                    f"Assignment arity mismatch: {len(stmt.targets)} targets vs {len(stmt.values)} values",
                    stmt.line, stmt.col
                )

            rhs_types = [self.check_expr(val, sym, allow_old=False) for val in stmt.values]
            for target, rhs_t in zip(stmt.targets, rhs_types):
                self._bind_or_check_var(target, rhs_t, sym, stmt.line, stmt.col)
            return

        if isinstance(stmt, IfStmt):
            cond_t = self.check_expr(stmt.cond, sym, allow_old=False)
            if cond_t != TYPE_BOOL:
                raise SemanticError(f"If condition must be bool, got {cond_t}", stmt.cond.line, stmt.cond.col)
            for s in stmt.then_body:
                self.check_stmt(s, sym)
            for s in stmt.else_body:
                self.check_stmt(s, sym)
            return

        if isinstance(stmt, WhileStmt):
            cond_t = self.check_expr(stmt.cond, sym, allow_old=False)
            if cond_t != TYPE_BOOL:
                raise SemanticError(f"While condition must be bool, got {cond_t}", stmt.cond.line, stmt.cond.col)
            for inv in stmt.invariants:
                inv_t = self.check_expr(inv, sym, allow_old=False)
                if inv_t != TYPE_BOOL:
                    raise SemanticError(f"Loop invariant must be bool, got {inv_t}", inv.line, inv.col)
            for s in stmt.body:
                self.check_stmt(s, sym)
            return

        if isinstance(stmt, ReturnStmt):
            expected = sym.return_types
            if len(stmt.values) == 1 and isinstance(stmt.values[0], CallExpr) and stmt.values[0].callee != "length" and len(expected) > 1:
                call = stmt.values[0]
                if call.callee not in self.functions:
                    raise SemanticError(f"Unknown function '{call.callee}'", call.line, call.col)
                sig = self.functions[call.callee]
                self._check_call_args(call, sig, sym)
                if len(sig.return_types) != len(expected):
                    raise SemanticError(
                        f"Return arity mismatch: expected {len(expected)}, got {len(sig.return_types)}",
                        stmt.line, stmt.col
                    )
                for got_t, exp_t in zip(sig.return_types, expected):
                    if got_t != exp_t:
                        raise SemanticError(f"Return type mismatch: expected {exp_t}, got {got_t}", stmt.line, stmt.col)
                return

            if len(stmt.values) != len(expected):
                raise SemanticError(
                    f"Return arity mismatch: expected {len(expected)} values, got {len(stmt.values)}",
                    stmt.line, stmt.col
                )
            for val, exp_t in zip(stmt.values, expected):
                got_t = self.check_expr(val, sym, allow_old=False)
                if got_t != exp_t:
                    raise SemanticError(
                        f"Return type mismatch: expected {exp_t}, got {got_t}",
                        val.line, val.col
                    )
            return

        if isinstance(stmt, AssertStmt):
            t = self.check_expr(stmt.cond, sym, allow_old=False)
            if t != TYPE_BOOL:
                raise SemanticError(f"{stmt.kind} expression must be bool, got {t}", stmt.cond.line, stmt.cond.col)
            return

        if isinstance(stmt, ExprStmt):
            self.check_expr(stmt.expr, sym, allow_old=False)
            return

    def _bind_or_check_var(self, name: str, typ: FunnyType, sym: FunctionSymbolTable, line: int, col: int):
        norm = _normalize_type(typ, line, col)
        if name in sym.params:
            prev = sym.params[name]
            if prev != norm:
                raise SemanticError(
                    f"Cannot reassign parameter '{name}' of type {prev} with value of type {norm}",
                    line, col
                )
            return
        if name in sym.locals:
            prev = sym.locals[name]
            if prev != norm:
                raise SemanticError(
                    f"Cannot reassign variable '{name}' of type {prev} with value of type {norm}",
                    line, col
                )
        else:
            sym.locals[name] = norm

    def _check_call_args(self, call: CallExpr, sig: FunctionSignature, sym: FunctionSymbolTable):
        if len(call.args) != len(sig.param_types):
            raise SemanticError(
                f"Function '{call.callee}' expects {len(sig.param_types)} arguments, got {len(call.args)}",
                call.line, call.col
            )
        for arg, exp_t in zip(call.args, sig.param_types):
            got_t = self.check_expr(arg, sym, allow_old=False)
            if got_t != exp_t:
                raise SemanticError(
                    f"Argument type mismatch in call to '{call.callee}': expected {exp_t}, got {got_t}",
                    arg.line, arg.col
                )

    def check_expr(self, expr: Expr, sym: FunctionSymbolTable, allow_old: bool = False) -> FunnyType:
        if isinstance(expr, bool):
            return TYPE_BOOL
        if isinstance(expr, int):
            return TYPE_INT
        if isinstance(expr, IntLit):
            if not -(1 << 31) <= expr.value <= (1 << 31) - 1:
                raise SemanticError(
                    f"Integer literal {expr.value} is outside the signed 32-bit range",
                    expr.line,
                    expr.col,
                )
            expr.inferred_type = TYPE_INT
            return TYPE_INT

        if isinstance(expr, BoolLit):
            expr.inferred_type = TYPE_BOOL
            return TYPE_BOOL

        if isinstance(expr, VarExpr):
            if expr.name in sym.params:
                t = sym.params[expr.name]
            elif expr.name in sym.locals:
                t = sym.locals[expr.name]
            else:
                raise SemanticError(f"Undefined variable '{expr.name}'", getattr(expr, 'line', 1), getattr(expr, 'col', 1))
            expr.inferred_type = t
            return t

        if isinstance(expr, OldExpr):
            if not allow_old:
                raise SemanticError("'old(...)' is only valid inside 'ensures'", getattr(expr, 'line', 1), getattr(expr, 'col', 1))
            inner_t = self.check_expr(expr.expr, sym, allow_old=True)
            expr.inferred_type = inner_t
            return inner_t

        if isinstance(expr, ArrayLit):
            for el in expr.elements:
                el_t = self.check_expr(el, sym, allow_old=allow_old)
                if el_t != TYPE_INT:
                    raise SemanticError(f"Array literal elements must be int, got {el_t}", el.line, el.col)
            expr.inferred_type = TYPE_INT_ARRAY
            return TYPE_INT_ARRAY

        if isinstance(expr, ArrayAlloc):
            sz_t = self.check_expr(expr.size, sym, allow_old=allow_old)
            if sz_t != TYPE_INT:
                raise SemanticError(f"Array size must be int, got {sz_t}", expr.size.line, expr.size.col)
            expr.inferred_type = TYPE_INT_ARRAY
            return TYPE_INT_ARRAY

        if isinstance(expr, ArrayLength):
            arr_t = self.check_expr(expr.array, sym, allow_old=allow_old)
            if not arr_t.is_array():
                raise SemanticError(f"'.length' requires an array, got {arr_t}", expr.array.line, expr.array.col)
            expr.inferred_type = TYPE_INT
            return TYPE_INT

        if isinstance(expr, ArrayIndex):
            arr_t = self.check_expr(expr.array, sym, allow_old=allow_old)
            if not arr_t.is_array():
                raise SemanticError(f"Indexing requires an array, got {arr_t}", expr.array.line, expr.array.col)
            idx_t = self.check_expr(expr.index, sym, allow_old=allow_old)
            if idx_t != TYPE_INT:
                raise SemanticError(f"Array index must be int, got {idx_t}", expr.index.line, expr.index.col)
            expr.inferred_type = TYPE_INT
            return TYPE_INT

        if isinstance(expr, ArrayWith):
            arr_t = self.check_expr(expr.array, sym, allow_old=allow_old)
            if not arr_t.is_array():
                raise SemanticError(f"'.with' requires an array, got {arr_t}", expr.array.line, expr.array.col)
            idx_t = self.check_expr(expr.index, sym, allow_old=allow_old)
            val_t = self.check_expr(expr.value, sym, allow_old=allow_old)
            if idx_t != TYPE_INT or val_t != TYPE_INT:
                raise SemanticError("Array index and updated value must be int", getattr(expr, 'line', 1), getattr(expr, 'col', 1))
            expr.inferred_type = TYPE_INT_ARRAY
            return TYPE_INT_ARRAY

        if isinstance(expr, UnaryOp):
            if expr.op == "-" and isinstance(expr.operand, IntLit) and expr.operand.value == (1 << 31):
                expr.operand.inferred_type = TYPE_INT
                op_t = TYPE_INT
            else:
                op_t = self.check_expr(expr.operand, sym, allow_old=allow_old)
            if expr.op == "-":
                if op_t != TYPE_INT:
                    raise SemanticError(f"Unary '-' requires int, got {op_t}", getattr(expr, 'line', 1), getattr(expr, 'col', 1))
                expr.inferred_type = TYPE_INT
                return TYPE_INT
            if expr.op == "!":
                if op_t != TYPE_BOOL:
                    raise SemanticError(f"Unary '!' requires bool, got {op_t}", getattr(expr, 'line', 1), getattr(expr, 'col', 1))
                expr.inferred_type = TYPE_BOOL
                return TYPE_BOOL
            raise SemanticError(f"Unknown unary operator '{expr.op}'", getattr(expr, 'line', 1), getattr(expr, 'col', 1))

        if isinstance(expr, BinOp):
            lt = self.check_expr(expr.left, sym, allow_old=allow_old)
            rt = self.check_expr(expr.right, sym, allow_old=allow_old)
            if expr.op in ("+", "-", "*", "/", "%"):
                if lt != TYPE_INT or rt != TYPE_INT:
                    raise SemanticError(f"Operator '{expr.op}' requires (int, int), got ({lt}, {rt})", getattr(expr, 'line', 1), getattr(expr, 'col', 1))
                expr.inferred_type = TYPE_INT
                return TYPE_INT
            if expr.op in ("<", "<=", ">", ">="):
                if lt != TYPE_INT or rt != TYPE_INT:
                    raise SemanticError(f"Relational '{expr.op}' requires (int, int), got ({lt}, {rt})", getattr(expr, 'line', 1), getattr(expr, 'col', 1))
                expr.inferred_type = TYPE_BOOL
                return TYPE_BOOL
            if expr.op in ("==", "!="):
                if lt != rt:
                    raise SemanticError(f"Equality '{expr.op}' requires matching types, got ({lt}, {rt})", getattr(expr, 'line', 1), getattr(expr, 'col', 1))
                expr.inferred_type = TYPE_BOOL
                return TYPE_BOOL
            if expr.op in ("&&", "||", "->", "<->"):
                if lt != TYPE_BOOL or rt != TYPE_BOOL:
                    raise SemanticError(f"Logical '{expr.op}' requires (bool, bool), got ({lt}, {rt})", getattr(expr, 'line', 1), getattr(expr, 'col', 1))
                expr.inferred_type = TYPE_BOOL
                return TYPE_BOOL
            raise SemanticError(f"Unknown binary operator '{expr.op}'", getattr(expr, 'line', 1), getattr(expr, 'col', 1))

        if isinstance(expr, CallExpr):
            if expr.callee == "length":
                if len(expr.args) != 1:
                    raise SemanticError(f"Function 'length' expects 1 argument, got {len(expr.args)}", expr.line, expr.col)
                arr_t = self.check_expr(expr.args[0], sym, allow_old=allow_old)
                if not arr_t.is_array():
                    raise SemanticError(f"Function 'length' requires an array, got {arr_t}", expr.args[0].line, expr.args[0].col)
                expr.inferred_type = TYPE_INT
                return TYPE_INT
            if expr.callee not in self.functions:
                raise SemanticError(f"Unknown function '{expr.callee}'", getattr(expr, 'line', 1), getattr(expr, 'col', 1))
            sig = self.functions[expr.callee]
            self._check_call_args(expr, sig, sym)
            if not sig.return_types:
                raise SemanticError(f"Function '{expr.callee}' returns void and cannot be used in expression", getattr(expr, 'line', 1), getattr(expr, 'col', 1))
            if len(sig.return_types) != 1:
                raise SemanticError(
                    f"Function '{expr.callee}' returns {len(sig.return_types)} values and cannot be used in expression",
                    getattr(expr, 'line', 1),
                    getattr(expr, 'col', 1),
                )
            expr.inferred_type = sig.return_types[0]
            return sig.return_types[0]

        if isinstance(expr, QuantifierExpr):
            sub_sym = FunctionSymbolTable(
                func_name=sym.func_name,
                params=dict(sym.params),
                locals={**sym.locals, expr.var_name: _normalize_type(expr.var_type, expr.line, expr.col)},
                return_types=list(sym.return_types),
            )
            body_t = self.check_expr(expr.body, sub_sym, allow_old=allow_old)
            if body_t != TYPE_BOOL:
                raise SemanticError(f"Quantifier body must be bool, got {body_t}", expr.body.line, expr.body.col)
            expr.inferred_type = TYPE_BOOL
            return TYPE_BOOL

        raise SemanticError(f"Unsupported expression {type(expr).__name__}", getattr(expr, 'line', 1), getattr(expr, 'col', 1))
