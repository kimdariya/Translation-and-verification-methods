"""
Binary JVM ClassFile (.class) Emitter and Jasmin (.j) Disassembler-style Emitter.
Produces valid Java 11 (major version 55) bytecode with valid StackMapTable attributes
directly without external dependencies.
"""

import struct
from typing import Dict, List, Optional, Set, Tuple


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


# VerificationTypeInfo representation:
# ("top",) -> \x00
# ("int",) -> \x01
# ("null",) -> \x05
# ("obj", cp_class_idx) -> \x07 + u2(cp_class_idx)
# ("uninit", new_offset) -> \x08 + u2(new_offset)
VType = Tuple


def _vtype_to_bytes(vt: VType) -> bytes:
    tag = vt[0]
    if tag == "top":
        return b"\x00"
    if tag == "int":
        return b"\x01"
    if tag == "null":
        return b"\x05"
    if tag == "obj":
        return struct.pack(">BH", 7, vt[1])
    if tag == "uninit":
        return struct.pack(">BH", 8, vt[1])
    return b"\x00"


def _merge_vtype(a: VType, b: VType, fallback_obj_cp: int) -> VType:
    if a == b:
        return a
    if a[0] == "top" or b[0] == "top":
        return ("top",)
    if a[0] == "null" and b[0] in ("obj", "null"):
        return b
    if b[0] == "null" and a[0] in ("obj", "null"):
        return a
    if a[0] == "obj" and b[0] == "obj":
        return ("obj", fallback_obj_cp)
    return ("top",)


def _merge_state(
    s1: Tuple[Tuple[VType, ...], Tuple[VType, ...]],
    s2: Tuple[Tuple[VType, ...], Tuple[VType, ...]],
    fallback_obj_cp: int,
) -> Tuple[Tuple[VType, ...], Tuple[VType, ...]]:
    l1, st1 = s1
    l2, st2 = s2
    n_loc = max(len(l1), len(l2))
    merged_loc = []
    for i in range(n_loc):
        v1 = l1[i] if i < len(l1) else ("top",)
        v2 = l2[i] if i < len(l2) else ("top",)
        merged_loc.append(_merge_vtype(v1, v2, fallback_obj_cp))
    # Stack depths should match at merge points; if different, keep common prefix or top
    if len(st1) == len(st2):
        merged_st = [_merge_vtype(x, y, fallback_obj_cp) for x, y in zip(st1, st2)]
    else:
        m = min(len(st1), len(st2))
        merged_st = [_merge_vtype(st1[i], st2[i], fallback_obj_cp) for i in range(m)]
    return (tuple(merged_loc), tuple(merged_st))


def _parse_method_desc(desc: str) -> Tuple[int, str]:
    # e.g. "(II)[I" -> (2, "[I")
    assert desc.startswith("(")
    idx = desc.find(")")
    params_str = desc[1:idx]
    ret_str = desc[idx + 1:]
    count = 0
    i = 0
    while i < len(params_str):
        c = params_str[i]
        if c in ("B", "C", "I", "S", "Z", "F"):
            count += 1
            i += 1
        elif c in ("J", "D"):
            count += 2
            i += 1
        elif c == "[":
            count += 1
            while i < len(params_str) and params_str[i] == "[":
                i += 1
            if params_str[i] == "L":
                end_semi = params_str.find(";", i)
                i = end_semi + 1
            else:
                i += 1
        elif c == "L":
            count += 1
            end_semi = params_str.find(";", i)
            i = end_semi + 1
        else:
            i += 1
    return count, ret_str


def _vtype_from_field_or_ret(cp: ConstantPool, desc: str) -> Optional[VType]:
    if not desc or desc == "V":
        return None
    if desc in ("Z", "B", "C", "S", "I"):
        return ("int",)
    if desc.startswith("["):
        return ("obj", cp.class_ref(desc))
    if desc.startswith("L") and desc.endswith(";"):
        internal = desc[1:-1]
        return ("obj", cp.class_ref(internal))
    return ("top",)


