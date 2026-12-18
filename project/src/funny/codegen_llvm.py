"""
Bonus Target Platform: LLVM IR Generator for Funny (.ll output).
Translates Funny TAC IR into textual LLVM IR.
Supports arithmetic, booleans, if/while control flow, function calls, returns,
array operations, and runtime assertions.
"""

from typing import List
from .ast_nodes import FunnyType, TYPE_INT, TYPE_BOOL
from .ir import (
    IRFunction, IRLabel, IRCopy, IRBinOp, IRUnOp,
    IRJump, IRCondJump, IRCall, IRReturn,
    IRArrayLit, IRArrayAlloc, IRArrayLen, IRArrayGet, IRArrayWith,
    IRRuntimeAssert, Operand, VarOp, ConstOp
)


def llvm_type(t: FunnyType) -> str:
    if t == TYPE_INT:
        return "i32"
    if t == TYPE_BOOL:
        return "i1"
    return "ptr"


class LLVMCodeGenerator:
    def __init__(self, module_name: str):
        self.module_name = module_name
        self.reg_counter = 0

    def next_reg(self) -> str:
        self.reg_counter += 1
        return f"%r{self.reg_counter}"

    def generate_module(self, ir_funcs: List[IRFunction]) -> str:
        source_filename = self.module_name.replace("\\", "\\\\").replace('"', '\\"')
        lines = [
            f"; ModuleID = '{self.module_name}'",
            f'source_filename = "{source_filename}"',
            "",
            "; Runtime declarations for ImmutableIntArray",
            "declare ptr @funny_array_of(i32, ...)",
            "declare ptr @funny_array_alloc(i32)",
            "declare i32 @funny_array_len(ptr)",
            "declare i32 @funny_array_get(ptr, i32)",
            "declare ptr @funny_array_with(ptr, i32, i32)",
            "declare void @funny_assert_fail()",
            "declare i32 @funny_int_div(i32, i32)",
            "declare i32 @funny_int_rem(i32, i32)",
            "",
        ]
        for fn in ir_funcs:
            lines.append(self.generate_function(fn))
            lines.append("")
        return "\n".join(lines)

    def generate_function(self, fn: IRFunction) -> str:
        self.reg_counter = 0
        if len(fn.return_types) == 0:
            ret_str = "void"
        elif len(fn.return_types) == 1:
            ret_str = llvm_type(fn.return_types[0])
        else:
            ret_str = "{ " + ", ".join(llvm_type(t) for t in fn.return_types) + " }"

        params_str = ", ".join(f"{llvm_type(t)} %arg_{n}" for n, t in fn.params)
        lines = [f"define {ret_str} @{fn.name}({params_str}) {{", "entry:"]

        for v_name, v_typ in fn.var_types.items():
            lines.append(f"  %slot_{v_name} = alloca {llvm_type(v_typ)}")
        for p_name, p_typ in fn.params:
            lines.append(f"  store {llvm_type(p_typ)} %arg_{p_name}, ptr %slot_{p_name}")

        def load_val(op: Operand) -> str:
            if isinstance(op, ConstOp):
                return str(op.value)
            if isinstance(op, VarOp):
                v_t = fn.var_types[op.name]
                r = self.next_reg()
                lines.append(f"  {r} = load {llvm_type(v_t)}, ptr %slot_{op.name}")
                return r
            raise ValueError(f"Unsupported operand {op}")

        def operand_type(op: Operand) -> FunnyType:
            if isinstance(op, VarOp):
                try:
                    return fn.var_types[op.name]
                except KeyError as exc:
                    raise ValueError(f"Unknown LLVM variable: {op.name}") from exc
            if isinstance(op, ConstOp):
                return TYPE_BOOL if op.is_bool else TYPE_INT
            raise ValueError(f"Unsupported operand type: {op}")

        def store_val(dst: str, reg: str):
            v_t = fn.var_types[dst]
            lines.append(f"  store {llvm_type(v_t)} {reg}, ptr %slot_{dst}")

        for ins in fn.instrs:
            if isinstance(ins, IRLabel):
                if not lines[-1].strip().startswith(("br ", "ret ", "unreachable")):
                    lines.append(f"  br label %{ins.name}")
                lines.append(f"{ins.name}:")

            elif isinstance(ins, IRCopy):
                r = load_val(ins.src)
                store_val(ins.dst, r)

            elif isinstance(ins, IRUnOp):
                r = load_val(ins.operand)
                out = self.next_reg()
                if ins.op == "-":
                    lines.append(f"  {out} = sub i32 0, {r}")
                else:
                    lines.append(f"  {out} = xor i1 {r}, true")
                store_val(ins.dst, out)

            elif isinstance(ins, IRBinOp):
                l = load_val(ins.left)
                r = load_val(ins.right)
                out = self.next_reg()
                arith_map = {"+": "add", "-": "sub", "*": "mul"}
                cmp_map = {"==": "eq", "!=": "ne", "<": "slt", "<=": "sle", ">": "sgt", ">=": "sge"}
                if ins.op in arith_map:
                    if operand_type(ins.left) != TYPE_INT or operand_type(ins.right) != TYPE_INT:
                        raise ValueError(f"Arithmetic operator {ins.op} requires int operands")
                    lines.append(f"  {out} = {arith_map[ins.op]} i32 {l}, {r}")
                elif ins.op in ("/", "%"):
                    if operand_type(ins.left) != TYPE_INT or operand_type(ins.right) != TYPE_INT:
                        raise ValueError(f"Arithmetic operator {ins.op} requires int operands")
                    helper = "funny_int_div" if ins.op == "/" else "funny_int_rem"
                    lines.append(f"  {out} = call i32 @{helper}(i32 {l}, i32 {r})")
                elif ins.op in cmp_map:
                    left_type = operand_type(ins.left)
                    if left_type != operand_type(ins.right):
                        raise ValueError(f"Comparison {ins.op} has operands of different LLVM types")
                    if left_type == TYPE_BOOL and ins.op not in ("==", "!="):
                        raise ValueError(f"Boolean comparison {ins.op} is not supported")
                    t_name = llvm_type(left_type)
                    lines.append(f"  {out} = icmp {cmp_map[ins.op]} {t_name} {l}, {r}")
                elif ins.op in ("&&", "||"):
                    if operand_type(ins.left) != TYPE_BOOL or operand_type(ins.right) != TYPE_BOOL:
                        raise ValueError(f"Boolean operator {ins.op} requires bool operands")
                    op_name = "and" if ins.op == "&&" else "or"
                    lines.append(f"  {out} = {op_name} i1 {l}, {r}")
                elif ins.op == "->":
                    if operand_type(ins.left) != TYPE_BOOL or operand_type(ins.right) != TYPE_BOOL:
                        raise ValueError("Implication requires bool operands")
                    not_left = self.next_reg()
                    lines.append(f"  {not_left} = xor i1 {l}, true")
                    lines.append(f"  {out} = or i1 {not_left}, {r}")
                elif ins.op == "<->":
                    if operand_type(ins.left) != TYPE_BOOL or operand_type(ins.right) != TYPE_BOOL:
                        raise ValueError("Equivalence requires bool operands")
                    lines.append(f"  {out} = icmp eq i1 {l}, {r}")
                else:
                    raise ValueError(f"Unsupported LLVM binary operator: {ins.op}")
                store_val(ins.dst, out)

            elif isinstance(ins, IRJump):
                lines.append(f"  br label %{ins.target}")

            elif isinstance(ins, IRCondJump):
                l = load_val(ins.left)
                r = load_val(ins.right)
                cmp_map = {"==": "eq", "!=": "ne", "<": "slt", "<=": "sle", ">": "sgt", ">=": "sge"}
                left_type = operand_type(ins.left)
                if left_type != operand_type(ins.right):
                    raise ValueError(f"Conditional jump {ins.op} has mismatched operand types")
                if ins.op not in cmp_map:
                    raise ValueError(f"Unsupported LLVM conditional operator: {ins.op}")
                if left_type == TYPE_BOOL and ins.op not in ("==", "!="):
                    raise ValueError(f"Boolean conditional {ins.op} is not supported")
                t_name = llvm_type(left_type)
                cond_r = self.next_reg()
                fall_lbl = f"fall_{self.reg_counter}"
                lines.append(f"  {cond_r} = icmp {cmp_map[ins.op]} {t_name} {l}, {r}")
                lines.append(f"  br i1 {cond_r}, label %{ins.target}, label %{fall_lbl}")
                lines.append(f"{fall_lbl}:")

            elif isinstance(ins, IRArrayLit):
                n_elems = len(ins.elements)
                elem_args = []
                for e in ins.elements:
                    e_t = operand_type(e)
                    if e_t != TYPE_INT:
                        raise ValueError("LLVM array literals currently support only array<int>")
                    elem_args.append(f"{llvm_type(e_t)} {load_val(e)}")
                out = self.next_reg()
                sig_args = ", ".join([f"i32 {n_elems}"] + elem_args)
                lines.append(f"  {out} = call ptr (i32, ...) @funny_array_of({sig_args})")
                store_val(ins.dst, out)

            elif isinstance(ins, IRArrayAlloc):
                sz = load_val(ins.size)
                out = self.next_reg()
                lines.append(f"  {out} = call ptr @funny_array_alloc(i32 {sz})")
                store_val(ins.dst, out)

            elif isinstance(ins, IRArrayLen):
                arr = load_val(ins.array)
                out = self.next_reg()
                lines.append(f"  {out} = call i32 @funny_array_len(ptr {arr})")
                store_val(ins.dst, out)

            elif isinstance(ins, IRArrayGet):
                arr = load_val(ins.array)
                idx = load_val(ins.index)
                out = self.next_reg()
                lines.append(f"  {out} = call i32 @funny_array_get(ptr {arr}, i32 {idx})")
                store_val(ins.dst, out)

            elif isinstance(ins, IRArrayWith):
                arr = load_val(ins.array)
                idx = load_val(ins.index)
                val = load_val(ins.value)
                out = self.next_reg()
                lines.append(f"  {out} = call ptr @funny_array_with(ptr {arr}, i32 {idx}, i32 {val})")
                store_val(ins.dst, out)

            elif isinstance(ins, IRRuntimeAssert):
                cond_r = load_val(ins.cond)
                ok_lbl = f"rt_ok_{self.next_reg()[1:]}"
                fail_lbl = f"rt_fail_{self.next_reg()[1:]}"
                lines.append(f"  br i1 {cond_r}, label %{ok_lbl}, label %{fail_lbl}")
                lines.append(f"{fail_lbl}:")
                lines.append("  call void @funny_assert_fail()")
                lines.append("  unreachable")
                lines.append(f"{ok_lbl}:")

            elif isinstance(ins, IRCall):
                arg_parts = []
                for a in ins.args:
                    a_t = operand_type(a)
                    arg_parts.append(f"{llvm_type(a_t)} {load_val(a)}")
                if len(ins.return_types) == 0:
                    lines.append(f"  call void @{ins.callee}({', '.join(arg_parts)})")
                elif len(ins.return_types) == 1:
                    r = self.next_reg()
                    lines.append(f"  {r} = call {llvm_type(ins.return_types[0])} @{ins.callee}({', '.join(arg_parts)})")
                    store_val(ins.dsts[0], r)
                else:
                    agg_t = "{ " + ", ".join(llvm_type(t) for t in ins.return_types) + " }"
                    agg_r = self.next_reg()
                    lines.append(f"  {agg_r} = call {agg_t} @{ins.callee}({', '.join(arg_parts)})")
                    for idx, dst in enumerate(ins.dsts):
                        elem_r = self.next_reg()
                        lines.append(f"  {elem_r} = extractvalue {agg_t} {agg_r}, {idx}")
                        store_val(dst, elem_r)

            elif isinstance(ins, IRReturn):
                if len(ins.values) == 0:
                    lines.append("  ret void")
                elif len(ins.values) == 1:
                    r = load_val(ins.values[0])
                    lines.append(f"  ret {llvm_type(fn.return_types[0])} {r}")
                else:
                    agg_t = "{ " + ", ".join(llvm_type(t) for t in fn.return_types) + " }"
                    cur_agg = "undef"
                    for idx, (val, r_t) in enumerate(zip(ins.values, fn.return_types)):
                        v_r = load_val(val)
                        next_agg = self.next_reg()
                        lines.append(f"  {next_agg} = insertvalue {agg_t} {cur_agg}, {llvm_type(r_t)} {v_r}, {idx}")
                        cur_agg = next_agg
                    lines.append(f"  ret {agg_t} {cur_agg}")

            else:
                raise ValueError(f"Unsupported LLVM IR instruction: {type(ins).__name__}")

        lines.append("}")
        return "\n".join(lines)