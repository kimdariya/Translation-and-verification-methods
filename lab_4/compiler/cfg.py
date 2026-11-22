"""Построение CFG из линейного IR."""
from dataclasses import dataclass, field
from .ir import IRFunction, Instr


@dataclass
class BasicBlock:
    label: str
    instrs: list[Instr] = field(default_factory=list)
    preds: list["BasicBlock"] = field(default_factory=list)
    succs: list["BasicBlock"] = field(default_factory=list)


def build_cfg(fn: IRFunction) -> list[BasicBlock]:
    if not fn.instrs:
        return []

    # 1. лидеры
    leaders = {0}
    for i, ins in enumerate(fn.instrs):
        if ins.op == "LABEL":
            leaders.add(i)
        if ins.op in ("JMP", "BRZ", "RET") and i + 1 < len(fn.instrs):
            leaders.add(i + 1)

    leaders = sorted(leaders)

    # 2. блоки
    blocks: list[BasicBlock] = []
    label_to_block: dict[str, BasicBlock] = {}
    for idx, start in enumerate(leaders):
        end = leaders[idx + 1] if idx + 1 < len(leaders) else len(fn.instrs)
        chunk = fn.instrs[start:end]
        if chunk[0].op == "LABEL":
            label = str(chunk[0].dest)
            body = chunk[1:]                # саму метку не тащим в тело
        else:
            label = f"B{start}"
            body = chunk
        bb = BasicBlock(label=label, instrs=body)
        blocks.append(bb)
        label_to_block[label] = bb

    # 3. рёбра
    def idx_of(bb): return blocks.index(bb)

    for bb in blocks:
        term = bb.instrs[-1] if bb.instrs else None
        if term is None:
            i = idx_of(bb)
            if i + 1 < len(blocks):
                bb.succs.append(blocks[i + 1])
                blocks[i + 1].preds.append(bb)
            continue

        if term.op == "JMP":
            tgt = label_to_block[str(term.args[0])]
            bb.succs.append(tgt); tgt.preds.append(bb)
        elif term.op == "BRZ":
            tgt = label_to_block[str(term.args[1])]
            bb.succs.append(tgt); tgt.preds.append(bb)
            i = idx_of(bb)
            if i + 1 < len(blocks):
                nxt = blocks[i + 1]
                bb.succs.append(nxt); nxt.preds.append(bb)
        elif term.op == "RET":
            pass
        else:
            i = idx_of(bb)
            if i + 1 < len(blocks):
                nxt = blocks[i + 1]
                bb.succs.append(nxt); nxt.preds.append(bb)

    return blocks


def to_dot(blocks: list[BasicBlock], name="cfg") -> str:
    lines = [f'digraph {name} {{',
             '  rankdir=TB;',
             '  node [shape=box, fontname="monospace", fontsize=10];']
    for bb in blocks:
        body_lines = []
        for ins in bb.instrs:
            s = str(ins).replace("\\", "\\\\").replace('"', '\\"')
            body_lines.append(s)
        body = "\\l".join(body_lines)
        if body:
            body += "\\l"
        lines.append(f'  "{bb.label}" [label="{bb.label}:\\l{body}"];')
    for bb in blocks:
        for s in bb.succs:
            lines.append(f'  "{bb.label}" -> "{s.label}";')
    lines.append("}")
    return "\n".join(lines)