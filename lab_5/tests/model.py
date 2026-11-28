#!/usr/bin/env python3
"""
tests/model.py — параметризуемая explicit-state модель протокола взаимного исключения.

Источник: модель синхронизации из P08/P09 (N процессов и 1 бинарный семафор).
Параметры и ограничения:
  - n_procs: число процессов (по умолчанию 2; поддерживается масштабирование, напр. 3)
  - atomic_acquire: если True — захват семафора атомарен; если False — мутация с гонкой
  - allow_stutter: разрешать ли удержание состояния (моделирование без fairness)

Состояние: tuple(p1_state, ..., pN_state, sem), где sem in {0, 1}.
"""

from __future__ import annotations

from typing import Iterator

STATES = ("idle", "entering", "critical", "exiting")
State = tuple  # (proc_0, ..., proc_{N-1}, sem)


def initial(n_procs: int = 2) -> State:
    return tuple(["idle"] * n_procs + [0])


def _next_proc_transitions(
    state: str,
    sem: int,
    *,
    atomic_acquire: bool = True,
    allow_stutter: bool = True,
) -> list[tuple[str, int]]:
    """Возможные следующие состояния (next_proc_state, next_sem) для одного процесса."""
    if state == "idle":
        res = [("entering", sem)]
        if allow_stutter:
            res.insert(0, ("idle", sem))
        return res

    if state == "entering":
        if atomic_acquire:
            if sem == 0:
                return [("critical", 1)]
            return [("entering", sem)]
        else:
            # Мутация (баг гонки): проверка sem == 0 и установка sem = 1 разорваны
            if sem == 0:
                return [("critical", 0), ("critical", 1)]
            return [("entering", sem)]

    if state == "critical":
        res = [("exiting", 0)]
        if allow_stutter:
            res.insert(0, ("critical", sem))
        return res

    if state == "exiting":
        return [("idle", sem)]

    raise ValueError(f"Unknown state: {state}")


def nexts(
    s: State,
    *,
    atomic_acquire: bool = True,
    allow_stutter: bool = True,
) -> Iterator[State]:
    """Все возможные следующие состояния (асинхронный интерливинг)."""
    n_procs = len(s) - 1
    sem = s[-1]

    for idx in range(n_procs):
        cur = s[idx]
        for nxt_state, nxt_sem in _next_proc_transitions(
            cur,
            sem,
            atomic_acquire=atomic_acquire,
            allow_stutter=allow_stutter,
        ):
            nxt = list(s)
            nxt[idx] = nxt_state
            nxt[-1] = nxt_sem
            yield tuple(nxt)


# --- Предикаты над состоянием ---

def p1_idle(s: State) -> bool:
    return s[0] == "idle"


def p1_entering(s: State) -> bool:
    return s[0] == "entering"


def p1_critical(s: State) -> bool:
    return s[0] == "critical"


def p1_exiting(s: State) -> bool:
    return s[0] == "exiting"


def p2_entering(s: State) -> bool:
    return s[1] == "entering"


def p2_critical(s: State) -> bool:
    return s[1] == "critical"


def p2_exiting(s: State) -> bool:
    return s[1] == "exiting"


def sem_set(s: State) -> bool:
    return s[-1] == 1


def any_two_critical(s: State) -> bool:
    crit_count = sum(1 for st in s[:-1] if st == "critical")
    return crit_count >= 2