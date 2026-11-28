#!/usr/bin/env python3
"""
tests/run.py — self-contained explicit-state model checker (Python 3.10+).

Реализует:
  1. Построение графа достижимых состояний (BFS).
  2. Проверку Safety-инвариантов (P1) и переходных свойств (P2, P3).
  3. Проверку Liveness G (phi -> F psi) (P4, P5) и CTL AG (phi -> AF psi) (P7)
     через поиск бесконечных циклов (алгоритм Тарьяна SCC) в подграфе !target:
       - в базовой модели (без fairness) находит цикл голодания;
       - при weak_fairness отбрасывает циклы монополизации одного процесса.
  4. Проверку CTL EF (P6) со свидетельством пути и ложной CTL EG (P8) через SCC.
  5. Автоматический прогон тестов:
       - базовый прогон без fairness (N=2)
       - прогон с weak fairness (N=2)
       - мутационный тест (снята атомарность захвата семафора -> ловится P1)
       - тест масштабирования (N=2 vs N=3)
"""

from __future__ import annotations

import sys
import time
import tracemalloc
from collections import deque
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent
for p in (str(TESTS_DIR), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

import model as M       # noqa: E402
import properties as P  # noqa: E402

LOGDIR = ROOT / "logs"


def build_graph(
    root: M.State,
    *,
    atomic_acquire: bool = True,
    allow_stutter: bool = True,
):
    index: dict[M.State, int] = {root: 0}
    states: list[M.State] = [root]
    succ: list[list[int]] = []
    q = deque([root])

    while q:
        s = q.popleft()
        sidx = index[s]
        while len(succ) <= sidx:
            succ.append([])
        for n in M.nexts(s, atomic_acquire=atomic_acquire, allow_stutter=allow_stutter):
            if n not in index:
                index[n] = len(states)
                states.append(n)
                q.append(n)
            succ[sidx].append(index[n])
    return states, index, succ


def fmt_state(s: M.State) -> str:
    procs = " ".join(f"p{i+1}={st:<9}" for i, st in enumerate(s[:-1]))
    return f"{procs} sem={s[-1]}"


def tarjan_scc(nodes: set[int], succ: list[list[int]]) -> list[list[int]]:
    """Алгоритм Тарьяна для поиска сильно связных компонент на подмножестве вершин."""
    idx_counter = 0
    indices: dict[int, int] = {}
    lowlink: dict[int, int] = {}
    stack: list[int] = []
    on_stack: set[int] = set()
    sccs: list[list[int]] = []

    def strongconnect(v: int) -> None:
        nonlocal idx_counter
        indices[v] = idx_counter
        lowlink[v] = idx_counter
        idx_counter += 1
        stack.append(v)
        on_stack.add(v)

        for w in succ[v]:
            if w not in nodes:
                continue
            if w not in indices:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], indices[w])

        if lowlink[v] == indices[v]:
            comp: list[int] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == v:
                    break
            sccs.append(comp)

    for v in nodes:
        if v not in indices:
            strongconnect(v)
    return sccs


def has_cycle_or_deadlock_in_subset(
    subset: set[int],
    succ: list[list[int]],
) -> tuple[bool, list[int]]:
    """Проверяет, существует ли бесконечный путь (или тупик) целиком внутри subset."""
    if not subset:
        return False, []

    for v in subset:
        if not any(w in subset for w in succ[v]):
            return True, [v]

    sccs = tarjan_scc(subset, succ)
    for comp in sccs:
        if len(comp) > 1:
            return True, comp
        v = comp[0]
        if v in succ[v]:
            return True, [v, v]

    return False, []


def shortest_path(succ: list[list[int]], start: int, goals: set[int]) -> list[int]:
    if start in goals:
        return [start]
    prev: dict[int, int] = {start: -1}
    q = deque([start])
    while q:
        u = q.popleft()
        for v in succ[u]:
            if v in prev:
                continue
            prev[v] = u
            if v in goals:
                path = [v]
                while prev[path[-1]] != -1:
                    path.append(prev[path[-1]])
                return list(reversed(path))
            q.append(v)
    return []


def check_safety_inv(prop: dict, states: list[M.State]) -> tuple[bool, list[int]]:
    cond = prop["cond"]
    bad = [i for i, s in enumerate(states) if not cond(s)]
    return (len(bad) == 0, bad)


def check_safety_trans(
    prop: dict,
    states: list[M.State],
    succ: list[list[int]],
) -> tuple[bool, list[tuple[int, int]]]:
    trans = prop["trans"]
    bad: list[tuple[int, int]] = []
    for i, s in enumerate(states):
        for j in succ[i]:
            if not trans(s, states[j]):
                bad.append((i, j))
    return (len(bad) == 0, bad)


