"""
Binary JVM ClassFile (.class) Emitter and Jasmin (.j) Disassembler-style Emitter.
Produces valid Java 11 (major version 55) bytecode directly without external dependencies.
"""

import struct
from typing import Dict, List, Optional, Tuple


class ConstantPool:
    def __init__(self):
        self.items: List[bytes] = []
        self._cache: Dict[tuple, int] = {}

    def _add(self, key: tuple, raw: bytes) -> int:
        if key in self._cache:
            return self._cache[key]
        self.items.append(raw)
        idx = len(self.items)  # 1-based index
        self._cache[key] = idx
        return idx

    def utf8(self, s: str) -> int:
        data = s.encode("utf-8")
        return self._add(("utf8", data), struct.pack(">BH", 1, len(data)) + data)

    def integer(self, val: int) -> int:
        return self._add(("int", val), struct.pack(">Bi", 3, val))

    def class_ref(self, internal_name: str) -> int:
        name_idx = self.utf8(internal_name)
        return self._add(("class", internal_name), struct.pack(">BH", 7, name_idx))

    def name_and_type(self, name: str, descriptor: str) -> int:
        n_idx = self.utf8(name)
        d_idx = self.utf8(descriptor)
        return self._add(("nat", name, descriptor), struct.pack(">BHH", 12, n_idx, d_idx))

    def field_ref(self, owner_internal: str, name: str, descriptor: str) -> int:
        c_idx = self.class_ref(owner_internal)
        nat_idx = self.name_and_type(name, descriptor)
        return self._add(("field", owner_internal, name, descriptor), struct.pack(">BHH", 9, c_idx, nat_idx))

    def method_ref(self, owner_internal: str, name: str, descriptor: str) -> int:
        c_idx = self.class_ref(owner_internal)
        nat_idx = self.name_and_type(name, descriptor)
        return self._add(("method", owner_internal, name, descriptor), struct.pack(">BHH", 10, c_idx, nat_idx))

    def iface_method_ref(self, owner_internal: str, name: str, descriptor: str) -> int:
        c_idx = self.class_ref(owner_internal)
        nat_idx = self.name_and_type(name, descriptor)
        return self._add(("imethod", owner_internal, name, descriptor), struct.pack(">BHH", 11, c_idx, nat_idx))

    def to_bytes(self) -> bytes:
        count = len(self.items) + 1
        return struct.pack(">H", count) + b"".join(self.items)


