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
    reason: Optional[str] = None


class UnsupportedTransformationError(Exception):
    pass


def _bv32(value: int) -> str:
    return f"(_ bv{value % (1 << 32)} 32)"


def _encode_block_ssa(instrs: List[IRInstr], prefix: str, initial_vars: List[str]) -> Tuple[List[str], Dict[str, str]]:
    decls: List[str] = []
    env: Dict[str, str] = {v: f"in_{v}" for v in initial_vars}
    step = 0

    def op_smt(op: Operand) -> str:
        if isinstance(op, ConstOp):
            return _bv32(op.value)
        if isinstance(op, VarOp):
            if op.name not in env:
                if op.name.startswith("$t"):
                    raise UnsupportedTransformationError(f"Temporary {op.name} is used before definition")
                env[op.name] = f"in_{op.name}"
            return env[op.name]
        raise ValueError(f"Unsupported operand {op}")

    for ins in instrs:
        step += 1
        if isinstance(ins, IRCopy):
            rhs = op_smt(ins.src)
            ssa = f"{prefix}_{ins.dst}_{step}"
            decls.append(f"(define-const {ssa} (_ BitVec 32) {rhs})")
            env[ins.dst] = ssa
        elif isinstance(ins, IRUnOp):
            rhs = op_smt(ins.operand)
            ssa = f"{prefix}_{ins.dst}_{step}"
            if ins.op == "-":
                expr = f"(bvneg {rhs})"
            elif ins.op == "!":
                expr = f"(ite (= {rhs} {_bv32(0)}) {_bv32(1)} {_bv32(0)})"
            else:
                raise UnsupportedTransformationError(f"Unsupported unary operator: {ins.op}")
            decls.append(f"(define-const {ssa} (_ BitVec 32) {expr})")
            env[ins.dst] = ssa
        elif isinstance(ins, IRBinOp):
            l = op_smt(ins.left)
            r = op_smt(ins.right)
            ssa = f"{prefix}_{ins.dst}_{step}"
            op_map = {"+": "bvadd", "-": "bvsub", "*": "bvmul"}
            if ins.op in op_map:
                expr = f"({op_map[ins.op]} {l} {r})"
            elif ins.op in ("/", "%"):
                raise UnsupportedTransformationError(
                    "Division and remainder are excluded until exceptional JVM outcomes are modeled"
                )
            else:
                cmp_map = {
                    "==": "=", "!=": "distinct", "<": "bvslt", "<=": "bvsle",
                    ">": "bvsgt", ">=": "bvsge",
                }
                if ins.op not in cmp_map:
                    raise UnsupportedTransformationError(f"Unsupported binary operator: {ins.op}")
                expr = f"(ite ({cmp_map[ins.op]} {l} {r}) {_bv32(1)} {_bv32(0)})"
            decls.append(f"(define-const {ssa} (_ BitVec 32) {expr})")
            env[ins.dst] = ssa
        else:
            raise UnsupportedTransformationError(f"Unsupported instruction: {type(ins).__name__}")

    return decls, env


def validate_block_transformation(
    rule_name: str,
    before: List[IRInstr],
    after: List[IRInstr],
    live_outs: List[str],
) -> TVResult:
    if not live_outs:
        reason = "At least one live-out value is required"
        return TVResult(rule_name, "unsupported", f"; Translation validation skipped: {reason}", reason=reason)

    def initial_uses(instrs: List[IRInstr]) -> set:
        defined = set()
        used_before_definition = set()
        for ins in instrs:
            used_before_definition.update(name for name in ins.uses() if name not in defined)
            defined.update(ins.defs())
        return {name for name in used_before_definition if not name.startswith("$t")}

    input_vars = sorted(
        initial_uses(before)
        | initial_uses(after)
        | set(live_outs)
    )

    try:
        before_decls, before_env = _encode_block_ssa(before, "orig", input_vars)
        after_decls, after_env = _encode_block_ssa(after, "opt", input_vars)
    except (UnsupportedTransformationError, ValueError) as exc:
        reason = str(exc)
        return TVResult(rule_name, "unsupported", f"; Translation validation skipped: {reason}", reason=reason)

    lines = [
        f"; Translation Validation: {rule_name}",
        "(set-logic QF_BV)",
    ]
    for v in input_vars:
        lines.append(f"(declare-const in_{v} (_ BitVec 32))")
    lines.extend(before_decls)
    lines.extend(after_decls)

    diffs = []
    for out_v in live_outs:
        orig_sym = before_env.get(out_v, f"in_{out_v}")
        opt_sym = after_env.get(out_v, f"in_{out_v}")
        diffs.append(f"(distinct {orig_sym} {opt_sym})")

    lines.append(f"(assert (or {' '.join(diffs)}))")
    lines.append("(check-sat)")
    smt2 = "\n".join(lines)

    status, output = run_z3(smt2)
    return TVResult(
        rule_name=rule_name,
        status=status,
        smt2_script=smt2,
        counterexample=output if status == "sat" else None,
        reason=output if status == "unknown" else None,
    )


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
