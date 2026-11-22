"""Сборка IR, оптимизация и анализ программы."""
import json
from pathlib import Path

from .ir import IRFunction
from .parser import parse_file
from .ast_to_ir import gen
from .cfg import build_cfg, to_dot as cfg_dot
from .passes import PassManager, ConstProp, Algebraic, DCE, CSE
from .regalloc import liveness, interference, greedy_coloring, to_dot as inter_dot


PASS_REGISTRY = {
    "const":     ConstProp,
    "algebraic": Algebraic,
    "dce":       DCE,
    "cse":       CSE,
}


def run_pipeline(src_path: str, opt: str, dump: str, fmt: str,
                 out: str | None, fn_name: str = "main", png: bool = False) -> dict:
    ast = parse_file(src_path)
    fn = IRFunction(fn_name, params=[])
    gen(ast, fn)

    ir_before = fn.to_text()
    n_instrs_before = len(fn.instrs)

    # снимок IR до оптимизаций: CFG и граф конфликтов «до»
    fn_before = IRFunction(fn_name, params=[], instrs=list(fn.instrs))
    blocks_before = build_cfg(fn_before)
    live_before = liveness(blocks_before)
    graph_before = interference(fn_before, live_before)
    colors_before = greedy_coloring(graph_before)

    enabled = [x.strip() for x in opt.split(",") if x.strip()]
    passes = [PASS_REGISTRY[x]() for x in enabled if x in PASS_REGISTRY]

    if passes:
        pm = PassManager(passes)
        fn = pm.run(fn)

    ir_after = fn.to_text()
    n_instrs_after = len(fn.instrs)

    blocks = build_cfg(fn)
    live = liveness(blocks)
    graph = interference(fn, live)
    colors = greedy_coloring(graph)
    n_colors = len(set(colors.values())) if colors else 0
    n_colors_before = len(set(colors_before.values())) if colors_before else 0

    # --- вывод в stdout ---
    print("=" * 60)
    print(f"Файл: {src_path}")
    print(f"Оптимизации: {enabled or 'нет'}")
    print("=" * 60)

    if dump in ("ir", "all"):
        print("\n--- IR до оптимизаций ---")
        print(ir_before)
        if passes:
            print("\n--- IR после оптимизаций ---")
            print(ir_after)

    if dump in ("cfg", "all"):
        print("\n--- CFG ---")
        for bb in blocks:
            preds = [p.label for p in bb.preds]
            succs = [s.label for s in bb.succs]
            print(f"  {bb.label}: preds={preds} succs={succs}")

    if dump in ("interference", "all"):
        print("\n--- Граф конфликтов (узлов: {}) ---".format(len(graph)))
        for n in sorted(graph.keys()):
            neigh = sorted(graph[n])
            print(f"  {n}: {neigh}")

    print("\n--- Раскраска ---")
    for t in sorted(colors.keys()):
        print(f"  {t} -> r{colors[t]}")

    print("\n--- Метрики ---")
    print(f"  Инструкций: {n_instrs_before} -> {n_instrs_after}")
    print(f"  Временных:  {len(graph)}")
    print(f"  Цветов:     {n_colors}")

    report = {
        "file": src_path,
        "passes": enabled,
        "n_instrs_before": n_instrs_before,
        "n_instrs_after": n_instrs_after,
        "n_temps": len(graph),
        "n_colors": n_colors,
        "n_colors_before": n_colors_before,
        "n_blocks_before": len(blocks_before),
        "n_blocks_after": len(blocks),
        "ir_before": ir_before,
        "ir_after": ir_after,
        "colors": colors,
    }

    # --- артефакты ---
    if out:
        op = Path(out)
        op.mkdir(parents=True, exist_ok=True)
        (op / f"{fn_name}.ir.before.txt").write_text(ir_before)
        if passes:
            (op / f"{fn_name}.ir.after.txt").write_text(ir_after)
        (op / f"{fn_name}.cfg.before.dot").write_text(
            cfg_dot(blocks_before, "cfg_before"))
        (op / f"{fn_name}.cfg.after.dot").write_text(
            cfg_dot(blocks, "cfg_after"))
        (op / f"{fn_name}.cfg.dot").write_text(cfg_dot(blocks))
        (op / f"{fn_name}.interference.before.dot").write_text(
            inter_dot(graph_before, colors_before, "interference_before"))
        (op / f"{fn_name}.interference.after.dot").write_text(
            inter_dot(graph, colors, "interference_after"))
        (op / f"{fn_name}.interference.dot").write_text(inter_dot(graph, colors))
        if fmt == "json":
            (op / f"{fn_name}.ir.json").write_text(
                json.dumps(fn.to_json(), indent=2, ensure_ascii=False))
            (op / f"{fn_name}.report.json").write_text(
                json.dumps(report, indent=2, ensure_ascii=False))
        print(f"\n[out] артефакты в {op}/")

        if png:
            render_png(op, fn_name)

    return report


def render_png(op: Path, fn_name: str):
    """Конвертация .dot -> .png через Graphviz (если установлен)."""
    import shutil
    import subprocess
    if shutil.which("dot") is None:
        print("[png] Graphviz (dot) не найден — .dot файлы созданы, PNG пропущен")
        return
    for stem in (f"{fn_name}.cfg.before", f"{fn_name}.cfg.after",
                 f"{fn_name}.interference.before", f"{fn_name}.interference.after"):
        src = op / f"{stem}.dot"
        if src.exists():
            subprocess.run(["dot", "-Tpng", str(src), "-o", str(op / f"{stem}.png")],
                           check=True)
            print(f"[png] {op / f'{stem}.png'}")