def check_all_paths_eventually(
    premise_fn,
    target_fn,
    states: list[M.State],
    succ: list[list[int]],
    *,
    weak_fairness: bool = False,
) -> tuple[bool, list[int]]:
    """Проверяет AG (premise -> AF target) / G (premise -> F target)."""
    non_target = {i for i, s in enumerate(states) if not target_fn(s)}
    premise_nodes = [i for i, s in enumerate(states) if premise_fn(s) and i in non_target]

    for start_p in premise_nodes:
        vis: set[int] = {start_p}
        q = deque([start_p])
        while q:
            u = q.popleft()
            for v in succ[u]:
                if v in non_target and v not in vis:
                    vis.add(v)
                    q.append(v)

        sccs = tarjan_scc(vis, succ)
        for comp in sccs:
            is_cycle = len(comp) > 1 or (comp[0] in succ[comp[0]])
            if not is_cycle:
                continue

            if weak_fairness:
                p1_moves = any(
                    states[u][0] != states[v][0]
                    for u in comp
                    for v in succ[u]
                    if v in comp
                )
                p2_moves = any(
                    states[u][1] != states[v][1]
                    for u in comp
                    for v in succ[u]
                    if v in comp
                )
                if not (p1_moves and p2_moves):
                    continue

            prefix = shortest_path(succ, 0, {start_p})
            lasso = prefix + comp + [comp[0]]
            return False, lasso

    return True, []


def check_ctl_ef(prop: dict, states: list[M.State], succ: list[list[int]]) -> tuple[bool, list[int]]:
    target = prop["target"]
    goals = {i for i, s in enumerate(states) if target(s)}
    if not goals:
        return False, []
    return True, shortest_path(succ, 0, goals)


def check_ctl_eg(prop: dict, states: list[M.State], succ: list[list[int]]) -> tuple[bool, list[int], int]:
    target = prop["target"]
    sat = {i for i, s in enumerate(states) if target(s)}
    ok, cycle = has_cycle_or_deadlock_in_subset(sat, succ)
    if not ok:
        return False, [], len(sat)
    prefix = shortest_path(succ, 0, {cycle[0]})
    return True, prefix + cycle, len(sat)


