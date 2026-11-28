#!/usr/bin/env python3
"""
tests/properties.py — 8 подписанных свойств (3 Safety, 2 Liveness, 3 CTL).

Синхронизировано с REPORT.md и theory/theory.md:
  P1–P3: Safety (LTL)
  P4–P5: Liveness / Response (LTL)
  P6:    CTL EF (истинная экзистенциальная -> свидетель)
  P7:    CTL AG -> AF (усиленная CTL-живость)
  P8:    CTL EG (ложная экзистенциальная -> обоснование отсутствия пути/цикла)
"""

from __future__ import annotations

import model as M


def build() -> list[dict]:
    return [
        # ===== Safety (3 свойства) =====
        {
            "id": "P1",
            "name": "safety_mutex",
            "kind": "safety_inv",
            "type_label": "Safety (LTL)",
            "text": "Взаимное исключение: p1 и p2 не находятся в critical одновременно",
            "formula": "G !(p1.critical & p2.critical)",
            "cond": lambda s: not M.any_two_critical(s),
        },
        {
            "id": "P2",
            "name": "safety_sem",
            "kind": "safety_trans",
            "type_label": "Safety (LTL)",
            "text": "Семафор освобождается корректно: при sem=1 на следующем шаге sem=1 или процесс в exiting",
            "formula": "G (sem=1 -> X (sem=1 | p1.exiting | p2.exiting))",
            "trans": lambda s, ns: (not M.sem_set(s))
            or (M.sem_set(ns) or M.p1_exiting(ns) or M.p2_exiting(ns)),
        },
        {
            "id": "P3",
            "name": "safety_exit",
            "kind": "safety_trans",
            "type_label": "Safety (LTL)",
            "text": "Выход p1 из critical происходит только в critical или exiting",
            "formula": "G (p1.critical -> X (p1.critical | p1.exiting))",
            "trans": lambda s, ns: (not M.p1_critical(s))
            or (M.p1_critical(ns) or M.p1_exiting(ns)),
        },

        # ===== Liveness (2 свойства) =====
        {
            "id": "P4",
            "name": "live_p1",
            "kind": "liveness_response",
            "type_label": "Liveness (LTL)",
            "text": "Отзывчивость p1: попав в entering, p1 когда-нибудь достигает critical",
            "formula": "G (p1.entering -> F p1.critical)",
            "premise": M.p1_entering,
            "target": M.p1_critical,
        },
        {
            "id": "P5",
            "name": "live_p2",
            "kind": "liveness_response",
            "type_label": "Liveness (LTL)",
            "text": "Отзывчивость p2: попав в entering, p2 когда-нибудь достигает critical",
            "formula": "G (p2.entering -> F p2.critical)",
            "premise": M.p2_entering,
            "target": M.p2_critical,
        },

        # ===== CTL (3 свойства: EF, AG->AF, ложная EG) =====
        {
            "id": "P6",
            "name": "ctl_ef_p1",
            "kind": "ctl_ef",
            "type_label": "CTL (existential)",
            "text": "Достижимость critical для p1: существует путь, где p1 входит в critical",
            "formula": "EF (p1.critical)",
            "target": M.p1_critical,
        },
        {
            "id": "P7",
            "name": "ctl_ag_af_p1",
            "kind": "ctl_ag_af",
            "type_label": "CTL (universal)",
            "text": "Усиленная живость p1: из любого состояния entering на всех путях достигается critical",
            "formula": "AG (p1.entering -> AF p1.critical)",
            "premise": M.p1_entering,
            "target": M.p1_critical,
        },
        {
            "id": "P8",
            "name": "ctl_eg_both_crit",
            "kind": "ctl_eg",
            "type_label": "CTL (existential, false)",
            "text": "Ложная EG: существует бесконечный путь, на котором оба процесса всегда в critical",
            "formula": "EG (p1.critical & p2.critical)",
            "target": M.any_two_critical,
        },
    ]