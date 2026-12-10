"""
JVM Bytecode Code Generator for Funny IR (Final Checkpoint + Bonus POJO Tuple ABI & Runtime Asserts).
- Generates one `public final` JVM class per Funny module.
- Compiles each Funny function into a `public static` method.
- Maps types:
  - `int` -> `I`
  - `bool` -> `Z` (JVM boolean, 0/1 on operand stack)
  - `int[]` / `array<int>` -> `Lfunny/runtime/ImmutableIntArray;`
- Multi-value returns:
  - Default ABI (Mandatory): returns `int[]` (`[I`) for homogeneous int/bool tuples, or `Object[]` (`[Ljava/lang/Object;`) if mixed with arrays!
  - Bonus ABI (`--pojo-returns`): generates dedicated POJO/Record classes (`<Module>$Tuple_<fn>`) with `public final` fields `f0`, `f1`, ... and unpacks fields at call sites!
- Runtime `assert` / `assume` (`--runtime-asserts`): emits predicate evaluation and throws `java/lang/AssertionError` if false.
"""

from dataclasses import dataclass
from typing import Dict, List
from .ast_nodes import FunnyType, TYPE_INT, TYPE_BOOL, TYPE_INT_ARRAY
from .ir import (
    IRFunction, IRLabel, IRCopy, IRBinOp, IRUnOp,
    IRJump, IRCondJump, IRCall, IRReturn,
    IRArrayLit, IRArrayAlloc, IRArrayLen, IRArrayGet, IRArrayWith,
    IRRuntimeAssert, Operand, VarOp, ConstOp
)
from .jvm_emitter import ClassFileBuilder, BytecodeBuilder


@dataclass
class CompiledArtifacts:
    main_class_name: str
    main_class_bytes: bytes
    main_jasmin: str
    extra_classes: Dict[str, bytes]  # class_name -> .class bytes (e.g. POJO tuple classes)


