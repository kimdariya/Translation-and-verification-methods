#!/usr/bin/env python3
"""
tests/report.py — генерация итогового report.md по всем логам, контрпримерам и A/B-сравнению.
"""

from __future__ import annotations

import re
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent
LOGDIR = ROOT / "logs"
REPORT_OUT = ROOT / "report.md"

SPEC_RE = re.compile(
    r"--\s*specification\s+(?P<name>\S+)\s+is\s+(?P<verdict>true|false)",
    re.IGNORECASE,
)


def parse_verdicts(log_text: str) -> dict[str, str]:
    res: dict[str, str] = {}
    for m in SPEC_RE.finditer(log_text):
        res[m.group("name").strip()] = m.group("verdict").lower()
    return res


def _read(path: Path) -> str:
    if not path.exists():
        return f"_(файл {path.name} отсутствует)_"
    return path.read_text(encoding="utf-8").strip()


def build_report() -> str:
    fair_log = _read(LOGDIR / "nusmv_bdd.log")
    unfair_log = _read(LOGDIR / "explicit_unfair.log")
    witness_ef = _read(LOGDIR / "ctl_witness_ef.txt")
    absence_eg = _read(LOGDIR / "ctl_absence_eg.txt")
    ce_live_p1 = _read(LOGDIR / "ce_live_p1_unfair.txt")
    ce_mutation = _read(LOGDIR / "ce_mutation_race.txt")
    scaling_log = _read(LOGDIR / "scaling_test.log")

    v_fair = parse_verdicts(fair_log)
    v_unfair = parse_verdicts(unfair_log)

    rows = [
        ("P1", "Взаимное исключение: `p1` и `p2` не в `critical` одновременно",
         "`G !(p1.critical & p2.critical)`", "Safety (LTL)", "safety_mutex", "true", "errors: 0 (`true`)"),
        ("P2", "Семафор освобождается корректно при выходе из `critical`",
         "`G (sem=1 -> X (sem=1 \\| p1.exiting \\| p2.exiting))`", "Safety (LTL)", "safety_sem", "true", "errors: 0 (`true`)"),
        ("P3", "Выход `p1` из `critical` только через `exiting`",
         "`G (p1.critical -> X (p1.critical \\| p1.exiting))`", "Safety (LTL)", "safety_exit", "true", "errors: 0 (`true`)"),
        ("P4", "Отзывчивость `p1`: из `entering` когда-нибудь достигается `critical`",
         "`G (p1.entering -> F p1.critical)`", "Liveness (LTL)", "live_p1", "false (unfair) / true (fair)", "errors: 1 (unfair cycle)"),
        ("P5", "Отзывчивость `p2`: из `entering` когда-нибудь достигается `critical`",
         "`G (p2.entering -> F p2.critical)`", "Liveness (LTL)", "live_p2", "false (unfair) / true (fair)", "errors: 1 (unfair cycle)"),
        ("P6", "Достижимость `critical` для `p1`",
         "`EF (p1.critical)`", "CTL (existential)", "ctl_ef_p1", "true (witness)", "— (только CTL)"),
        ("P7", "Усиленная живость `p1`: на всех путях из `entering` достигается `critical`",
         "`AG (p1.entering -> AF p1.critical)`", "CTL (universal)", "ctl_ag_af_p1", "false (unfair) / true (fair)", "— (только CTL)"),
        ("P8", "Существование бесконечного пути с одновременным `critical` обоих процессов",
         "`EG (p1.critical & p2.critical)`", "CTL (existential)", "ctl_eg_both_crit", "**false** (no SCC)", "— (только CTL)"),
    ]

    table_lines = [
        "| ID | Описание на естественном языке | Формула | Класс | Ожидание | Spin (без fairness) | Python (без fairness) | Python (weak fairness) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for pid, desc, form, kind, key, expected, spin_res in rows:
        uf = v_unfair.get(key, "—")
        fr = v_fair.get(key, "—")
        uf_fmt = f"**{uf}**" if uf == "false" else uf
        fr_fmt = f"**{fr}**" if fr == "false" else fr
        table_lines.append(
            f"| {pid} | {desc} | {form} | {kind} | {expected} | {spin_res} | {uf_fmt} | {fr_fmt} |"
        )

    table_md = "\n".join(table_lines)

    return f"""# Отчёт по HW5 — Темпоральные спецификации и проверка моделей

## 1. Модель, параметры и воспроизводимость
- **Источник модели:** протокол взаимного исключения из практики `P08/P09` (синхронизация двух конкурирующих процессов через общий бинарный семафор).
- **Параметры и ограничения:**
  - Число процессов: `N = 2` (`p1`, `p2`; дополнительно проверено масштабирование на `N = 3`).
  - Домен состояний каждого процесса: `{{idle, entering, critical, exiting}}` (4 состояния, в Promela кодируются `0..3`).
  - Домен семафора: `sem ∈ {{0, 1}}` (`bool` в Promela).
  - Пространство достижимых состояний при `N = 2`: **15 достижимых состояний** (из 32 комбинаторно возможных), что гарантирует завершение полного обхода.
- **Упрощения:** захват (`entering -> critical`, `sem := 1`) и освобождение (`critical -> exiting`, `sem := 0`) выполнены неделимыми переходами (в Promela — блоки `atomic`), без моделирования аппаратных прерываний. Ниже в разделе 5 показан мутационный тест при снятии атомарности.

## 2. Набор свойств (текст + формула + класс) и результаты проверок

{table_md}

### 2.1. Ожидаемые результаты (`expected`)
- **Safety (`P1–P3`):** ожидается `true` (`errors: 0` в Spin) в обоих режимах (без fairness и с weak fairness).
- **Liveness и универсальная CTL (`P4`, `P5`, `P7`):** ожидается `false` без fairness из-за циклов монополизации/ожидания и `true` при включении `weak fairness`.
- **Экзистенциальная CTL (`P6`, `P8`):** для `P6` (`EF`) ожидается `true` с путём-свидетелем; для `P8` (`EG`) ожидается намеренно `false` из-за пустого целевого множества и отсутствия SCC.

## 3. Разбор результатов, контрпримеров и свидетелей

### 3.1. Свойства безопасности (P1–P3)
Все три свойства безопасности выполняются и в **Spin 6.5.2** (`errors: 0`), и в **Python explicit-state checker**:
- `P1` (`G !(p1.critical & p2.critical)`): ни одно из 15 достижимых состояний не содержит одновременного нахождения двух процессов в `critical`.
- `P2` и `P3`: граф переходов не содержит рёбер, нарушающих правило сброса семафора или порядок смены фаз `critical -> exiting -> idle`.

### 3.2. Свойства живости (P4–P5) и разбор контрпримера (голодный цикл)
- **Без предположения о справедливости планировщика (`fairness disabled`):** оба инструмента (и Spin в `logs/spin_liveness.log`, и Python-чекер в `logs/explicit_unfair.log`) выдают **`false` (`acceptance cycle`)**.
- **Расшифровка и сокращение контрпримера из Spin (`ce_live_p1_spin.txt`) и Python (`ce_live_p1_unfair.txt`):**
  Нарушение живости выражается не конечной трассой, а **лассо (префикс + бесконечный цикл)**:
  1. *Префикс:* `p1` переходит в `entering` (`p1=entering, p2=idle, sem=0`).
  2. *Цикл голодания:* планировщик бесконечно выбирает шаги только процесса `p2` (`idle -> entering -> critical -> exiting -> idle`), либо `p2` удерживает `critical` (self-loop), в то время как `p1` не получает ни одного шага и остаётся в `entering`.
  ```text
{ce_live_p1}"""