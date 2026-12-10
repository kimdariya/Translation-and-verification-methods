"""
Bonus: Translation Validation (SMT-based equivalence checking of IR peephole optimizations).
Encodes a basic block before optimization and after optimization in SSA SMT-LIB2 form
and checks whether live output variables are identical for all inputs:
- UNSAT => optimization preserves semantics (sound)
- SAT   => optimization is buggy (Z3 produces a counterexample)
"""

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
from .ir import (
    IRInstr, IRCopy, IRBinOp, IRUnOp, Operand, VarOp, ConstOp, optimize_basic_block
)
from .vc_smt import run_z3


@dataclass
class TVResult:
    rule_name: str
    status: str
    smt2_script: str
    counterexample: Optional[str] = None


def _encode_block_ssa(instrs: List[IRInstr], prefix: str, initial_vars: List[str]) -> Tuple[List[str], Dict[str, str]]:
    decls: List[str] = []
    env: Dict[str, str] = {v: f"in_{v}" for v in initial_vars}
    step = 0

    def op_smt(op: Operand) -> str:
        if isinstance(op, ConstOp):
            return str(op.value) if op.value >= 0 else f"(- {-op.value})"
        if isinstance(op, VarOp):
            if op.name not in env:
                env[op.name] = f"in_{op.name}"
            return env[op.name]
        raise ValueError(f"Unsupported operand {op}")

    for ins in instrs:
        step += 1
        if isinstance(ins, IRCopy):
            rhs = op_smt(ins.src)
            ssa = f"{prefix}_{ins.dst}_{step}"
            decls.append(f"(define-const {ssa} Int {rhs})")
            env[ins.dst] = ssa
        elif isinstance(ins, IRUnOp):
            rhs = op_smt(ins.operand)
            ssa = f"{prefix}_{ins.dst}_{step}"
            expr = f"(- {rhs})" if ins.op == "-" else f"(ite (= {rhs} 0) 1 0)"
            decls.append(f"(define-const {ssa} Int {expr})")
            env[ins.dst] = ssa
        elif isinstance(ins, IRBinOp):
            l = op_smt(ins.left)
            r = op_smt(ins.right)
            ssa = f"{prefix}_{ins.dst}_{step}"
            op_map = {"+": "+", "-": "-", "*": "*", "/": "div", "%": "mod"}
            if ins.op in op_map:
                expr = f"({op_map[ins.op]} {l} {r})"
            else:
                cmp_map = {"==": "=", "!=": "distinct", "<": "<", "<=": "<=", ">": ">", ">=": ">="}
                expr = f"(ite ({cmp_map[ins.op]} {l} {r}) 1 0)"
            decls.append(f"(define-const {ssa} Int {expr})")
            env[ins.dst] = ssa

    return decls, env


def validate_block_transformation(
    rule_name: str,
    before: List[IRInstr],
    after: List[IRInstr],
    live_outs: List[str],
) -> TVResult:
    all_vars = set(live_outs)
    for ins in before + after:
        all_vars.update(ins.uses())
        all_vars.update(ins.defs())
    input_vars = sorted(v for v in all_vars if not v.startswith("$t"))

    before_decls, before_env = _encode_block_ssa(before, "orig", input_vars)
    after_decls, after_env = _encode_block_ssa(after, "opt", input_vars)

    lines = [
        f"; Translation Validation: {rule_name}",
        "(set-logic QF_NIA)",
    ]
    for v in input_vars:
        lines.append(f"(declare-const in_{v} Int)")
    lines.extend(before_decls)
    lines.extend(after_decls)

    diffs = []
    for out_v in live_outs:
        orig_sym = before_env.get(out_v, f"in_{out_v}")
        opt_sym = after_env.get(out_v, f"in_{out_v}")
        diffs.append(f"(distinct {orig_sym} {opt_sym})")

    lines.append(f"(assert (or {' '.join(diffs)}))")
    lines.append("(check-sat)")
    lines.append("(get-model)")
    smt2 = "\n".join(lines)

    status, model = run_z3(smt2)
    return TVResult(rule_name=rule_name, status=status, smt2_script=smt2, counterexample=model)


def run_demo_validations() -> List[TVResult]:
    results = []

    b1 = [
        IRBinOp("$t1", "+", VarOp("x"), ConstOp(0)),
        IRBinOp("$t2", "*", VarOp("$t1"), ConstOp(1)),
        IRCopy("res", VarOp("$t2")),
    ]
    a1 = optimize_basic_block(b1)
    results.append(validate_block_transformation("Valid peephole: (x + 0) * 1 => x", b1, a1, ["res"]))

    b2 = [
        IRBinOp("$t1", "+", VarOp("a"), VarOp("b")),
        IRBinOp("$t2", "+", ConstOp(2), ConstOp(3)),
        IRBinOp("$t3", "+", VarOp("a"), VarOp("b")),
        IRBinOp("$t4", "+", VarOp("$t1"), VarOp("$t3")),
        IRBinOp("res", "+", VarOp("$t4"), VarOp("$t2")),
    ]
    a2 = optimize_basic_block(b2)
    results.append(validate_block_transformation("Valid CSE + ConstFold", b2, a2, ["res"]))

    b3 = [IRBinOp("res", "-", VarOp("x"), VarOp("x"))]
    a3_buggy = [IRCopy("res", ConstOp(1))]
    results.append(validate_block_transformation("Buggy rule: x - x => 1 (expected SAT counterexample)", b3, a3_buggy, ["res"]))

    return results
