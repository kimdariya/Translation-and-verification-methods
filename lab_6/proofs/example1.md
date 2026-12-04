# Пример 1: max(a, b) — линейный фрагмент с ветвлением

## Код
```funny
fun max(a: Int, b: Int): Int {
    if a >= b {
        return a
    } else {
        return b
    }
}
```

## Спецификация

- `P: true`.
- `Q: r ≥ a ∧ r ≥ b ∧ (r = a ∨ r = b)`, где `r` — возвращаемое значение.

## Вычисление `wp`

Для ветки `return a`:

```text
wp(return a, Q) = (a ≥ a ∧ a ≥ b) ∧ (a = a ∨ a = b) = (a ≥ b)
```

Для ветки `return b`:

```text
wp(return b, Q) = (b ≥ a ∧ b ≥ b) ∧ (b = a ∨ b = b) = (b ≥ a)
```

Объединяем ветки при условии `a ≥ b`:

```text
wp(if a ≥ b then return a else return b, Q)
  = (a ≥ b → a ≥ b) ∧ (a < b → b ≥ a)
  = true
```

Следовательно, `P → wp(S, Q)` равно `true → true` и истинно. Ветвления конечны, циклов нет, поэтому процедура полностью корректна.