class BytecodeBuilder:
    def __init__(self, cp: ConstantPool, is_static: bool, param_slots: List[int]):
        self.cp = cp
        self.is_static = is_static
        self.param_slots = param_slots
        self.code = bytearray()
        self.labels: Dict[str, int] = {}
        self.fixups: List[Tuple[int, str, bool]] = []
        self.jasmin_lines: List[str] = []
        self.max_stack_est = 8

    def label(self, name: str):
        self.labels[name] = len(self.code)
        self.jasmin_lines.append(f"{name}:")

    def _emit_jump(self, opcode: int, mnemonic: str, target: str):
        self.code.append(opcode)
        fixup_pos = len(self.code)
        self.code.extend(b"\x00\x00")
        self.fixups.append((fixup_pos, target, False))
        self.jasmin_lines.append(f"    {mnemonic} {target}")

    def emit_goto(self, target: str):
        self._emit_jump(0xA7, "goto", target)

    def emit_if_icmp(self, op: str, target: str):
        mapping = {
            "==": (0x9F, "if_icmpeq"),
            "!=": (0xA0, "if_icmpne"),
            "<":  (0xA1, "if_icmplt"),
            ">=": (0xA2, "if_icmpge"),
            ">":  (0xA3, "if_icmpgt"),
            "<=": (0xA4, "if_icmple"),
        }
        code_byte, mnem = mapping[op]
        self._emit_jump(code_byte, mnem, target)

    def emit_if_null(self, is_null: bool, target: str):
        if is_null:
            self._emit_jump(0xC6, "ifnull", target)
        else:
            self._emit_jump(0xC7, "ifnonnull", target)

    def emit_iconst(self, val: int):
        if not -(1 << 31) <= val <= (1 << 31) - 1:
            raise ValueError(f"JVM int constant out of range: {val}")
        if -1 <= val <= 5:
            opcode = 0x03 + val
            self.code.append(opcode)
            self.jasmin_lines.append(f"    iconst_{'m1' if val == -1 else val}")
        elif -128 <= val <= 127:
            self.code.extend(struct.pack(">Bb", 0x10, val))
            self.jasmin_lines.append(f"    bipush {val}")
        elif -32768 <= val <= 32767:
            self.code.extend(struct.pack(">Bh", 0x11, val))
            self.jasmin_lines.append(f"    sipush {val}")
        else:
            idx = self.cp.integer(val)
            if idx <= 255:
                self.code.extend(struct.pack(">BB", 0x12, idx))
                self.jasmin_lines.append(f"    ldc {val}")
            else:
                self.code.extend(struct.pack(">BH", 0x13, idx))
                self.jasmin_lines.append(f"    ldc_w {val}")

    def emit_load(self, slot: int, kind: str = "int"):
        if kind == "ref":
            if 0 <= slot <= 3:
                self.code.append(0x2A + slot)
                self.jasmin_lines.append(f"    aload_{slot}")
            elif slot <= 255:
                self.code.extend(struct.pack(">BB", 0x19, slot))
                self.jasmin_lines.append(f"    aload {slot}")
            else:
                self.code.extend(struct.pack(">BBH", 0xC4, 0x19, slot))
                self.jasmin_lines.append(f"    wide aload {slot}")
        else:
            if 0 <= slot <= 3:
                self.code.append(0x1A + slot)
                self.jasmin_lines.append(f"    iload_{slot}")
            elif slot <= 255:
                self.code.extend(struct.pack(">BB", 0x15, slot))
                self.jasmin_lines.append(f"    iload {slot}")
            else:
                self.code.extend(struct.pack(">BBH", 0xC4, 0x15, slot))
                self.jasmin_lines.append(f"    wide iload {slot}")

    def emit_store(self, slot: int, kind: str = "int"):
        if kind == "ref":
            if 0 <= slot <= 3:
                self.code.append(0x4B + slot)
                self.jasmin_lines.append(f"    astore_{slot}")
            elif slot <= 255:
                self.code.extend(struct.pack(">BB", 0x3A, slot))
                self.jasmin_lines.append(f"    astore {slot}")
            else:
                self.code.extend(struct.pack(">BBH", 0xC4, 0x3A, slot))
                self.jasmin_lines.append(f"    wide astore {slot}")
        else:
            if 0 <= slot <= 3:
                self.code.append(0x3B + slot)
                self.jasmin_lines.append(f"    istore_{slot}")
            elif slot <= 255:
                self.code.extend(struct.pack(">BB", 0x36, slot))
                self.jasmin_lines.append(f"    istore {slot}")
            else:
                self.code.extend(struct.pack(">BBH", 0xC4, 0x36, slot))
                self.jasmin_lines.append(f"    wide istore {slot}")

    def emit_iinc(self, slot: int, delta: int):
        if 0 <= slot <= 255 and -128 <= delta <= 127:
            self.code.extend(struct.pack(">BBb", 0x84, slot, delta))
            self.jasmin_lines.append(f"    iinc {slot} {delta}")
        else:
            self.emit_load(slot, "int")
            self.emit_iconst(delta)
            self.emit("iadd")
            self.emit_store(slot, "int")

    def emit(self, mnemonic: str):
        simple = {
            "nop": 0x00,
            "aconst_null": 0x01,
            "pop": 0x57,
            "dup": 0x59,
            "swap": 0x5F,
            "iadd": 0x60,
            "isub": 0x64,
            "imul": 0x68,
            "idiv": 0x6C,
            "irem": 0x70,
            "ineg": 0x74,
            "iaload": 0x2E,
            "aaload": 0x32,
            "iastore": 0x4F,
            "aastore": 0x53,
            "arraylength": 0xBE,
            "athrow": 0xBF,
            "ireturn": 0xAC,
            "areturn": 0xB0,
            "return": 0xB1,
        }
        if mnemonic not in simple:
            raise ValueError(f"Unsupported simple mnemonic: {mnemonic}")
        self.code.append(simple[mnemonic])
        self.jasmin_lines.append(f"    {mnemonic}")

    def emit_newarray_int(self):
        self.code.extend(struct.pack(">BB", 0xBC, 10))
        self.jasmin_lines.append("    newarray int")

    def emit_anewarray(self, class_internal: str):
        c_idx = self.cp.class_ref(class_internal)
        self.code.extend(struct.pack(">BH", 0xBD, c_idx))
        self.jasmin_lines.append(f"    anewarray {class_internal}")

    def emit_new(self, class_internal: str):
        c_idx = self.cp.class_ref(class_internal)
        self.code.extend(struct.pack(">BH", 0xBB, c_idx))
        self.jasmin_lines.append(f"    new {class_internal}")

    def emit_invoke(self, kind: str, owner: str, name: str, desc: str):
        if kind == "invokestatic":
            op = 0xB8
            m_idx = self.cp.method_ref(owner, name, desc)
        elif kind == "invokevirtual":
            op = 0xB6
            m_idx = self.cp.method_ref(owner, name, desc)
        elif kind == "invokespecial":
            op = 0xB7
            m_idx = self.cp.method_ref(owner, name, desc)
        else:
            raise ValueError(f"Unsupported invoke kind: {kind}")
        self.code.extend(struct.pack(">BH", op, m_idx))
        self.jasmin_lines.append(f"    {kind} {owner}/{name}{desc}")

    def emit_field(self, kind: str, owner: str, name: str, desc: str):
        f_idx = self.cp.field_ref(owner, name, desc)
        if kind == "getfield":
            self.code.append(0xB4)
        elif kind == "putfield":
            self.code.append(0xB5)
        elif kind == "getstatic":
            self.code.append(0xB2)
        elif kind == "putstatic":
            self.code.append(0xB3)
        else:
            raise ValueError(f"Unsupported field op: {kind}")
        self.code.extend(struct.pack(">H", f_idx))
        self.jasmin_lines.append(f"    {kind} {owner}/{name} {desc}")

    def finalize(self) -> Tuple[bytes, List[str]]:
        for fixup_pos, target, _ in self.fixups:
            if target not in self.labels:
                raise KeyError(f"Unresolved bytecode label '{target}'")
            insn_start = fixup_pos - 1
            rel = self.labels[target] - insn_start
            struct.pack_into(">h", self.code, fixup_pos, rel)
        return bytes(self.code), list(self.jasmin_lines)


