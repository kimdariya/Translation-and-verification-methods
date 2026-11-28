#!/usr/bin/env python3
"""
tests/test_suity.py — полный набор тестов для HW5 (модель взаимного исключения).

Покрывает:
  1. Малый размер модели (N = 1): базовый проход, отсутствие гонок, достижимость critical.
  2. Базовый размер (N = 2): 15 достижимых состояний, выполнение safety (P1-P3),
     поведение liveness/CTL при unfair и weak_fairness.
  3. Масштабирование (N = 1, 2, 3): рост состояний и переходов, сохранение safety.
  4. Мутационные тесты:
       - мутация 1: неатомарный захват семафора (race condition -> ломает P1)
       - мутация 2: забытое освобождение семафора при выходе (sem остается 1 -> блокирует вход)
  5. Эксперимент с опциями уменьшения пространства состояний / редукции:
       - сравнение allow_stutter=True vs allow_stutter=False в Python-модели
       - запуск Spin с POR (по умолчанию), -DNOREDUCE и -DBITSTATE (если установлены spin и gcc)
"""

from __future__ import annotations

from collections import deque
from io import StringIO
import shutil
import subprocess
import sys
import time
import tracemalloc
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent
for p in (str(TESTS_DIR), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

import model as M       # noqa: E402
import properties as P  # noqa: E402
import run as R         # noqa: E402

LOGDIR = ROOT / "logs"


def nexts_no_release_mutation(
    s: M.State,
    *,
    allow_stutter: bool = True,
):
    """Мутация 2: при выходе из critical семафор остается занятым (sem = 1)."""
    n_procs = len(s) - 1
    sem = s[-1]

    for idx in range(n_procs):
        cur = s[idx]
        if cur == "critical":
            nxt = list(s)
            nxt[idx] = "exiting"
            nxt[-1] = 1
            yield tuple(nxt)
            if allow_stutter:
                yield s
            continue

        if cur == "exiting":
            nxt = list(s)
            nxt[idx] = "idle"
            nxt[-1] = sem
            yield tuple(nxt)
            continue

        for nxt_state, nxt_sem in M._next_proc_transitions(
            cur,
            sem,
            atomic_acquire=True,
            allow_stutter=allow_stutter,
        ):
            nxt = list(s)
            nxt[idx] = nxt_state
            nxt[-1] = nxt_sem
            yield tuple(nxt)


def build_custom_graph(root: M.State, step_fn):
    index: dict[M.State, int] = {root: 0}
    states: list[M.State] = [root]
    succ: list[list[int]] = []
    q = deque([root])

    while q:
        s = q.popleft()
        sidx = index[s]
        while len(succ) <= sidx:
            succ.append([])
        for n in step_fn(s):
            if n not in index:
                index[n] = len(states)
                states.append(n)
                q.append(n)
            succ[sidx].append(index[n])
    return states, index, succ


class HW5FullTestSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        LOGDIR.mkdir(exist_ok=True)
        cls.props = {p["name"]: p for p in P.build()}

    def test_01_small_model_n1(self) -> None:
        """Малый размер N=1: быстрый полный обход, safety истинна, critical достижима."""
        states, _, succ = R.build_graph(M.initial(1), atomic_acquire=True, allow_stutter=False)
        self.assertGreater(len(states), 0)
        self.assertLessEqual(len(states), 8)
        ok_ef, witness = R.check_ctl_ef(self.props["ctl_ef_p1"], states, succ)
        self.assertTrue(ok_ef)
        self.assertGreaterEqual(len(witness), 3)

    def test_02_base_model_n2_fair_and_unfair(self) -> None:
        """Базовый размер N=2: 15 достижимых состояний, P1-P3 истинны, P4/P5/P7 меняются с fairness."""
        states, _, succ = R.build_graph(M.initial(2), atomic_acquire=True, allow_stutter=True)
        self.assertEqual(len(states), 15)

        for name in ("safety_mutex", "safety_sem", "safety_exit"):
            prop = self.props[name]
            if prop["kind"] == "safety_inv":
                ok, _ = R.check_safety_inv(prop, states)
            else:
                ok, _ = R.check_safety_trans(prop, states, succ)
            self.assertTrue(ok, f"{name} должен выполняться")

        for name in ("live_p1", "live_p2", "ctl_ag_af_p1"):
            prop = self.props[name]
            ok_unfair, _ = R.check_all_paths_eventually(
                prop["premise"], prop["target"], states, succ, weak_fairness=False
            )
            ok_fair, _ = R.check_all_paths_eventually(
                prop["premise"], prop["target"], states, succ, weak_fairness=True
            )
            self.assertFalse(ok_unfair, f"{name} должен падать без fairness")
            self.assertTrue(ok_fair, f"{name} должен выполняться при weak_fairness")

        ok_eg, _, sat_cnt = R.check_ctl_eg(self.props["ctl_eg_both_crit"], states, succ)
        self.assertFalse(ok_eg)
        self.assertEqual(sat_cnt, 0)

    def test_03_scaling_n1_to_n3(self) -> None:
        """Масштабирование N=1 -> N=2 -> N=3: монотонный рост числа состояний и переходов."""
        counts: list[tuple[int, int, int]] = []
        for n_p in (1, 2, 3):
            st, _, su = R.build_graph(M.initial(n_p), atomic_acquire=True, allow_stutter=True)
            edges = sum(len(adj) for adj in su)
            inv_ok, _ = R.check_safety_inv(self.props["safety_mutex"], st)
            self.assertTrue(inv_ok)
            counts.append((n_p, len(st), edges))

        self.assertLess(counts[0][1], counts[1][1])
        self.assertLess(counts[1][1], counts[2][1])
        self.assertLess(counts[0][2], counts[1][2])
        self.assertLess(counts[1][2], counts[2][2])

    def test_04_mutation_race_condition(self) -> None:
        """Мутация 1: неатомарный захват семафора нарушает safety_mutex."""
        mut_states, _, mut_succ = R.build_graph(M.initial(2), atomic_acquire=False, allow_stutter=True)
        ok, bad = R.check_safety_inv(self.props["safety_mutex"], mut_states)
        self.assertFalse(ok)
        self.assertGreater(len(bad), 0)
        ce = R.shortest_path(mut_succ, 0, {bad[0]})
        self.assertGreater(len(ce), 0)

    def test_05_mutation_forgotten_release(self) -> None:
        """Мутация 2: после выхода p1 без сброса sem=1 процесс p2 не может войти в critical."""
        states, index, succ = build_custom_graph(
            M.initial(2),
            lambda s: nexts_no_release_mutation(s, allow_stutter=False),
        )
        leaked_state: M.State = ("idle", "entering", 1)
        self.assertIn(leaked_state, index)
        start_idx = index[leaked_state]

        # Проверяем, что из состояния ("idle", "entering", 1) процесс p2 не достигает critical
        visited: set[int] = {start_idx}
        q = deque([start_idx])
        reached_p2_crit = False
        while q:
            u = q.popleft()
            if states[u][1] == "critical":
                reached_p2_crit = True
                break
            for v in succ[u]:
                if v not in visited:
                    visited.add(v)
                    q.append(v)

        self.assertFalse(reached_p2_crit)

    def test_06_state_reduction_stutter_and_spin_options(self) -> None:
        """Эксперимент с опциями редукции: allow_stutter и флаги Spin (POR / -DNOREDUCE / -DBITSTATE)."""
        st_full, _, su_full = R.build_graph(M.initial(2), atomic_acquire=True, allow_stutter=True)
        st_nostut, _, su_nostut = R.build_graph(M.initial(2), atomic_acquire=True, allow_stutter=False)
        edges_full = sum(len(a) for a in su_full)
        edges_nostut = sum(len(a) for a in su_nostut)
        self.assertLessEqual(len(st_nostut), len(st_full))
        self.assertLess(edges_nostut, edges_full)

        pml = ROOT / "spin" / "mutex.pml"
        spin_bin = shutil.which("spin")
        gcc_bin = shutil.which("gcc")
        if spin_bin and gcc_bin and pml.exists():
            work_dir = LOGDIR / "_spin_opt_check"
            work_dir.mkdir(exist_ok=True)
            try:
                subprocess.run([spin_bin, "-a", str(pml)], cwd=work_dir, check=True, capture_output=True)
                variants = {
                    "por_default": [],
                    "no_por": ["-DNOREDUCE"],
                    "bitstate": ["-DBITSTATE"],
                }
                summary_lines = ["-- Spin reduction options comparison (safety_mutex)"]
                for label, flags in variants.items():
                    pan_bin = work_dir / f"pan_{label}"
                    subprocess.run(
                        [gcc_bin, "-O2", *flags, "-o", str(pan_bin), str(work_dir / "pan.c")],
                        cwd=work_dir,
                        check=True,
                        capture_output=True,
                    )
                    t0 = time.perf_counter()
                    proc = subprocess.run(
                        [str(pan_bin), "-a", "-N", "safety_mutex"],
                        cwd=work_dir,
                        capture_output=True,
                        text=True,
                    )
                    dt_ms = (time.perf_counter() - t0) * 1000.0
                    states_line = next(
                        (ln.strip() for ln in proc.stdout.splitlines() if "states, stored" in ln or "states" in ln),
                        "n/a",
                    )
                    summary_lines.append(f"{label} ({' '.join(flags) or 'default'}): {dt_ms:.2f} ms | {states_line}")
                (LOGDIR / "spin_reduction_options.log").write_text(
                    "\n".join(summary_lines) + "\n", encoding="utf-8"
                )
            finally:
                shutil.rmtree(work_dir, ignore_errors=True)


def run_and_log() -> int:
    LOGDIR.mkdir(exist_ok=True)
    tracemalloc.start()
    t0 = time.perf_counter()

    loader = unittest.TestLoader()
    suite = loader.loadTestsFromTestCase(HW5FullTestSuite)
    buf = StringIO()
    runner = unittest.TextTestRunner(stream=buf, verbosity=2)
    result = runner.run(suite)

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    report_text = (
        f"-- HW5 Full Test Suite\n"
        f"-- tests_run: {result.testsRun}, failures: {len(result.failures)}, errors: {len(result.errors)}\n"
        f"-- elapsed_ms: {elapsed_ms:.2f}, peak_mem_kb: {peak_bytes / 1024.0:.1f}\n\n"
        f"{buf.getvalue()}"
    )
    (LOGDIR / "test_suite.log").write_text(report_text, encoding="utf-8")
    print(report_text.strip())
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(run_and_log())