def build_stack_map_table(
    cp: ConstantPool,
    code: bytes,
    max_locals: int,
    is_static: bool,
    this_cls_idx: int,
    method_descriptor: str,
) -> Optional[bytes]:
    """
    Computes valid StackMapTable attribute payload (without attribute_name_index and attribute_length)
    for bytecode `code` using forward dataflow abstract interpretation.
    """
    n = len(code)
    if n == 0:
        return None

    fallback_obj_cp = cp.class_ref("java/lang/Object")

    # Decode instruction boundaries and jump targets
    insns: List[Tuple[int, int, int, Optional[int], bool]] = []
    # (pc, length, opcode, branch_target, stops_fallthrough)
    jump_targets: Set[int] = set()

    pc = 0
    while pc < n:
        op = code[pc]
        length = 1
        target: Optional[int] = None
        stops = False

        if op in (0x10, 0x12, 0x15, 0x19, 0x36, 0x3A, 0xBC):
            length = 2
        elif op in (0x11, 0x13, 0x84, 0xB2, 0xB3, 0xB4, 0xB5, 0xB6, 0xB7, 0xB8, 0xBB, 0xBD):
            length = 3
        elif op in (0x9F, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA7, 0xC6, 0xC7):
            length = 3
            rel = struct.unpack_from(">h", code, pc + 1)[0]
            target = pc + rel
            jump_targets.add(target)
            if op == 0xA7:
                stops = True
        elif op in (0xAC, 0xB0, 0xB1, 0xBF):
            stops = True

        insns.append((pc, length, op, target, stops))
        pc += length

    if not jump_targets:
        return None

    # Initial locals at pc=0
    init_locals: List[VType] = [("top",)] * max(max_locals, 1)
    slot_idx = 0
    if not is_static:
        init_locals[0] = ("obj", this_cls_idx)
        slot_idx = 1

    params_str = method_descriptor[1:method_descriptor.find(")")]
    i = 0
    while i < len(params_str) and slot_idx < len(init_locals):
        c = params_str[i]
        if c in ("Z", "B", "C", "S", "I"):
            init_locals[slot_idx] = ("int",)
            slot_idx += 1
            i += 1
        elif c == "[":
            while i < len(params_str) and params_str[i] == "[":
                i += 1
            if params_str[i] == "L":
                end_semi = params_str.find(";", i)
                arr_desc = params_str[params_str.rfind("[", 0, i):end_semi + 1]
                init_locals[slot_idx] = ("obj", cp.class_ref(arr_desc))
                i = end_semi + 1
            else:
                init_locals[slot_idx] = ("obj", cp.class_ref("[" + params_str[i]))
                i += 1
            slot_idx += 1
        elif c == "L":
            end_semi = params_str.find(";", i)
            cls_name = params_str[i + 1:end_semi]
            init_locals[slot_idx] = ("obj", cp.class_ref(cls_name))
            slot_idx += 1
            i = end_semi + 1
        else:
            i += 1

    insn_by_pc = {item[0]: item for item in insns}
    entry_states: Dict[int, Tuple[Tuple[VType, ...], Tuple[VType, ...]]] = {
        0: (tuple(init_locals), ())
    }
    worklist: List[int] = [0]

    def propagate(dest_pc: int, state: Tuple[Tuple[VType, ...], Tuple[VType, ...]]):
        if dest_pc not in insn_by_pc:
            return
        if dest_pc not in entry_states:
            entry_states[dest_pc] = state
            worklist.append(dest_pc)
        else:
            merged = _merge_state(entry_states[dest_pc], state, fallback_obj_cp)
            if merged != entry_states[dest_pc]:
                entry_states[dest_pc] = merged
                worklist.append(dest_pc)

    def resolve_method_nat(cp_idx: int) -> Tuple[str, str]:
        # cp.items[cp_idx - 1] is Methodref: tag 10, class_idx (H), nat_idx (H)
        raw = cp.items[cp_idx - 1]
        _, _, nat_idx = struct.unpack(">BHH", raw)
        nat_raw = cp.items[nat_idx - 1]
        _, name_idx, desc_idx = struct.unpack(">BHH", nat_raw)
        name = cp.items[name_idx - 1][3:].decode("utf-8")
        desc = cp.items[desc_idx - 1][3:].decode("utf-8")
        return name, desc

    def resolve_field_desc(cp_idx: int) -> str:
        raw = cp.items[cp_idx - 1]
        _, _, nat_idx = struct.unpack(">BHH", raw)
        nat_raw = cp.items[nat_idx - 1]
        _, _, desc_idx = struct.unpack(">BHH", nat_raw)
        return cp.items[desc_idx - 1][3:].decode("utf-8")

    while worklist:
        cur_pc = worklist.pop(0)
        if cur_pc not in insn_by_pc:
            continue
        _, length, op, target, stops = insn_by_pc[cur_pc]
        locs = list(entry_states[cur_pc][0])
        st = list(entry_states[cur_pc][1])

        def pop_n(k: int):
            for _ in range(k):
                if st:
                    st.pop()

        # Simulate opcode effect
        if op == 0x01:  # aconst_null
            st.append(("null",))
        elif 0x02 <= op <= 0x08 or op in (0x10, 0x11):  # iconst / bipush / sipush
            st.append(("int",))
        elif op in (0x12, 0x13):  # ldc / ldc_w
            cp_idx = code[cur_pc + 1] if op == 0x12 else struct.unpack_from(">H", code, cur_pc + 1)[0]
            tag = cp.items[cp_idx - 1][0]
            if tag == 3:  # int
                st.append(("int",))
            else:
                st.append(("obj", cp.class_ref("java/lang/String")))
        elif op == 0x15 or (0x1A <= op <= 0x1D):  # iload*
            st.append(("int",))
        elif op == 0x19 or (0x2A <= op <= 0x2D):  # aload*
            slot = code[cur_pc + 1] if op == 0x19 else (op - 0x2A)
            vt = locs[slot] if slot < len(locs) else ("obj", fallback_obj_cp)
            if vt[0] not in ("obj", "null", "uninit"):
                vt = ("obj", fallback_obj_cp)
            st.append(vt)
        elif op == 0x2E:  # iaload
            pop_n(2)
            st.append(("int",))
        elif op == 0x32:  # aaload
            pop_n(2)
            st.append(("obj", fallback_obj_cp))
        elif op == 0x36 or (0x3B <= op <= 0x3E):  # istore*
            slot = code[cur_pc + 1] if op == 0x36 else (op - 0x3B)
            pop_n(1)
            if slot < len(locs):
                locs[slot] = ("int",)
        elif op == 0x3A or (0x4B <= op <= 0x4E):  # astore*
            slot = code[cur_pc + 1] if op == 0x3A else (op - 0x4B)
            val = st.pop() if st else ("null",)
            if slot < len(locs):
                locs[slot] = val
        elif op == 0x4F:  # iastore
            pop_n(3)
        elif op == 0x53:  # aastore
            pop_n(3)
        elif op == 0x57:  # pop
            pop_n(1)
        elif op == 0x59:  # dup
            if st:
                st.append(st[-1])
        elif op == 0x5F:  # swap
            if len(st) >= 2:
                st[-1], st[-2] = st[-2], st[-1]
        elif op in (0x60, 0x64, 0x68, 0x6C, 0x70):  # int binops
            pop_n(2)
            st.append(("int",))
        elif op == 0x74:  # ineg
            pop_n(1)
            st.append(("int",))
        elif op == 0x84:  # iinc
            slot = code[cur_pc + 1]
            if slot < len(locs):
                locs[slot] = ("int",)
        elif op in (0x9F, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4):  # if_icmp*
            pop_n(2)
        elif op in (0xC6, 0xC7):  # ifnull / ifnonnull
            pop_n(1)
        elif op == 0xB2:  # getstatic
            cp_idx = struct.unpack_from(">H", code, cur_pc + 1)[0]
            f_desc = resolve_field_desc(cp_idx)
            vt = _vtype_from_field_or_ret(cp, f_desc)
            if vt:
                st.append(vt)
        elif op == 0xB3:  # putstatic
            pop_n(1)
        elif op == 0xB4:  # getfield
            pop_n(1)
            cp_idx = struct.unpack_from(">H", code, cur_pc + 1)[0]
            f_desc = resolve_field_desc(cp_idx)
            vt = _vtype_from_field_or_ret(cp, f_desc)
            if vt:
                st.append(vt)
        elif op == 0xB5:  # putfield
            pop_n(2)
        elif op in (0xB6, 0xB7, 0xB8):  # invokevirtual, invokespecial, invokestatic
            cp_idx = struct.unpack_from(">H", code, cur_pc + 1)[0]
            m_name, m_desc = resolve_method_nat(cp_idx)
            n_args, ret_desc = _parse_method_desc(m_desc)
            pop_n(n_args)
            if op in (0xB6, 0xB7):
                recv = st.pop() if st else ("obj", fallback_obj_cp)
                if m_name == "<init>" and recv[0] == "uninit":
                    new_pc = recv[1]
                    # owner class index from methodref
                    m_raw = cp.items[cp_idx - 1]
                    _, owner_cls_idx, _ = struct.unpack(">BHH", m_raw)
                    init_obj: VType = ("obj", owner_cls_idx)
                    locs = [init_obj if x == ("uninit", new_pc) else x for x in locs]
                    st = [init_obj if x == ("uninit", new_pc) else x for x in st]
            ret_vt = _vtype_from_field_or_ret(cp, ret_desc)
            if ret_vt:
                st.append(ret_vt)
        elif op == 0xBB:  # new
            st.append(("uninit", cur_pc))
        elif op == 0xBC:  # newarray
            pop_n(1)
            st.append(("obj", cp.class_ref("[I")))
        elif op == 0xBD:  # anewarray
            pop_n(1)
            cp_idx = struct.unpack_from(">H", code, cur_pc + 1)[0]
            c_raw = cp.items[cp_idx - 1]
            _, name_idx = struct.unpack(">BH", c_raw)
            cls_name = cp.items[name_idx - 1][3:].decode("utf-8")
            arr_desc = cls_name if cls_name.startswith("[") else f"[L{cls_name};"
            st.append(("obj", cp.class_ref(arr_desc)))
        elif op == 0xBE:  # arraylength
            pop_n(1)
            st.append(("int",))
        elif op in (0xAC, 0xB0, 0xBF):
            pop_n(1)

        next_state = (tuple(locs), tuple(st))
        if target is not None:
            propagate(target, next_state)
        if not stops:
            propagate(cur_pc + length, next_state)

    # Build full_frame entries for all jump targets that have computed states
    sorted_targets = sorted(t for t in jump_targets if t in entry_states)
    if not sorted_targets:
        return None

    buf = bytearray()
    buf.extend(struct.pack(">H", len(sorted_targets)))
    prev_offset: Optional[int] = None

    for t_pc in sorted_targets:
        if prev_offset is None:
            offset_delta = t_pc
        else:
            offset_delta = t_pc - prev_offset - 1
        prev_offset = t_pc

        locs_t, st_t = entry_states[t_pc]
        # Trim trailing top locals if desired, or keep all locals
        buf.append(255)  # full_frame
        buf.extend(struct.pack(">HH", offset_delta, len(locs_t)))
        for lv in locs_t:
            buf.extend(_vtype_to_bytes(lv))
        buf.extend(struct.pack(">H", len(st_t)))
        for sv in st_t:
            buf.extend(_vtype_to_bytes(sv))

    return bytes(buf)
