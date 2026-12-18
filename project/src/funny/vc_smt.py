"""
Bonus: Verification Condition (VC) Generator via Weakest Precondition (wp) Calculus + SMT-LIB2 / Z3.
Supports:
- requires, ensures (including old(x)), invariant, assert, assume
- Types: int, bool, int[] / array<int> (modeled via SMT Array Int Int + length function)
- Emits standalone .smt2 files and invokes Z3 (via z3-solver Python API or `z3` CLI binary).
"""

import shutil
import subprocess
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
from .ast_nodes import (
    FunnyType, TYPE_INT, TYPE_BOOL, TYPE_INT_ARRAY,
    Expr, IntLit, BoolLit, VarExpr, OldExpr, ArrayLit, ArrayAlloc,
    ArrayLength, ArrayIndex, ArrayWith, UnaryOp, BinOp, CallExpr, QuantifierExpr,
    Stmt, AssignStmt, IfStmt, WhileStmt, ReturnStmt, AssertStmt,
    FunctionDef
)
from .sema import FunctionSymbolTable


@dataclass
class VCResult:
    function_name: str
    status: str  # 'unsat' (verified), 'sat' (counterexample), 'unknown', 'z3_missing'
    smt2_script: str
    model: Optional[str] = None
    reason: Optional[str] = None


class UnsupportedVerificationError(Exception):
    pass


def has_verification_annotations(fn: FunctionDef) -> bool:
    if fn.requires or fn.ensures:
        return True

    def contains_annotation(stmts: List[Stmt]) -> bool:
        for stmt in stmts:
            if isinstance(stmt, AssertStmt):
                return True
            if isinstance(stmt, IfStmt) and (
                contains_annotation(stmt.then_body) or contains_annotation(stmt.else_body)
            ):
                return True
            if isinstance(stmt, WhileStmt) and (
                stmt.invariants or contains_annotation(stmt.body)
            ):
                return True
        return False

    return contains_annotation(fn.body)


_BV32 = "(_ BitVec 32)"
_ARRAY_SORT = f"(Array {_BV32} {_BV32})"


def _bv32(value: int) -> str:
    return f"(_ bv{value % (1 << 32)} 32)"


def _smt_sort(t: FunnyType) -> str:
    if t == TYPE_INT:
        return _BV32
    if t == TYPE_BOOL:
        return "Bool"
    if t.is_array():
        return _ARRAY_SORT
    raise ValueError(f"Unsupported SMT sort for {t}")