class JVMCodeGenerator:
    def __init__(self, module_name: str, use_pojo_returns: bool = False):
        self.module_name = module_name
        self.use_pojo_returns = use_pojo_returns
        self.extra_classes: Dict[str, bytes] = {}
        self.pojo_names: Dict[str, str] = {}  # fn_name -> POJO internal class name

    def _pojo_class_name(self, fn_name: str) -> str:
        return f"{self.module_name}$Tuple_{fn_name}"

    def _ensure_pojo_class(self, fn_name: str, ret_types: List[FunnyType]) -> str:
        if fn_name in self.pojo_names:
            return self.pojo_names[fn_name]
        cls_name = self._pojo_class_name(fn_name)
        self.pojo_names[fn_name] = cls_name

        # ACC_PUBLIC | ACC_FINAL | ACC_SUPER = 0x0031
        pojo_cb = ClassFileBuilder(cls_name, super_name="java/lang/Object", access_flags=0x0031)
        field_descs = []
        for idx, rt in enumerate(ret_types):
            f_desc = rt.jvm_descriptor()
            pojo_cb.add_field(f"f{idx}", f_desc, access_flags=0x0011)
            field_descs.append(f_desc)

        ctor_desc = f"({''.join(field_descs)})V"
        ctor = BytecodeBuilder(pojo_cb.cp, is_static=False, param_slots=[0] * len(ret_types))
        ctor.emit_load(0, "ref")
        ctor.emit_invoke("invokespecial", "java/lang/Object", "<init>", "()V")
        slot = 1
        for idx, (rt, f_desc) in enumerate(zip(ret_types, field_descs)):
            ctor.emit_load(0, "ref")
            kind = "ref" if rt == TYPE_INT_ARRAY else "int"
            ctor.emit_load(slot, kind)
            ctor.emit_field("putfield", cls_name, f"f{idx}", f_desc)
            slot += 1
        ctor.emit("return")
        code_bytes, j_lines = ctor.finalize()
        pojo_cb.add_method("<init>", ctor_desc, access_flags=0x0001, max_locals=slot + 1, code_bytes=code_bytes, jasmin_insns=j_lines)
        self.extra_classes[cls_name] = pojo_cb.build_class_bytes()
        return cls_name

    def _return_descriptor(self, fn_name: str, ret_types: List[FunnyType]) -> str:
        if len(ret_types) == 0:
            return "V"
        if len(ret_types) == 1:
            return ret_types[0].jvm_descriptor()
        if self.use_pojo_returns:
            cls = self._ensure_pojo_class(fn_name, ret_types)
            return f"L{cls};"
        # Mandatory ABI: int[] for scalar returns, Object[] if mixed with ImmutableIntArray
        if all(t in (TYPE_INT, TYPE_BOOL) for t in ret_types):
            return "[I"
        return "[Ljava/lang/Object;"

    def _method_descriptor(self, fn: IRFunction) -> str:
        params_desc = "".join(pt.jvm_descriptor() for _, pt in fn.params)
        ret_desc = self._return_descriptor(fn.name, fn.return_types)
        return f"({params_desc}){ret_desc}"

    def compile_module(self, ir_funcs: List[IRFunction]) -> CompiledArtifacts:
        self.extra_classes.clear()
        self.pojo_names.clear()

        # Pre-generate POJOs if enabled so descriptors are ready
        if self.use_pojo_returns:
            for fn in ir_funcs:
                if len(fn.return_types) > 1:
                    self._ensure_pojo_class(fn.name, fn.return_types)

        # ACC_PUBLIC | ACC_FINAL | ACC_SUPER = 0x0031
        cb = ClassFileBuilder(self.module_name, super_name="java/lang/Object", access_flags=0x0031)
        for fn in ir_funcs:
            self._compile_function(cb, fn)

        return CompiledArtifacts(
            main_class_name=self.module_name,
            main_class_bytes=cb.build_class_bytes(),
            main_jasmin=cb.build_jasmin(),
            extra_classes=dict(self.extra_classes),
        )

    def _compile_function(self, cb: ClassFileBuilder, fn: IRFunction):
        slot_map: Dict[str, int] = {}
        next_slot = 0
        for p_name, _ in fn.params:
            slot_map[p_name] = next_slot
            next_slot += 1
        for var_name in fn.var_types:
            if var_name not in slot_map:
                slot_map[var_name] = next_slot
                next_slot += 1

        # Reserve 2 scratch slots for array literal / tuple unpacking
        scratch_tuple_slot = next_slot
        total_locals = next_slot + 2

        b = BytecodeBuilder(cb.cp, is_static=True, param_slots=[slot_map[p] for p, _ in fn.params])

        def var_kind(name: str) -> str:
            vt = fn.var_types.get(name, TYPE_INT)
            return "ref" if vt == TYPE_INT_ARRAY else "int"

        def load_op(op: Operand):
            if isinstance(op, ConstOp):
                b.emit_iconst(op.value)
            elif isinstance(op, VarOp):
                b.emit_load(slot_map[op.name], var_kind(op.name))
            else:
                raise ValueError(f"Unknown operand {op}")

        def store_var(var_name: str):
            if var_name not in slot_map:
                nonlocal total_locals
                slot_map[var_name] = total_locals
                total_locals += 1
            b.emit_store(slot_map[var_name], var_kind(var_name))

        assert_counter = 0

        for ins in fn.instrs:
            if isinstance(ins, IRLabel):
                b.label(ins.name)

            elif isinstance(ins, IRCopy):
                load_op(ins.src)
                store_var(ins.dst)

            elif isinstance(ins, IRUnOp):
                load_op(ins.operand)
                if ins.op == "-":
                    b.emit("ineg")
                elif ins.op == "!":
                    b.emit_iconst(1)
                    b.emit("swap")
                    b.emit("isub")
                store_var(ins.dst)

            elif isinstance(ins, IRBinOp):
                if ins.op in ("+", "-", "*", "/", "%"):
                    load_op(ins.left)
                    load_op(ins.right)
                    op_map = {
                        "+": "iadd",
                        "-": "isub",
                        "*": "imul",
                        "/": "idiv",
                        "%": "irem",
                    }
                    b.emit(op_map[ins.op])
                    store_var(ins.dst)
                elif ins.op in ("==", "!=", "<", "<=", ">", ">="):
                    assert_counter += 1
                    true_lbl = f"L_cmp_t_{assert_counter}"
                    end_lbl = f"L_cmp_e_{assert_counter}"
                    load_op(ins.left)
                    load_op(ins.right)
                    b.emit_if_icmp(ins.op, true_lbl)
                    b.emit_iconst(0)
                    b.emit_goto(end_lbl)
                    b.label(true_lbl)
                    b.emit_iconst(1)
                    b.label(end_lbl)
                    store_var(ins.dst)
                elif ins.op in ("&&", "||", "->", "<->"):
                    load_op(ins.left)
                    load_op(ins.right)
                    if ins.op == "&&":
                        b.emit("imul")
                    elif ins.op == "||":
                        b.emit("iadd")
                        b.emit_iconst(0)
                        assert_counter += 1
                        nz_lbl = f"L_or_nz_{assert_counter}"
                        end_lbl = f"L_or_end_{assert_counter}"
                        b.emit_if_icmp("!=", nz_lbl)
                        b.emit_iconst(0)
                        b.emit_goto(end_lbl)
                        b.label(nz_lbl)
                        b.emit_iconst(1)
                        b.label(end_lbl)
                    elif ins.op == "->":
                        # Stack has [..., left, right]. True if left == 0 or right != 0, else 0.
                        assert_counter += 1
                        true_lbl = f"L_imp_t_{assert_counter}"
                        end_lbl = f"L_imp_e_{assert_counter}"
                        b.emit("swap")
                        b.emit_iconst(0)
                        b.emit_if_icmp("==", true_lbl)
                        b.emit_iconst(0)
                        b.emit_if_icmp("!=", true_lbl)
                        b.emit_iconst(0)
                        b.emit_goto(end_lbl)
                        b.label(true_lbl)
                        b.emit_iconst(1)
                        b.label(end_lbl)
                    elif ins.op == "<->":
                        assert_counter += 1
                        eq_lbl = f"L_iff_eq_{assert_counter}"
                        end_lbl = f"L_iff_end_{assert_counter}"
                        b.emit_if_icmp("==", eq_lbl)
                        b.emit_iconst(0)
                        b.emit_goto(end_lbl)
                        b.label(eq_lbl)
                        b.emit_iconst(1)
                        b.label(end_lbl)
                    store_var(ins.dst)

            elif isinstance(ins, IRJump):
                b.emit_goto(ins.target)

            elif isinstance(ins, IRCondJump):
                load_op(ins.left)
                load_op(ins.right)
                b.emit_if_icmp(ins.op, ins.target)

            elif isinstance(ins, IRArrayLit):
                b.emit_iconst(len(ins.elements))
                b.emit_newarray_int()
                for idx, el in enumerate(ins.elements):
                    b.emit("dup")
                    b.emit_iconst(idx)
                    load_op(el)
                    b.emit("iastore")
                b.emit_invoke("invokestatic", "funny/runtime/ImmutableIntArray", "copyOf", "([I)Lfunny/runtime/ImmutableIntArray;")
                store_var(ins.dst)

            elif isinstance(ins, IRArrayAlloc):
                load_op(ins.size)
                b.emit_invoke("invokestatic", "funny/runtime/ImmutableIntArray", "allocate", "(I)Lfunny/runtime/ImmutableIntArray;")
                store_var(ins.dst)

            elif isinstance(ins, IRArrayLen):
                load_op(ins.array)
                b.emit_invoke("invokevirtual", "funny/runtime/ImmutableIntArray", "length", "()I")
                store_var(ins.dst)

            elif isinstance(ins, IRArrayGet):
                load_op(ins.array)
                load_op(ins.index)
                b.emit_invoke("invokevirtual", "funny/runtime/ImmutableIntArray", "get", "(I)I")
                store_var(ins.dst)

            elif isinstance(ins, IRArrayWith):
                load_op(ins.array)
                load_op(ins.index)
                load_op(ins.value)
                b.emit_invoke("invokevirtual", "funny/runtime/ImmutableIntArray", "with", "(II)Lfunny/runtime/ImmutableIntArray;")
                store_var(ins.dst)

            elif isinstance(ins, IRCall):
                for arg in ins.args:
                    load_op(arg)
                arg_descs = []
                for a in ins.args:
                    if isinstance(a, ConstOp):
                        arg_descs.append("Z" if a.is_bool else "I")
                    elif isinstance(a, VarOp):
                        arg_descs.append(fn.var_types.get(a.name, TYPE_INT).jvm_descriptor())
                callee_ret_desc = self._return_descriptor(ins.callee, ins.return_types)
                b.emit_invoke("invokestatic", self.module_name, ins.callee, f"({''.join(arg_descs)}){callee_ret_desc}")

                if len(ins.return_types) == 0:
                    pass
                elif len(ins.return_types) == 1:
                    if ins.dsts:
                        store_var(ins.dsts[0])
                    else:
                        b.emit("pop")
                else:
                    # Multi-value return unpacking
                    b.emit_store(scratch_tuple_slot, "ref")
                    if self.use_pojo_returns:
                        pojo_cls = self._ensure_pojo_class(ins.callee, ins.return_types)
                        for idx, (dst, r_typ) in enumerate(zip(ins.dsts, ins.return_types)):
                            b.emit_load(scratch_tuple_slot, "ref")
                            b.emit_field("getfield", pojo_cls, f"f{idx}", r_typ.jvm_descriptor())
                            store_var(dst)
                    else:
                        if all(t in (TYPE_INT, TYPE_BOOL) for t in ins.return_types):
                            for idx, dst in enumerate(ins.dsts):
                                b.emit_load(scratch_tuple_slot, "ref")
                                b.emit_iconst(idx)
                                b.emit("iaload")
                                store_var(dst)
                        else:
                            for idx, (dst, r_typ) in enumerate(zip(ins.dsts, ins.return_types)):
                                b.emit_load(scratch_tuple_slot, "ref")
                                b.emit_iconst(idx)
                                b.emit("aaload")
                                if r_typ == TYPE_INT_ARRAY:
                                    b.emit_invoke("invokestatic", "funny/runtime/ImmutableIntArray", "copyOf", "(Lfunny/runtime/ImmutableIntArray;)Lfunny/runtime/ImmutableIntArray;")
                                store_var(dst)

            elif isinstance(ins, IRRuntimeAssert):
                assert_counter += 1
                ok_lbl = f"L_assert_ok_{assert_counter}"
                load_op(ins.cond)
                b.emit_iconst(0)
                b.emit_if_icmp("!=", ok_lbl)
                b.emit_new("java/lang/AssertionError")
                b.emit("dup")
                b.emit_invoke("invokespecial", "java/lang/AssertionError", "<init>", "()V")
                b.emit("athrow")
                b.label(ok_lbl)

            elif isinstance(ins, IRReturn):
                if len(fn.return_types) == 0:
                    b.emit("return")
                elif len(fn.return_types) == 1:
                    load_op(ins.values[0])
                    if fn.return_types[0] == TYPE_INT_ARRAY:
                        b.emit("areturn")
                    else:
                        b.emit("ireturn")
                else:
                    if self.use_pojo_returns:
                        pojo_cls = self._ensure_pojo_class(fn.name, fn.return_types)
                        b.emit_new(pojo_cls)
                        b.emit("dup")
                        for val in ins.values:
                            load_op(val)
                        ctor_desc = f"({''.join(t.jvm_descriptor() for t in fn.return_types)})V"
                        b.emit_invoke("invokespecial", pojo_cls, "<init>", ctor_desc)
                        b.emit("areturn")
                    else:
                        if all(t in (TYPE_INT, TYPE_BOOL) for t in fn.return_types):
                            b.emit_iconst(len(ins.values))
                            b.emit_newarray_int()
                            for idx, val in enumerate(ins.values):
                                b.emit("dup")
                                b.emit_iconst(idx)
                                load_op(val)
                                b.emit("iastore")
                            b.emit("areturn")
                        else:
                            # Mixed tuple via Object[]
                            b.emit_iconst(len(ins.values))
                            b.emit_anewarray("java/lang/Object")
                            for idx, (val, r_typ) in enumerate(zip(ins.values, fn.return_types)):
                                b.emit("dup")
                                b.emit_iconst(idx)
                                load_op(val)
                                if r_typ in (TYPE_INT, TYPE_BOOL):
                                    box_desc = "(Z)Ljava/lang/Boolean;" if r_typ == TYPE_BOOL else "(I)Ljava/lang/Integer;"
                                    box_cls = "java/lang/Boolean" if r_typ == TYPE_BOOL else "java/lang/Integer"
                                    b.emit_invoke("invokestatic", box_cls, "valueOf", box_desc)
                                b.emit("aastore")
                            b.emit("areturn")

        code_bytes, j_lines = b.finalize()
        # ACC_PUBLIC | ACC_STATIC = 0x0009
        cb.add_method(
            name=fn.name,
            descriptor=self._method_descriptor(fn),
            access_flags=0x0009,
            max_locals=total_locals + 2,
            code_bytes=code_bytes,
            jasmin_insns=j_lines,
            max_stack=24,
        )
