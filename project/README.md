# Компилятор Funny для JVM

Учебный компилятор языка Funny: исходный текст проходит лексический и синтаксический анализ, проверку типов, преобразование в TAC IR и генерацию байт-кода JVM. В репозитории также есть тесты и отдельные демонстрационные ветки верификации.

## Требования

- Python 3.10 или новее; для основного кода сторонние Python-пакеты не нужны.
- JDK 11 или новее с `java` и `javac`: байт-код проекта имеет major version 55, CLI компилирует рантайм `ImmutableIntArray`, а команда `run` запускает сгенерированный класс.
- Для бонусной SMT-верификации нужен Z3 (`z3-solver` для Python или исполняемый файл `z3`).
- Для проверки модели Spin дополнительно нужны `spin` и `gcc`.

## Быстрый запуск

Выполняйте команды из корня репозитория:

```bash
PYTHONPATH=src python3 -m funny.cli compile examples/sample.funny -o build/
PYTHONPATH=src python3 -m funny.cli run examples/sample.funny --func fib --args 10
```

Первая команда создаёт `build/Sample.class` и необходимые классы рантайма. Вторая компилирует программу и вызывает `fib(10)` на JVM; ожидаемый результат — `55`.

Полезные режимы:

```bash
# Проверка контрактов через weakest precondition и Z3
PYTHONPATH=src python3 -m funny.cli compile examples/sample.funny -o build/ --verify

# Проверки контрактов в сгенерированном байт-коде
PYTHONPATH=src python3 -m funny.cli run examples/sample.funny --func divmod --args 17 5 --runtime-asserts

# Альтернативный текстовый вывод LLVM IR и бонусный ABI возвратов
PYTHONPATH=src python3 -m funny.cli compile examples/sample.funny -o build/ --emit-llvm --pojo-returns

# Демонстрация translation validation
PYTHONPATH=src python3 -m funny.cli tv-demo

# Тесты
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Структура

- `src/funny/lexer.py`, `parser.py`, `ast_nodes.py` — токены, парсер и AST (T0).
- `src/funny/sema.py`, `ir.py` — семантический анализ, TAC IR, CFG и оптимизации (T1).
- `src/funny/codegen_jvm.py`, `jvm_emitter.py`, `stackmap.py` — генерация JVM `.class`.
- `runtime/funny/runtime/ImmutableIntArray.java` — рантайм для функциональных массивов Funny.
- `src/funny/vc_smt.py`, `translation_validation.py`, `codegen_llvm.py` — бонусные проверки и альтернативный вывод.
- `models/spin/frame_stack.pml` — модель стека вызовов; `tests/test_all.py` — тесты, `examples/` — учебные и регрессионные программы.

CLI предоставляет команды `compile`, `run` и `tv-demo`. Отдельных CLI-команд для печати токенов, AST, IR или CFG сейчас нет; этапы можно показать по соответствующим модулям и тестам.

## Документы

- `REPORT.md` — итоговый отчёт, состав реализации, команды и ограничения.
- `THEORY.md` — конспект для защиты: устройство конвейера, расположение реализации и ответы на вопросы.