class ClassFileBuilder:
    def __init__(self, class_name: str, super_name: str = "java/lang/Object", access_flags: int = 0x0021):
        self.class_name = class_name
        self.super_name = super_name
        self.access_flags = access_flags
        self.cp = ConstantPool()
        self.this_cls_idx = self.cp.class_ref(class_name)
        self.super_cls_idx = self.cp.class_ref(super_name)
        self.fields: List[bytes] = []
        self.methods: List[bytes] = []
        self.jasmin_header: List[str] = [
            f".class public super {class_name}",
            f".super {super_name}",
            "",
        ]
        self.jasmin_body: List[str] = []

    def add_field(self, name: str, descriptor: str, access_flags: int = 0x0011):
        n_idx = self.cp.utf8(name)
        d_idx = self.cp.utf8(descriptor)
        self.fields.append(struct.pack(">HHHH", access_flags, n_idx, d_idx, 0))
        self.jasmin_header.append(f".field public final {name} {descriptor}")

    def add_method(
        self,
        name: str,
        descriptor: str,
        access_flags: int,
        max_locals: int,
        code_bytes: bytes,
        jasmin_insns: Optional[List[str]] = None,
        max_stack: int = 16,
    ):
        n_idx = self.cp.utf8(name)
        d_idx = self.cp.utf8(descriptor)
        code_attr_name_idx = self.cp.utf8("Code")

        from .stackmap import build_stack_map_table
        smt_bytes = build_stack_map_table(
            cp=self.cp,
            code=code_bytes,
            max_locals=max(max_locals, 1),
            is_static=bool(access_flags & 0x0008),
            this_cls_idx=self.this_cls_idx,
            method_descriptor=descriptor,
        )
        if smt_bytes is not None:
            smt_name_idx = self.cp.utf8("StackMapTable")
            smt_attr = struct.pack(">HI", smt_name_idx, len(smt_bytes)) + smt_bytes
            code_attrs_part = struct.pack(">H", 1) + smt_attr
        else:
            code_attrs_part = struct.pack(">H", 0)

        code_attribute = (
            struct.pack(">HHI", max_stack, max(max_locals, 1), len(code_bytes))
            + code_bytes
            + struct.pack(">H", 0)
            + code_attrs_part
        )

        code_attr_full = struct.pack(">HI", code_attr_name_idx, len(code_attribute)) + code_attribute
        method_raw = struct.pack(">HHHH", access_flags, n_idx, d_idx, 1) + code_attr_full
        self.methods.append(method_raw)

        flags_str = ".method public static" if (access_flags & 0x0008) else ".method public"
        self.jasmin_body.append(f"{flags_str} {name}{descriptor}")
        self.jasmin_body.append(f"    .limit stack {max_stack}")
        self.jasmin_body.append(f"    .limit locals {max(max_locals, 1)}")
        if jasmin_insns:
            self.jasmin_body.extend(jasmin_insns)
        self.jasmin_body.append(".end method")
        self.jasmin_body.append("")

    def build_class_bytes(self) -> bytes:
        cp_bytes = self.cp.to_bytes()
        prefix = struct.pack(">IHH", 0xCAFEBABE, 0, 55)
        cls_meta = struct.pack(">HHHH", self.access_flags, self.this_cls_idx, self.super_cls_idx, 0)
        fields_bytes = struct.pack(">H", len(self.fields)) + b"".join(self.fields)
        methods_bytes = struct.pack(">H", len(self.methods)) + b"".join(self.methods)
        attrs_bytes = struct.pack(">H", 0)
        return prefix + cp_bytes + cls_meta + fields_bytes + methods_bytes + attrs_bytes

    def build_jasmin(self) -> str:
        return "\n".join(self.jasmin_header + [""] + self.jasmin_body)