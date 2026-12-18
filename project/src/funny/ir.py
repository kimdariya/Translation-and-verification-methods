"""
Three-Address Code (TAC) Intermediate Representation, CFG Construction, and Optimizer (Checkpoint T1 - HW4 Base).
Follows the 8-instruction contract from HW4:
1. Copy:        x = y / x = const
2. BinOp:       x = y op z
3. UnOp:        x = op y
4. CondJump:    if x relop y goto L  (or if x == 0 goto L)
5. Jump:        goto L
6. Label:       L:
7. Call:        res_tuple = call f(arg1, arg2, ...)
8. Return:      return v1, v2, ...
Plus Array ops (mapped cleanly to ImmutableIntArray):
   ArrayLit:    x = [e1, e2, ...]
   ArrayAlloc:  x = alloc(n)
   ArrayLen:    x = len(a)
   ArrayGet:    x = a[i]
   ArrayWith:   x = a.with(i, v)
   RuntimeCheck: assert cond (when --runtime-asserts is enabled)
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
from .ast_nodes import (
    FunnyType, TYPE_INT, TYPE_BOOL, TYPE_INT_ARRAY,
    Expr, IntLit, BoolLit, VarExpr, ArrayLit, ArrayAlloc,
    ArrayLength, ArrayIndex, ArrayWith, UnaryOp, BinOp, CallExpr, QuantifierExpr,
    Stmt, AssignStmt, IfStmt, WhileStmt, ReturnStmt, AssertStmt, ExprStmt,
    FunctionDef, Module
)
from .sema import FunctionSymbolTable, FunctionSignature


@dataclass(frozen=True)
class Operand:
    pass


@dataclass(frozen=True)
class VarOp(Operand):
    name: str

    def __str__(self) -> str:
        return self.name


@dataclass(frozen=True)
class ConstOp(Operand):
    value: int  # int or bool (0/1)
    is_bool: bool = False

    def __str__(self) -> str:
        if self.is_bool:
            return "true" if self.value else "false"
        return str(self.value)


# --- IR Instructions ---
@dataclass
class IRInstr:
    def defs(self) -> Set[str]:
        return set()

    def uses(self) -> Set[str]:
        return set()


@dataclass
class IRLabel(IRInstr):
    name: str

    def __str__(self) -> str:
        return f"{self.name}:"


@dataclass
class IRCopy(IRInstr):
    dst: str
    src: Operand

    def defs(self) -> Set[str]:
        return {self.dst}

    def uses(self) -> Set[str]:
        return {self.src.name} if isinstance(self.src, VarOp) else set()

    def __str__(self) -> str:
        return f"  {self.dst} = {self.src}"


@dataclass
class IRBinOp(IRInstr):
    dst: str
    op: str
    left: Operand
    right: Operand

    def defs(self) -> Set[str]:
        return {self.dst}

    def uses(self) -> Set[str]:
        u = set()
        if isinstance(self.left, VarOp):
            u.add(self.left.name)
        if isinstance(self.right, VarOp):
            u.add(self.right.name)
        return u

    def __str__(self) -> str:
        return f"  {self.dst} = {self.left} {self.op} {self.right}"


@dataclass
class IRUnOp(IRInstr):
    dst: str
    op: str
    operand: Operand

    def defs(self) -> Set[str]:
        return {self.dst}

    def uses(self) -> Set[str]:
        return {self.operand.name} if isinstance(self.operand, VarOp) else set()

    def __str__(self) -> str:
        return f"  {self.dst} = {self.op}{self.operand}"


@dataclass
class IRJump(IRInstr):
    target: str

    def __str__(self) -> str:
        return f"  goto {self.target}"


@dataclass
class IRCondJump(IRInstr):
    op: str  # '==', '!=', '<', '<=', '>', '>='
    left: Operand
    right: Operand
    target: str

    def uses(self) -> Set[str]:
        u = set()
        if isinstance(self.left, VarOp):
            u.add(self.left.name)
        if isinstance(self.right, VarOp):
            u.add(self.right.name)
        return u

    def __str__(self) -> str:
        return f"  if {self.left} {self.op} {self.right} goto {self.target}"


@dataclass
class IRCall(IRInstr):
    dsts: List[str]
    callee: str
    args: List[Operand]
    return_types: List[FunnyType]

    def defs(self) -> Set[str]:
        return set(self.dsts)

    def uses(self) -> Set[str]:
        return {a.name for a in self.args if isinstance(a, VarOp)}

    def __str__(self) -> str:
        lhs = f"{', '.join(self.dsts)} = " if self.dsts else ""
        return f"  {lhs}call {self.callee}({', '.join(str(a) for a in self.args)})"


@dataclass
class IRReturn(IRInstr):
    values: List[Operand]

    def uses(self) -> Set[str]:
        return {v.name for v in self.values if isinstance(v, VarOp)}

    def __str__(self) -> str:
        return f"  return {', '.join(str(v) for v in self.values)}"


@dataclass
class IRArrayLit(IRInstr):
    dst: str
    elements: List[Operand]

    def defs(self) -> Set[str]:
        return {self.dst}

    def uses(self) -> Set[str]:
        return {e.name for e in self.elements if isinstance(e, VarOp)}

    def __str__(self) -> str:
        return f"  {self.dst} = [{', '.join(str(e) for e in self.elements)}]"


@dataclass
class IRArrayAlloc(IRInstr):
    dst: str
    size: Operand

    def defs(self) -> Set[str]:
        return {self.dst}

    def uses(self) -> Set[str]:
        return {self.size.name} if isinstance(self.size, VarOp) else set()

    def __str__(self) -> str:
        return f"  {self.dst} = alloc({self.size})"


@dataclass
class IRArrayLen(IRInstr):
    dst: str
    array: Operand

    def defs(self) -> Set[str]:
        return {self.dst}

    def uses(self) -> Set[str]:
        return {self.array.name} if isinstance(self.array, VarOp) else set()

    def __str__(self) -> str:
        return f"  {self.dst} = {self.array}.length"


@dataclass
class IRArrayGet(IRInstr):
    dst: str
    array: Operand
    index: Operand

    def defs(self) -> Set[str]:
        return {self.dst}

    def uses(self) -> Set[str]:
        u = set()
        if isinstance(self.array, VarOp):
            u.add(self.array.name)
        if isinstance(self.index, VarOp):
            u.add(self.index.name)
        return u

    def __str__(self) -> str:
        return f"  {self.dst} = {self.array}[{self.index}]"


@dataclass
class IRArrayWith(IRInstr):
    dst: str
    array: Operand
    index: Operand
    value: Operand

    def defs(self) -> Set[str]:
        return {self.dst}

    def uses(self) -> Set[str]:
        u = set()
        if isinstance(self.array, VarOp):
            u.add(self.array.name)
        if isinstance(self.index, VarOp):
            u.add(self.index.name)
        if isinstance(self.value, VarOp):
            u.add(self.value.name)
        return u

    def __str__(self) -> str:
        return f"  {self.dst} = {self.array}.with({self.index}, {self.value})"


@dataclass
class IRRuntimeAssert(IRInstr):
    cond: Operand
    message: str

    def uses(self) -> Set[str]:
        return {self.cond.name} if isinstance(self.cond, VarOp) else set()

    def __str__(self) -> str:
        return f"  runtime_assert {self.cond} ({self.message!r})"


@dataclass
class BasicBlock:
    block_id: str
    instrs: List[IRInstr] = field(default_factory=list)
    succs: List[str] = field(default_factory=list)
    preds: List[str] = field(default_factory=list)


@dataclass
class IRFunction:
    name: str
    params: List[Tuple[str, FunnyType]]
    return_types: List[FunnyType]
    var_types: Dict[str, FunnyType]
    instrs: List[IRInstr]
    blocks: List[BasicBlock] = field(default_factory=list)

    def format_ir(self) -> str:
        lines = [
            f"func {self.name}({', '.join(f'{n}: {t}' for n, t in self.params)}) -> "
            f"({', '.join(str(t) for t in self.return_types)}):"
        ]
        for ins in self.instrs:
            lines.append(str(ins))
        return "\n".join(lines)


class IRGenerator:
    def __init__(self, sigs: Dict[str, FunctionSignature], runtime_asserts: bool = False):
        self.sigs = sigs
        self.runtime_asserts = runtime_asserts
        self.temp_counter = 0
        self.label_counter = 0
        self.var_types: Dict[str, FunnyType] = {}

    def new_temp(self, typ: FunnyType) -> str:
        self.temp_counter += 1
        name = f"$t{self.temp_counter}"
        self.var_types[name] = typ
        return name

    def new_label(self, prefix: str = "L") -> str:
        self.label_counter += 1
        return f"{prefix}_{self.label_counter}"

    def lower_function(self, fn: FunctionDef, sym: FunctionSymbolTable) -> IRFunction:
        self.temp_counter = 0
        self.label_counter = 0
        self.var_types = {}
        for k, v in sym.params.items():
            self.var_types[k] = v
        for k, v in sym.locals.items():
            self.var_types[k] = v

        instrs: List[IRInstr] = []

        if self.runtime_asserts:
            for req in fn.requires:
                cond_op = self.lower_expr(req, instrs)
                instrs.append(IRRuntimeAssert(cond_op, f"Precondition failed in {fn.name}"))

        for s in fn.body:
            self.lower_stmt(s, fn, instrs)

        if fn.returns and (not instrs or not isinstance(instrs[-1], IRReturn)):
            if all(r.name is not None for r in fn.returns):
                ret_ops = [VarOp(r.name) for r in fn.returns]
                if self.runtime_asserts:
                    for ens in fn.ensures:
                        cond_op = self.lower_expr(ens, instrs)
                        instrs.append(IRRuntimeAssert(cond_op, f"Postcondition failed in {fn.name}"))
                instrs.append(IRReturn(ret_ops))
        elif not fn.returns and (not instrs or not isinstance(instrs[-1], IRReturn)):
            instrs.append(IRReturn([]))

        ir_fn = IRFunction(
            name=fn.name,
            params=[(p.name, p.typ) for p in fn.params],
            return_types=[r.typ for r in fn.returns],
            var_types=dict(self.var_types),
            instrs=instrs,
        )
        ir_fn.blocks = build_cfg(ir_fn.instrs)
        return ir_fn

    def lower_stmt(self, stmt: Stmt, fn: FunctionDef, instrs: List[IRInstr]):
        if isinstance(stmt, AssignStmt):
            if len(stmt.values) == 1 and isinstance(stmt.values[0], CallExpr) and stmt.values[0].callee != "length" and len(stmt.targets) > 1:
                call = stmt.values[0]
                sig = self.sigs[call.callee]
                arg_ops = [self.lower_expr(a, instrs) for a in call.args]
                instrs.append(IRCall(list(stmt.targets), call.callee, arg_ops, sig.return_types))
                return

            rhs_ops = [self.lower_expr(v, instrs) for v in stmt.values]
            if len(stmt.targets) > 1:
                tmps = []
                for op, val_node in zip(rhs_ops, stmt.values):
                    t = self.new_temp(val_node.inferred_type or TYPE_INT)
                    instrs.append(IRCopy(t, op))
                    tmps.append(VarOp(t))
                for target, tmp_op in zip(stmt.targets, tmps):
                    instrs.append(IRCopy(target, tmp_op))
            else:
                instrs.append(IRCopy(stmt.targets[0], rhs_ops[0]))
            return

        if isinstance(stmt, IfStmt):
            else_lbl = self.new_label("L_else")
            end_lbl = self.new_label("L_endif")
            cond_op = self.lower_expr(stmt.cond, instrs)
            instrs.append(IRCondJump("==", cond_op, ConstOp(0, is_bool=True), else_lbl if stmt.else_body else end_lbl))
            for s in stmt.then_body:
                self.lower_stmt(s, fn, instrs)
            if stmt.else_body:
                instrs.append(IRJump(end_lbl))
                instrs.append(IRLabel(else_lbl))
                for s in stmt.else_body:
                    self.lower_stmt(s, fn, instrs)
            instrs.append(IRLabel(end_lbl))
            return

        if isinstance(stmt, WhileStmt):
            head_lbl = self.new_label("L_while_head")
            exit_lbl = self.new_label("L_while_exit")
            instrs.append(IRLabel(head_lbl))
            if self.runtime_asserts:
                for inv in stmt.invariants:
                    inv_op = self.lower_expr(inv, instrs)
                    instrs.append(IRRuntimeAssert(inv_op, f"Loop invariant failed in {fn.name}"))
            cond_op = self.lower_expr(stmt.cond, instrs)
            instrs.append(IRCondJump("==", cond_op, ConstOp(0, is_bool=True), exit_lbl))
            for s in stmt.body:
                self.lower_stmt(s, fn, instrs)
            instrs.append(IRJump(head_lbl))
            instrs.append(IRLabel(exit_lbl))
            return

        if isinstance(stmt, ReturnStmt):
            if len(stmt.values) == 1 and isinstance(stmt.values[0], CallExpr) and stmt.values[0].callee != "length" and len(fn.returns) > 1:
                call = stmt.values[0]
                sig = self.sigs[call.callee]
                arg_ops = [self.lower_expr(a, instrs) for a in call.args]
                tmps = [self.new_temp(rt) for rt in sig.return_types]
                instrs.append(IRCall(tmps, call.callee, arg_ops, sig.return_types))
                ret_ops: List[Operand] = [VarOp(t) for t in tmps]
            else:
                ret_ops = [self.lower_expr(v, instrs) for v in stmt.values]

            if self.runtime_asserts and fn.ensures:
                for r_spec, r_op in zip(fn.returns, ret_ops):
                    if r_spec.name:
                        instrs.append(IRCopy(r_spec.name, r_op))
                for ens in fn.ensures:
                    cond_op = self.lower_expr(ens, instrs)
                    instrs.append(IRRuntimeAssert(cond_op, f"Postcondition failed in {fn.name}"))

            instrs.append(IRReturn(ret_ops))
            return

        if isinstance(stmt, AssertStmt):
            if self.runtime_asserts:
                cond_op = self.lower_expr(stmt.cond, instrs)
                instrs.append(IRRuntimeAssert(cond_op, f"{stmt.kind} failed at line {stmt.line}"))
            return

        if isinstance(stmt, ExprStmt):
            self.lower_expr(stmt.expr, instrs)
            return

    def lower_expr(self, expr: Expr, instrs: List[IRInstr]) -> Operand:
        if isinstance(expr, IntLit):
            return ConstOp(expr.value, is_bool=False)
        if isinstance(expr, BoolLit):
            return ConstOp(1 if expr.value else 0, is_bool=True)
        if isinstance(expr, VarExpr):
            return VarOp(expr.name)

        if isinstance(expr, ArrayLit):
            elem_ops = [self.lower_expr(e, instrs) for e in expr.elements]
            t = self.new_temp(TYPE_INT_ARRAY)
            instrs.append(IRArrayLit(t, elem_ops))
            return VarOp(t)

        if isinstance(expr, ArrayAlloc):
            sz_op = self.lower_expr(expr.size, instrs)
            t = self.new_temp(TYPE_INT_ARRAY)
            instrs.append(IRArrayAlloc(t, sz_op))
            return VarOp(t)

        if isinstance(expr, ArrayLength):
            arr_op = self.lower_expr(expr.array, instrs)
            t = self.new_temp(TYPE_INT)
            instrs.append(IRArrayLen(t, arr_op))
            return VarOp(t)

        if isinstance(expr, ArrayIndex):
            arr_op = self.lower_expr(expr.array, instrs)
            idx_op = self.lower_expr(expr.index, instrs)
            t = self.new_temp(TYPE_INT)
            instrs.append(IRArrayGet(t, arr_op, idx_op))
            return VarOp(t)

        if isinstance(expr, ArrayWith):
            arr_op = self.lower_expr(expr.array, instrs)
            idx_op = self.lower_expr(expr.index, instrs)
            val_op = self.lower_expr(expr.value, instrs)
            t = self.new_temp(TYPE_INT_ARRAY)
            instrs.append(IRArrayWith(t, arr_op, idx_op, val_op))
            return VarOp(t)

        if isinstance(expr, UnaryOp):
            opnd = self.lower_expr(expr.operand, instrs)
            t = self.new_temp(expr.inferred_type or TYPE_INT)
            instrs.append(IRUnOp(t, expr.op, opnd))
            return VarOp(t)

        if isinstance(expr, BinOp):
            if expr.op == "&&":
                t = self.new_temp(TYPE_BOOL)
                false_lbl = self.new_label("L_and_false")
                end_lbl = self.new_label("L_and_end")
                lhs = self.lower_expr(expr.left, instrs)
                instrs.append(IRCondJump("==", lhs, ConstOp(0, is_bool=True), false_lbl))
                rhs = self.lower_expr(expr.right, instrs)
                instrs.append(IRCopy(t, rhs))
                instrs.append(IRJump(end_lbl))
                instrs.append(IRLabel(false_lbl))
                instrs.append(IRCopy(t, ConstOp(0, is_bool=True)))
                instrs.append(IRLabel(end_lbl))
                return VarOp(t)
            if expr.op == "||":
                t = self.new_temp(TYPE_BOOL)
                true_lbl = self.new_label("L_or_true")
                end_lbl = self.new_label("L_or_end")
                lhs = self.lower_expr(expr.left, instrs)
                instrs.append(IRCondJump("!=", lhs, ConstOp(0, is_bool=True), true_lbl))
                rhs = self.lower_expr(expr.right, instrs)
                instrs.append(IRCopy(t, rhs))
                instrs.append(IRJump(end_lbl))
                instrs.append(IRLabel(true_lbl))
                instrs.append(IRCopy(t, ConstOp(1, is_bool=True)))
                instrs.append(IRLabel(end_lbl))
                return VarOp(t)

            lhs = self.lower_expr(expr.left, instrs)
            rhs = self.lower_expr(expr.right, instrs)
            t = self.new_temp(expr.inferred_type or TYPE_INT)
            instrs.append(IRBinOp(t, expr.op, lhs, rhs))
            return VarOp(t)

        if isinstance(expr, CallExpr):
            if expr.callee == "length":
                arr_op = self.lower_expr(expr.args[0], instrs)
                t = self.new_temp(TYPE_INT)
                instrs.append(IRArrayLen(t, arr_op))
                return VarOp(t)
            sig = self.sigs[expr.callee]
            arg_ops = [self.lower_expr(a, instrs) for a in expr.args]
            t = self.new_temp(sig.return_types[0])
            instrs.append(IRCall([t], expr.callee, arg_ops, sig.return_types))
            return VarOp(t)

        raise ValueError(f"Cannot lower expression {type(expr).__name__} to runtime IR")


def build_cfg(instrs: List[IRInstr]) -> List[BasicBlock]:
    if not instrs:
        return []
    blocks: List[BasicBlock] = []
    cur = BasicBlock("B0")
    label_to_block: Dict[str, str] = {}

    for ins in instrs:
        if isinstance(ins, IRLabel):
            if cur.instrs:
                blocks.append(cur)
                cur = BasicBlock(f"B{len(blocks)}")
            label_to_block[ins.name] = cur.block_id
            cur.instrs.append(ins)
        elif isinstance(ins, (IRJump, IRCondJump, IRReturn)):
            cur.instrs.append(ins)
            blocks.append(cur)
            cur = BasicBlock(f"B{len(blocks)}")
        else:
            cur.instrs.append(ins)

    if cur.instrs:
        blocks.append(cur)

    block_map = {b.block_id: b for b in blocks}
    for i, b in enumerate(blocks):
        last = b.instrs[-1]
        if isinstance(last, IRJump):
            if last.target in label_to_block:
                b.succs.append(label_to_block[last.target])
        elif isinstance(last, IRCondJump):
            if last.target in label_to_block:
                b.succs.append(label_to_block[last.target])
            if i + 1 < len(blocks):
                b.succs.append(blocks[i + 1].block_id)
        elif isinstance(last, IRReturn):
            pass
        else:
            if i + 1 < len(blocks):
                b.succs.append(blocks[i + 1].block_id)

        for s_id in b.succs:
            if s_id in block_map and b.block_id not in block_map[s_id].preds:
                block_map[s_id].preds.append(b.block_id)

    return blocks


def optimize_basic_block(instrs: List[IRInstr]) -> List[IRInstr]:
    const_env: Dict[str, ConstOp] = {}
    copy_env: Dict[str, str] = {}
    expr_table: Dict[Tuple, str] = {}
    out: List[IRInstr] = []

    def resolve(op: Operand) -> Operand:
        if isinstance(op, VarOp):
            if op.name in const_env:
                return const_env[op.name]
            if op.name in copy_env:
                return VarOp(copy_env[op.name])
        return op

    def invalidate(var_name: str):
        const_env.pop(var_name, None)
        copy_env.pop(var_name, None)
        for k in [k for k, v in copy_env.items() if v == var_name]:
            del copy_env[k]
        for k in [k for k, v in expr_table.items() if v == var_name or var_name in k]:
            del expr_table[k]

    for ins in instrs:
        if isinstance(ins, IRCopy):
            src = resolve(ins.src)
            invalidate(ins.dst)
            if isinstance(src, ConstOp):
                const_env[ins.dst] = src
                out.append(IRCopy(ins.dst, src))
            elif isinstance(src, VarOp):
                if src.name == ins.dst:
                    continue
                copy_env[ins.dst] = src.name
                out.append(IRCopy(ins.dst, src))
            else:
                out.append(IRCopy(ins.dst, src))

        elif isinstance(ins, IRUnOp):
            opnd = resolve(ins.operand)
            invalidate(ins.dst)
            if isinstance(opnd, ConstOp):
                if ins.op == "-":
                    c = ConstOp(_wrap_int32(-opnd.value), is_bool=False)
                else:
                    c = ConstOp(0 if opnd.value else 1, is_bool=True)
                const_env[ins.dst] = c
                out.append(IRCopy(ins.dst, c))
            else:
                key = ("unop", ins.op, opnd)
                if key in expr_table:
                    prev = expr_table[key]
                    copy_env[ins.dst] = prev
                    out.append(IRCopy(ins.dst, VarOp(prev)))
                else:
                    expr_table[key] = ins.dst
                    out.append(IRUnOp(ins.dst, ins.op, opnd))

        elif isinstance(ins, IRBinOp):
            lhs = resolve(ins.left)
            rhs = resolve(ins.right)
            invalidate(ins.dst)

            if isinstance(lhs, ConstOp) and isinstance(rhs, ConstOp):
                folded = _eval_const_binop(ins.op, lhs, rhs)
                if folded is not None:
                    const_env[ins.dst] = folded
                    out.append(IRCopy(ins.dst, folded))
                    continue

            if ins.op == "+" and isinstance(rhs, ConstOp) and rhs.value == 0:
                out.append(IRCopy(ins.dst, lhs))
                if isinstance(lhs, VarOp):
                    copy_env[ins.dst] = lhs.name
                continue
            if ins.op == "+" and isinstance(lhs, ConstOp) and lhs.value == 0:
                out.append(IRCopy(ins.dst, rhs))
                if isinstance(rhs, VarOp):
                    copy_env[ins.dst] = rhs.name
                continue
            if ins.op == "-" and isinstance(rhs, ConstOp) and rhs.value == 0:
                out.append(IRCopy(ins.dst, lhs))
                if isinstance(lhs, VarOp):
                    copy_env[ins.dst] = lhs.name
                continue
            if ins.op == "*" and isinstance(rhs, ConstOp) and rhs.value == 1:
                out.append(IRCopy(ins.dst, lhs))
                if isinstance(lhs, VarOp):
                    copy_env[ins.dst] = lhs.name
                continue
            if ins.op == "*" and isinstance(lhs, ConstOp) and lhs.value == 1:
                out.append(IRCopy(ins.dst, rhs))
                if isinstance(rhs, VarOp):
                    copy_env[ins.dst] = rhs.name
                continue
            if ins.op == "*" and ((isinstance(rhs, ConstOp) and rhs.value == 0) or (isinstance(lhs, ConstOp) and lhs.value == 0)):
                zero = ConstOp(0, is_bool=False)
                const_env[ins.dst] = zero
                out.append(IRCopy(ins.dst, zero))
                continue
            if ins.op == "/" and isinstance(rhs, ConstOp) and rhs.value == 1:
                out.append(IRCopy(ins.dst, lhs))
                if isinstance(lhs, VarOp):
                    copy_env[ins.dst] = lhs.name
                continue

            key = ("binop", ins.op, lhs, rhs)
            if key in expr_table:
                prev = expr_table[key]
                copy_env[ins.dst] = prev
                out.append(IRCopy(ins.dst, VarOp(prev)))
            else:
                expr_table[key] = ins.dst
                out.append(IRBinOp(ins.dst, ins.op, lhs, rhs))

        elif isinstance(ins, IRCondJump):
            lhs = resolve(ins.left)
            rhs = resolve(ins.right)
            out.append(IRCondJump(ins.op, lhs, rhs, ins.target))

        elif isinstance(ins, IRReturn):
            out.append(IRReturn([resolve(v) for v in ins.values]))

        elif isinstance(ins, IRCall):
            args = [resolve(a) for a in ins.args]
            for d in ins.dsts:
                invalidate(d)
            out.append(IRCall(ins.dsts, ins.callee, args, ins.return_types))

        elif isinstance(ins, IRArrayLit):
            elems = [resolve(e) for e in ins.elements]
            invalidate(ins.dst)
            out.append(IRArrayLit(ins.dst, elems))

        elif isinstance(ins, IRArrayAlloc):
            sz = resolve(ins.size)
            invalidate(ins.dst)
            out.append(IRArrayAlloc(ins.dst, sz))

        elif isinstance(ins, IRArrayLen):
            arr = resolve(ins.array)
            invalidate(ins.dst)
            out.append(IRArrayLen(ins.dst, arr))

        elif isinstance(ins, IRArrayGet):
            arr = resolve(ins.array)
            idx = resolve(ins.index)
            invalidate(ins.dst)
            out.append(IRArrayGet(ins.dst, arr, idx))

        elif isinstance(ins, IRArrayWith):
            arr = resolve(ins.array)
            idx = resolve(ins.index)
            val = resolve(ins.value)
            invalidate(ins.dst)
            out.append(IRArrayWith(ins.dst, arr, idx, val))

        elif isinstance(ins, IRRuntimeAssert):
            out.append(IRRuntimeAssert(resolve(ins.cond), ins.message))

        else:
            out.append(ins)

    used_vars: Set[str] = set()
    cleaned: List[IRInstr] = []
    for ins in reversed(out):
        defs = ins.defs()
        is_pure = isinstance(ins, (IRCopy, IRBinOp, IRUnOp, IRArrayLen))
        if is_pure and defs and all(d.startswith("$t") and d not in used_vars for d in defs):
            continue
        cleaned.append(ins)
        used_vars.update(ins.uses())
    cleaned.reverse()
    return cleaned


def _wrap_int32(value: int) -> int:
    return ((value + (1 << 31)) % (1 << 32)) - (1 << 31)


def _truncating_division(dividend: int, divisor: int) -> int:
    if dividend == -(1 << 31) and divisor == -1:
        return -(1 << 31)
    quotient = abs(dividend) // abs(divisor)
    return -quotient if (dividend < 0) != (divisor < 0) else quotient


def _eval_const_binop(op: str, l: ConstOp, r: ConstOp) -> Optional[ConstOp]:
    a, b = l.value, r.value
    if op == "+":
        return ConstOp(_wrap_int32(a + b))
    if op == "-":
        return ConstOp(_wrap_int32(a - b))
    if op == "*":
        return ConstOp(_wrap_int32(a * b))
    if op == "/" and b != 0:
        return ConstOp(_truncating_division(a, b))
    if op == "%" and b != 0:
        quotient = _truncating_division(a, b)
        return ConstOp(_wrap_int32(a - quotient * b))
    if op == "==":
        return ConstOp(1 if a == b else 0, is_bool=True)
    if op == "!=":
        return ConstOp(1 if a != b else 0, is_bool=True)
    if op == "<":
        return ConstOp(1 if a < b else 0, is_bool=True)
    if op == "<=":
        return ConstOp(1 if a <= b else 0, is_bool=True)
    if op == ">":
        return ConstOp(1 if a > b else 0, is_bool=True)
    if op == ">=":
        return ConstOp(1 if a >= b else 0, is_bool=True)
    return None


def optimize_ir_function(ir_fn: IRFunction) -> IRFunction:
    new_instrs: List[IRInstr] = []
    for blk in ir_fn.blocks:
        opt_blk_instrs = optimize_basic_block(blk.instrs)
        blk.instrs = opt_blk_instrs
        new_instrs.extend(opt_blk_instrs)
    ir_fn.instrs = new_instrs
    ir_fn.blocks = build_cfg(ir_fn.instrs)
    return ir_fn


def _contains_quantifier(expr: Optional[Expr]) -> bool:
    if expr is None:
        return False
    if isinstance(expr, QuantifierExpr):
        return True
    if isinstance(expr, UnaryOp):
        return _contains_quantifier(expr.operand)
    if isinstance(expr, BinOp):
        return _contains_quantifier(expr.left) or _contains_quantifier(expr.right)
    if isinstance(expr, ArrayLit):
        return any(_contains_quantifier(e) for e in expr.elements)
    if isinstance(expr, ArrayAlloc):
        return _contains_quantifier(expr.size)
    if isinstance(expr, ArrayLength):
        return _contains_quantifier(expr.array)
    if isinstance(expr, ArrayIndex):
        return _contains_quantifier(expr.array) or _contains_quantifier(expr.index)
    if isinstance(expr, ArrayWith):
        return (
            _contains_quantifier(expr.array)
            or _contains_quantifier(expr.index)
            or _contains_quantifier(expr.value)
        )
    if isinstance(expr, CallExpr):
        return any(_contains_quantifier(a) for a in expr.args)
    return False


def _stmt_has_quantifier(stmt: Stmt) -> bool:
    if isinstance(stmt, AssignStmt):
        return any(_contains_quantifier(v) for v in stmt.values)
    if isinstance(stmt, IfStmt):
        return (
            _contains_quantifier(stmt.cond)
            or any(_stmt_has_quantifier(s) for s in stmt.then_body)
            or any(_stmt_has_quantifier(s) for s in stmt.else_body)
        )
    if isinstance(stmt, WhileStmt):
        return (
            _contains_quantifier(stmt.cond)
            or any(_contains_quantifier(i) for i in stmt.invariants)
            or any(_stmt_has_quantifier(s) for s in stmt.body)
        )
    if isinstance(stmt, ReturnStmt):
        return any(_contains_quantifier(v) for v in stmt.values)
    if isinstance(stmt, AssertStmt):
        return _contains_quantifier(stmt.cond)
    if isinstance(stmt, ExprStmt):
        return _contains_quantifier(stmt.expr)
    return False


def lower_module(
    module: Module,
    sym_tables: Dict[str, FunctionSymbolTable],
    runtime_asserts: bool = False,
    optimize: bool = True,
) -> List[IRFunction]:
    sigs = {
        name: FunctionSignature(
            name=name,
            param_types=list(st.params.values()),
            return_types=list(st.return_types),
        )
        for name, st in sym_tables.items()
    }
    formula_names = {f.name for f in getattr(module, "formulas", [])}
    ir_gen = IRGenerator(sigs, runtime_asserts=runtime_asserts)
    ir_funcs: List[IRFunction] = []
    for fn in module.functions:
        if fn.name in formula_names or any(_stmt_has_quantifier(s) for s in fn.body):
            continue
        ir_fn = ir_gen.lower_function(fn, sym_tables[fn.name])
        if optimize:
            ir_fn = optimize_ir_function(ir_fn)
        ir_funcs.append(ir_fn)
    return ir_funcs