class WPVerifier:
    def __init__(self):
        self.fresh_id = 0

    def fresh(self, prefix: str = "v") -> str:
        self.fresh_id += 1
        return f"{prefix}_{self.fresh_id}"

    def expr_to_smt(
        self,
        expr: Expr,
        env: Dict[str, str],
        old_env: Dict[str, str],
        extra_decls: Optional[List[str]] = None,
    ) -> str:
        if isinstance(expr, IntLit):
            return _bv32(expr.value)
        if isinstance(expr, BoolLit):
            return "true" if expr.value else "false"
        if isinstance(expr, VarExpr):
            return env.get(expr.name, expr.name)
        if isinstance(expr, OldExpr):
            return self.expr_to_smt(expr.expr, old_env, old_env, extra_decls)
        if isinstance(expr, ArrayLit):
            arr_sym = self.fresh("arr_lit")
            if extra_decls is not None:
                extra_decls.append(f"(declare-const {arr_sym} {_ARRAY_SORT})")
                for idx, el in enumerate(expr.elements):
                    el_smt = self.expr_to_smt(el, env, old_env, extra_decls)
                    extra_decls.append(f"(assert (= (select {arr_sym} {_bv32(idx)}) {el_smt}))")
                extra_decls.append(f"(assert (= (arr_len {arr_sym}) {_bv32(len(expr.elements))}))")
            return arr_sym
        if isinstance(expr, ArrayAlloc):
            arr_sym = self.fresh("arr_alloc")
            if extra_decls is not None:
                sz_smt = self.expr_to_smt(expr.size, env, old_env, extra_decls)
                extra_decls.append(f"(declare-const {arr_sym} {_ARRAY_SORT})")
                extra_decls.append(f"(assert (= (arr_len {arr_sym}) {sz_smt}))")
            return arr_sym
        if isinstance(expr, ArrayLength):
            arr = self.expr_to_smt(expr.array, env, old_env, extra_decls)
            return f"(arr_len {arr})"
        if isinstance(expr, ArrayIndex):
            arr = self.expr_to_smt(expr.array, env, old_env, extra_decls)
            idx = self.expr_to_smt(expr.index, env, old_env, extra_decls)
            return f"(select {arr} {idx})"
        if isinstance(expr, ArrayWith):
            arr = self.expr_to_smt(expr.array, env, old_env, extra_decls)
            idx = self.expr_to_smt(expr.index, env, old_env, extra_decls)
            val = self.expr_to_smt(expr.value, env, old_env, extra_decls)
            return f"(store {arr} {idx} {val})"
        if isinstance(expr, UnaryOp):
            inner = self.expr_to_smt(expr.operand, env, old_env, extra_decls)
            if expr.op == "-":
                return f"(bvneg {inner})"
            if expr.op == "!":
                return f"(not {inner})"
        if isinstance(expr, BinOp):
            l = self.expr_to_smt(expr.left, env, old_env, extra_decls)
            r = self.expr_to_smt(expr.right, env, old_env, extra_decls)
            op_map = {
                "+": "bvadd", "-": "bvsub", "*": "bvmul", "/": "bvsdiv", "%": "bvsrem",
                "==": "=", "!=": "distinct", "<": "bvslt", "<=": "bvsle",
                ">": "bvsgt", ">=": "bvsge", "&&": "and", "||": "or",
                "->": "=>", "<->": "=",
            }
            if expr.op not in op_map:
                raise UnsupportedVerificationError(f"Unsupported expression operator: {expr.op}")
            return f"({op_map[expr.op]} {l} {r})"
        if isinstance(expr, CallExpr):
            if expr.callee == "length":
                if len(expr.args) != 1:
                    raise UnsupportedVerificationError("length() expects exactly one array argument")
                array = self.expr_to_smt(expr.args[0], env, old_env, extra_decls)
                return f"(arr_len {array})"
            # Calls without a verified summary are modeled as arbitrary results.
            call_sym = self.fresh(f"call_{expr.callee}")
            ret_sort = _smt_sort(expr.inferred_type or TYPE_INT)
            if extra_decls is not None:
                extra_decls.append(f"(declare-const {call_sym} {ret_sort})")
            return call_sym
        if isinstance(expr, QuantifierExpr):
            q = "forall" if expr.kind == "forall" else "exists"
            s = _smt_sort(expr.var_type)
            sub_env = dict(env)
            sub_env[expr.var_name] = expr.var_name
            body = self.expr_to_smt(expr.body, sub_env, old_env, extra_decls)
            return f"({q} (({expr.var_name} {s})) {body})"
        raise UnsupportedVerificationError(f"Unsupported expression: {type(expr).__name__}")

    def wp_stmts(
        self,
        stmts: List[Stmt],
        post: str,
        env: Dict[str, str],
        old_env: Dict[str, str],
        fn: FunctionDef,
        sym: FunctionSymbolTable,
        side_vcs: List[str],
        extra_decls: List[str],
    ) -> str:
        cur_post = post
        for stmt in reversed(stmts):
            cur_post = self.wp_stmt(stmt, cur_post, env, old_env, fn, sym, side_vcs, extra_decls)
        return cur_post

    def wp_stmt(
        self,
        stmt: Stmt,
        post: str,
        env: Dict[str, str],
        old_env: Dict[str, str],
        fn: FunctionDef,
        sym: FunctionSymbolTable,
        side_vcs: List[str],
        extra_decls: List[str],
    ) -> str:
        if isinstance(stmt, AssignStmt):
            bindings = []
            for target, val in zip(stmt.targets, stmt.values):
                old_sym = env.get(target, target)
                rhs_smt = self.expr_to_smt(val, env, old_env, extra_decls)
                bindings.append(f"({old_sym} {rhs_smt})")
            if not bindings:
                return post
            return f"(let ({' '.join(bindings)}) {post})"

        if isinstance(stmt, AssertStmt):
            cond_smt = self.expr_to_smt(stmt.cond, env, old_env, extra_decls)
            if stmt.kind == "assert":
                return f"(and {cond_smt} {post})"
            return f"(=> {cond_smt} {post})"

        if isinstance(stmt, IfStmt):
            cond_smt = self.expr_to_smt(stmt.cond, env, old_env, extra_decls)
            wp_then = self.wp_stmts(stmt.then_body, post, dict(env), old_env, fn, sym, side_vcs, extra_decls)
            wp_else = self.wp_stmts(stmt.else_body, post, dict(env), old_env, fn, sym, side_vcs, extra_decls) if stmt.else_body else post
            return f"(and (=> {cond_smt} {wp_then}) (=> (not {cond_smt}) {wp_else}))"

        if isinstance(stmt, WhileStmt):
            if not stmt.invariants:
                raise UnsupportedVerificationError(
                    f"Loop in function '{fn.name}' has no invariant; refusing to claim a proof"
                )

            inv_conj = "(and " + " ".join(self.expr_to_smt(i, env, old_env, extra_decls) for i in stmt.invariants) + ")"
            cond_smt = self.expr_to_smt(stmt.cond, env, old_env, extra_decls)
            wp_body_inv = self.wp_stmts(stmt.body, inv_conj, dict(env), old_env, fn, sym, side_vcs, extra_decls)

            mod_vars = self._collect_assigned_vars(stmt.body)
            var_types_map = {**sym.params, **sym.locals}
            if mod_vars:
                q_vars = " ".join(
                    f"({v} {_smt_sort(var_types_map.get(v, TYPE_INT))})"
                    for v in sorted(mod_vars)
                )
                side_vcs.append(f"(forall ({q_vars}) (=> (and {inv_conj} {cond_smt}) {wp_body_inv}))")
                side_vcs.append(f"(forall ({q_vars}) (=> (and {inv_conj} (not {cond_smt})) {post}))")
            else:
                side_vcs.append(f"(=> (and {inv_conj} {cond_smt}) {wp_body_inv})")
                side_vcs.append(f"(=> (and {inv_conj} (not {cond_smt})) {post})")
            return inv_conj

        if isinstance(stmt, ReturnStmt):
            if not fn.ensures:
                return "true"
            ens_conj = "(and " + " ".join(self.expr_to_smt(e, env, old_env, extra_decls) for e in fn.ensures) + ")"
            res = ens_conj
            for r_spec, r_val in reversed(list(zip(fn.returns, stmt.values))):
                if r_spec.name:
                    val_smt = self.expr_to_smt(r_val, env, old_env, extra_decls)
                    res = f"(let (({r_spec.name} {val_smt})) {res})"
            return res

        return post

    def _collect_assigned_vars(self, stmts: List[Stmt]) -> set:
        assigned = set()
        for s in stmts:
            if isinstance(s, AssignStmt):
                assigned.update(s.targets)
            elif isinstance(s, IfStmt):
                assigned.update(self._collect_assigned_vars(s.then_body))
                assigned.update(self._collect_assigned_vars(s.else_body))
            elif isinstance(s, WhileStmt):
                assigned.update(self._collect_assigned_vars(s.body))
        return assigned

    def verify_function(self, fn: FunctionDef, sym: FunctionSymbolTable) -> VCResult:
        try:
            return self._verify_function(fn, sym)
        except UnsupportedVerificationError as exc:
            return self._unsupported_result(fn, str(exc))
        except ValueError as exc:
            return self._unsupported_result(fn, str(exc))

    def _verify_function(self, fn: FunctionDef, sym: FunctionSymbolTable) -> VCResult:
        env = {name: name for name in list(sym.params.keys()) + list(sym.locals.keys())}
        old_env = {name: f"old_{name}" for name in sym.params}
        extra_decls: List[str] = []

        post = "true"
        if fn.ensures:
            post = "(and " + " ".join(self.expr_to_smt(e, env, old_env, extra_decls) for e in fn.ensures) + ")"

        side_vcs: List[str] = []
        wp_body = self.wp_stmts(fn.body, post, env, old_env, fn, sym, side_vcs, extra_decls)

        req_conj = "true"
        if fn.requires:
            req_conj = "(and " + " ".join(self.expr_to_smt(r, env, old_env, extra_decls) for r in fn.requires) + ")"

        old_eqs = [f"(= old_{p} {p})" for p in sym.params]
        all_obligations = [wp_body] + side_vcs
        vc_formula = f"(=> (and {req_conj} {' '.join(old_eqs) if old_eqs else 'true'}) (and {' '.join(all_obligations)}))"

        lines = [
            f"; Verification Condition (WP) for function '{fn.name}'",
            "(set-logic ALL)",
            f"(declare-fun arr_len ({_ARRAY_SORT}) {_BV32})",
            f"(assert (forall ((a {_ARRAY_SORT}) (i {_BV32}) (v {_BV32})) "
            "(= (arr_len (store a i v)) (arr_len a))))",
        ]
        for p_name, p_typ in sym.params.items():
            lines.append(f"(declare-const {p_name} {_smt_sort(p_typ)})")
            lines.append(f"(declare-const old_{p_name} {_smt_sort(p_typ)})")
        for l_name, l_typ in sym.locals.items():
            if l_name not in sym.params:
                lines.append(f"(declare-const {l_name} {_smt_sort(l_typ)})")

        lines.extend(extra_decls)
        lines.append(f"(assert (not {vc_formula}))")
        lines.append("(check-sat)")
        smt_script = "\n".join(lines)

        status, output = run_z3(smt_script)
        return VCResult(
            function_name=fn.name,
            status=status,
            smt2_script=smt_script,
            model=output if status == "sat" else None,
            reason=output if status == "unknown" else None,
        )

    def _unsupported_result(self, fn: FunctionDef, reason: str) -> VCResult:
        return VCResult(
            function_name=fn.name,
            status="unknown",
            smt2_script=f"; Verification skipped: {reason}",
            reason=reason,
        )


