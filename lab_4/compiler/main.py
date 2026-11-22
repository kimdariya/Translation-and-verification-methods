"""CLI для компиляционного конвейера.

Примеры:
    python main.py examples/calc.src --opt=const,algebraic,dce --dump=all
    python main.py examples/loop.src --opt=const,dce,cse --format=json --out=out
"""
import argparse
from .pipeline import run_pipeline


def main():
    ap = argparse.ArgumentParser(
        description="HW4: IR, CFG и базовые оптимизации")
    ap.add_argument("input", help="исходный файл (.src)")
    ap.add_argument("--opt", default="",
                    help="оптимизации через запятую: const,algebraic,dce,cse")
    ap.add_argument("--dump", default="ir",
                    choices=["ir", "cfg", "interference", "all"],
                    help="что печатать в stdout")
    ap.add_argument("--format", default="text", choices=["text", "json"],
                    help="формат файлов отчёта")
    ap.add_argument("--out", default=None,
                    help="папка для артефактов")
    ap.add_argument("--fn", default="main", help="имя функции")
    ap.add_argument("--png", action="store_true",
                    help="отрендерить .dot в .png через Graphviz")
    args = ap.parse_args()

    run_pipeline(args.input, args.opt, args.dump, args.format, args.out, args.fn,
                 args.png)


if __name__ == "__main__":
    main()