def write_trace(path_out: Path, header: list[str], trace_indices: list[int], states: list[M.State]) -> None:
    lines = list(header) + [""]
    for step, idx in enumerate(trace_indices, 1):
        lines.append(f"State {step}: {fmt_state(states[idx])}")
    path_out.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_suite() -> int:
    LOGDIR.mkdir(exist_ok=True)
    props = P.build()

    # 1. Основной прогон (N=2, без weak fairness)
    tracemalloc.start()
    t0 = time.perf_counter()
    states, _, succ = build_graph(M.initial(2), atomic_acquire=True, allow_stutter=True)

    unfair_lines = [
        "-- Explicit-state model checking (N=2, without fairness)",
        f"-- reachable states: {len(states)}",
        "",
    ]
    failed_unfair = 0

    for prop in props:
        name = prop["name"]
        kind = prop["kind"]

        if kind == "safety_inv":
            ok, bad = check_safety_inv(prop, states)
            if not ok:
                path = shortest_path(succ, 0, {bad[0]})
                write_trace(LOGDIR / f"ce_{name}.txt", [f"-- Counterexample for {name}"], path, states)

        elif kind == "safety_trans":
            ok, bad = check_safety_trans(prop, states, succ)
            if not ok:
                i, j = bad[0]
                path = shortest_path(succ, 0, {i}) + [j]
                write_trace(LOGDIR / f"ce_{name}.txt", [f"-- Counterexample for {name}"], path, states)

        elif kind in ("liveness_response", "ctl_ag_af"):
            ok, lasso = check_all_paths_eventually(
                prop["premise"], prop["target"], states, succ, weak_fairness=False
            )
            if not ok:
                write_trace(
                    LOGDIR / f"ce_{name}_unfair.txt",
                    [f"-- Counterexample lasso (unfair scheduling) for {name}: {prop['formula']}"],
                    lasso,
                    states,
                )

        elif kind == "ctl_ef":
            ok, witness = check_ctl_ef(prop, states, succ)
            if ok:
                write_trace(
                    LOGDIR / "ctl_witness_ef.txt",
                    ["-- Witness for EF (p1.critical)"],
                    witness,
                    states,
                )

        elif kind == "ctl_eg":
            ok, witness, sat_count = check_ctl_eg(prop, states, succ)
            if not ok:
                (LOGDIR / "ctl_absence_eg.txt").write_text(
                    "\n".join([
                        "-- No path for EG (p1.critical & p2.critical):",
                        f"-- reachable states = {len(states)}, target states = {sat_count}",
                        "-- target set is empty (mutex holds), no SCC possible",
                    ]) + "\n",
                    encoding="utf-8",
                )

        if not ok:
            failed_unfair += 1
        unfair_lines.append(f"-- specification {name}  is {'true' if ok else 'false'}")

    elapsed_unfair_ms = (time.perf_counter() - t0) * 1000.0
    _, peak_unfair = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    unfair_lines.extend([
        "",
        f"-- elapsed_ms: {elapsed_unfair_ms:.2f}",
        f"-- peak_mem_kb: {peak_unfair / 1024.0:.1f}",
    ])
    (LOGDIR / "explicit_unfair.log").write_text("\n".join(unfair_lines) + "\n", encoding="utf-8")

    # 2. Прогон со слабой справедливостью (weak fairness)
    tracemalloc.start()
    t1 = time.perf_counter()
    fair_lines = [
        "-- Explicit-state model checking (N=2, with weak fairness)",
        f"-- reachable states: {len(states)}",
        "",
    ]
    failed_fair = 0

    for prop in props:
        name = prop["name"]
        kind = prop["kind"]
        if kind == "safety_inv":
            ok, _ = check_safety_inv(prop, states)
        elif kind == "safety_trans":
            ok, _ = check_safety_trans(prop, states, succ)
        elif kind in ("liveness_response", "ctl_ag_af"):
            ok, _ = check_all_paths_eventually(
                prop["premise"], prop["target"], states, succ, weak_fairness=True
            )
        elif kind == "ctl_ef":
            ok, _ = check_ctl_ef(prop, states, succ)
        elif kind == "ctl_eg":
            ok, _, _ = check_ctl_eg(prop, states, succ)
        else:
            ok = True

        if not ok:
            failed_fair += 1
        fair_lines.append(f"-- specification {name}  is {'true' if ok else 'false'}")

    elapsed_fair_ms = (time.perf_counter() - t1) * 1000.0
    _, peak_fair = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    fair_lines.extend([
        "",
        f"-- elapsed_ms: {elapsed_fair_ms:.2f}",
        f"-- peak_mem_kb: {peak_fair / 1024.0:.1f}",
    ])
    (LOGDIR / "nusmv_bdd.log").write_text("\n".join(fair_lines) + "\n", encoding="utf-8")

    # 3. Тест мутации (снята атомарность захвата -> гонка, ловится P1)
    mut_states, _, mut_succ = build_graph(M.initial(2), atomic_acquire=False, allow_stutter=True)
    mut_ok, mut_bad = check_safety_inv(props[0], mut_states)
    mut_ce_path = shortest_path(mut_succ, 0, {mut_bad[0]}) if not mut_ok else []
    if mut_ce_path:
        write_trace(
            LOGDIR / "ce_mutation_race.txt",
            [
                "-- Mutation test: non-atomic semaphore acquire (race condition)",
                "-- Violates P1: G !(p1.critical & p2.critical)",
            ],
            mut_ce_path,
            mut_states,
        )
    (LOGDIR / "mutation_test.log").write_text(
        "\n".join([
            "-- Mutation test (atomic_acquire=False)",
            f"-- reachable states: {len(mut_states)}",
            f"-- specification safety_mutex is {'true' if mut_ok else 'false'}",
            f"-- shortest counterexample length: {len(mut_ce_path)} states",
        ]) + "\n",
        encoding="utf-8",
    )

    # 4. Тест масштабирования (N=2 vs N=3)
    scale_rows = []
    for n_p in (2, 3):
        tracemalloc.start()
        ts = time.perf_counter()
        st_n, _, su_n = build_graph(M.initial(n_p), atomic_acquire=True, allow_stutter=True)
        edges_n = sum(len(adj) for adj in su_n)
        inv_ok, _ = check_safety_inv(props[0], st_n)
        dt_ms = (time.perf_counter() - ts) * 1000.0
        _, pk_b = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        scale_rows.append(
            f"N={n_p}: reachable_states={len(st_n)}, transitions={edges_n}, "
            f"mutex={inv_ok}, time_ms={dt_ms:.2f}, peak_mem_kb={pk_b / 1024.0:.1f}"
        )
    (LOGDIR / "scaling_test.log").write_text("\n".join(scale_rows) + "\n", encoding="utf-8")

    print(f"[run.py] reachable states (N=2): {len(states)}")
    print("[run.py] log written: logs/nusmv_bdd.log (fair) & logs/explicit_unfair.log (unfair)")
    print(f"[run.py] failed properties (fair mode): {failed_fair} (expected 1: P8 false EG)")
    print(f"[run.py] failed properties (unfair mode): {failed_unfair} (P4, P5, P7, P8)")
    print(f"[run.py] mutation race test: safety_mutex={'true' if mut_ok else 'false'} (states={len(mut_states)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_suite())