def run_z3(smt2_script: str) -> Tuple[str, Optional[str]]:
    try:
        import z3
    except ImportError:
        z3 = None

    if z3 is not None:
        try:
            solver = z3.Solver()
            clean_lines = [l for l in smt2_script.splitlines() if l.strip() not in ("(check-sat)", "(get-model)")]
            solver.from_string("\n".join(clean_lines))
            res = solver.check()
            if res == z3.unsat:
                return "unsat", None
            if res == z3.sat:
                return "sat", str(solver.model())
            return "unknown", str(solver.reason_unknown())
        except z3.Z3Exception as exc:
            return "unknown", f"Z3 error: {exc}"

    z3_bin = shutil.which("z3")
    if z3_bin:
        query_script = "\n".join(
            line for line in smt2_script.splitlines() if line.strip() != "(get-model)"
        )
        proc = subprocess.run([z3_bin, "-in"], input=query_script, text=True, capture_output=True)
        out_lines = [l.strip() for l in proc.stdout.splitlines() if l.strip()]
        if out_lines:
            first = out_lines[0]
            if first == "unsat":
                return "unsat", None
            if first == "sat":
                model_proc = subprocess.run(
                    [z3_bin, "-in"],
                    input=f"{query_script}\n(get-model)\n",
                    text=True,
                    capture_output=True,
                )
                model_lines = [line.strip() for line in model_proc.stdout.splitlines() if line.strip()]
                return "sat", "\n".join(model_lines[1:]) if len(model_lines) > 1 else None
        return "unknown", proc.stderr or "Z3 did not return sat/unsat"

    return "z3_missing", None
