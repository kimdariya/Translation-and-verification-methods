"""Анализ живости, граф конфликтов, жадная раскраска."""
from .ir import IRFunction, Temp, Var
from .cfg import build_cfg, BasicBlock


def liveness(blocks: list[BasicBlock]) -> dict[str, tuple[set, set]]:
    """Возвращает {label: (live_in, live_out)}."""
    def uses_defs(bb: BasicBlock):
        uses, defs = set(), set()
        for ins in bb.instrs:
            for a in ins.args:
                if isinstance(a, (Temp, Var)) and str(a) not in defs:
                    uses.add(str(a))
            if isinstance(ins.dest, (Temp, Var)):
                defs.add(str(ins.dest))
        return uses, defs

    info: dict[str, list] = {}
    for bb in blocks:
        u, d = uses_defs(bb)
        info[bb.label] = [u, d, set(), set()]     # uses, defs, in, out

    changed = True
    while changed:
        changed = False
        for bb in reversed(blocks):
            u, d, lin, lout = info[bb.label]
            new_out = set()
            for s in bb.succs:
                new_out |= info[s.label][2]
            new_in = u | (new_out - d)
            if new_in != lin or new_out != lout:
                info[bb.label] = [u, d, new_in, new_out]
                changed = True

    return {k: (v[2], v[3]) for k, v in info.items()}


def interference(fn: IRFunction, live: dict[str, tuple[set, set]]) -> dict[str, set]:
    """Граф конфликтов: рёбра между одновременно живыми переменными."""
    graph: dict[str, set] = {}

    def add_node(n): graph.setdefault(n, set())
    def add_edge(a, b):
        if a == b: return
        add_node(a); add_node(b)
        graph[a].add(b); graph[b].add(a)

    for bb in build_cfg(fn):
        live_now = set(live[bb.label][1])
        for ins in reversed(bb.instrs):
            if isinstance(ins.dest, (Temp, Var)):
                d = str(ins.dest)
                add_node(d)
                for x in live_now:
                    if x != d:
                        add_edge(d, x)
                live_now.discard(d)
            for a in ins.args:
                if isinstance(a, (Temp, Var)):
                    live_now.add(str(a))
    return graph


def greedy_coloring(graph: dict[str, set], k: int = 8) -> dict[str, int]:
    """Жадная раскраска. Возвращает {node: color}."""
    colors: dict[str, int] = {}
    nodes = sorted(graph.keys(), key=lambda n: -len(graph[n]))
    for node in nodes:
        used = {colors[n] for n in graph[node] if n in colors}
        for c in range(k):
            if c not in used:
                colors[node] = c
                break
    return colors


def to_dot(graph: dict[str, set],
           colors: dict[str, int] | None = None,
           name="interference") -> str:
    palette = ["#4d6bfe","#ffd166","#06d6a0","#ef476f",
               "#118ab2","#8338ec","#fb5607","#a8dadc"]
    lines = [f'graph {name} {{',
             '  node [shape=circle, fontname="monospace"];']
    for n in graph:
        c = palette[colors[n] % len(palette)] if colors and n in colors else "white"
        lines.append(f'  "{n}" [style=filled, fillcolor="{c}"];')
    seen = set()
    for n, ns in graph.items():
        for m in ns:
            key = tuple(sorted([n, m]))
            if key in seen: continue
            seen.add(key)
            lines.append(f'  "{n}" -- "{m}";')
    lines.append("}")
    return "\n".join(lines)