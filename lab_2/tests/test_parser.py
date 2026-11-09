from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(HERE)
sys.path.insert(0, PROJECT_ROOT)

from funny.lexer_adapter import load_transitions, tokenize, LexError
from funny.parser import parse


def find_transitions() -> str:
    env = os.environ.get("HW1_TRANSITIONS")
    if env and os.path.isfile(env):
        return env
    candidates = [
        os.path.normpath(os.path.join(PROJECT_ROOT, "..", "hw_1", "output", "transitions.py")),
        os.path.normpath(os.path.join(PROJECT_ROOT, "..", "..", "hw_1", "output", "transitions.py")),
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    raise RuntimeError("transitions.py HW1 not found")


def _check_dangling_else(p) -> bool:
    outer = p.funcs[0].body.stmts[0]
    if type(outer).__name__ != "If":
        return False
    if outer.otherwise is not None:
        return False
    inner = outer.then
    if type(inner).__name__ != "If":
        return False
    return inner.otherwise is not None


POSITIVE = [
    ("empty_func",
     "function f() returns r { }",
     lambda p: (len(p.funcs) == 1
                and p.funcs[0].name == "f"
                and p.funcs[0].returns_name == "r"
                and len(p.funcs[0].body.stmts) == 0)),
    ("assign",
     "function f(x) returns r { r = x; }",
     lambda p: (len(p.funcs[0].body.stmts) == 1
                and type(p.funcs[0].body.stmts[0]).__name__ == "Assign")),
    ("two_params",
     "function f(x, y) returns r { r = x + y; }",
     lambda p: (len(p.funcs[0].params) == 2
                and type(p.funcs[0].body.stmts[0].value).__name__ == "Binary")),
    ("if_else",
     "function f(x) returns r { if (x > 0) { r = x; } else { r = 0; } }",
     lambda p: (type(p.funcs[0].body.stmts[0]).__name__ == "If"
                and p.funcs[0].body.stmts[0].otherwise is not None)),
    ("while",
     "function f() returns r { while (true) { r = 1; } }",
     lambda p: (type(p.funcs[0].body.stmts[0]).__name__ == "While"
                and type(p.funcs[0].body.stmts[0].cond).__name__ == "Bool"
                and p.funcs[0].body.stmts[0].cond.value)),
    ("array",
     "function f(a) returns r { r = a[0]; a[1] = r; }",
     lambda p: (len(p.funcs[0].body.stmts) == 2
                and type(p.funcs[0].body.stmts[0]).__name__ == "Assign"
                and type(p.funcs[0].body.stmts[1]).__name__ == "Assign"
                and type(p.funcs[0].body.stmts[1].target).__name__ == "ArrayGet")),
    ("requires_ensures",
     "function f(x) returns r requires x > 0 ensures x > 0 { return x; }",
     lambda p: (p.funcs[0].requires is not None
                and p.funcs[0].ensures is not None
                and len(p.funcs[0].params) == 1
                and p.funcs[0].params[0].name == "x")),
    ("requires_only",
     "function f(x) returns r requires x > 0 { r = x; }",
     lambda p: (p.funcs[0].requires is not None
                and p.funcs[0].ensures is None)),
    ("assert_assume",
     "function main() returns r { assert x > 0; assume y == 1; }",
     lambda p: (type(p.funcs[0].body.stmts[0]).__name__ == "Assert"
                and type(p.funcs[0].body.stmts[1]).__name__ == "Assume")),
    ("boolean_operators",
     "function f() returns r { assert not false or true and false; }",
     lambda p: (type(p.funcs[0].body.stmts[0].cond).__name__ == "Binary"
                and p.funcs[0].body.stmts[0].cond.op == "or"
                and p.funcs[0].body.stmts[0].cond.right.op == "and"
                and p.funcs[0].body.stmts[0].cond.left.op == "not")),
    ("dangling_else",
     "function main() returns r { if (a) if (b) r = 1; else r = 2; }",
     _check_dangling_else),
]

NEGATIVE = [
    ("unclosed_function_params",
     "function f( returns r { }"),
    ("missing_return_name",
     "function f() returns { }"),
    ("unclosed_paren",
     "function main() returns r { if (x { y = 1; } }"),
    ("extra_token",
     "function main() returns r { a = 1; = 2; }"),
    ("missing_if_paren",
     "function f() returns r { if x > 0 { } }"),
    ("bad_operator",
     "function main() returns r { a = ; }"),
    ("empty_input", ""),
    ("trailing_tokens",
     "function f() returns r { } extra"),
    ("missing_semi",
     "function main() returns r { a = 1 }"),
]


def run_case(trans, code: str):
    try:
        tokens = tokenize(code, trans)
    except LexError as e:
        return None, [str(e)]
    program, errors = parse(tokens)
    return program, [str(e) for e in errors]


def main() -> int:
    try:
        trans_path = find_transitions()
    except RuntimeError as e:
        print(f"ERROR: {e}")
        return 1

    trans = load_transitions(trans_path)
    print(f"Using transitions: {trans_path}\n")

    passed = 0
    total = 0

    print("=== POSITIVE ===")
    for name, code, check in POSITIVE:
        total += 1
        try:
            program, errors = run_case(trans, code)
        except RecursionError:
            print(f"FAIL {name}: parser looped")
            continue
        except Exception as e:
            print(f"FAIL {name}: unexpected {type(e).__name__}: {e}")
            continue
        if errors:
            print(f"FAIL {name}: unexpected errors: {errors}")
            continue
        if not check(program):
            print(f"FAIL {name}: AST structure check failed")
            continue
        print(f"OK   {name}")
        passed += 1

    print("\n=== NEGATIVE ===")
    for name, code in NEGATIVE:
        total += 1
        try:
            program, errors = run_case(trans, code)
        except RecursionError:
            print(f"FAIL {name}: parser looped")
            continue
        except Exception as e:
            print(f"FAIL {name}: unexpected {type(e).__name__}: {e}")
            continue
        if not errors:
            print(f"FAIL {name}: expected an error, got none")
            continue
        if not all("line " in error and " col " in error for error in errors):
            print(f"FAIL {name}: error has no source position: {errors}")
            continue
        print(f"OK   {name}: {errors[0]}")
        passed += 1

    total += 1
    try:
        program, errors = run_case(
            trans, "function bad() returns r { r = 1; "
                   "function good() returns r { r = 1; }"
        )
        if errors and any(func.name == "good" for func in program.funcs):
            print("OK   recovery_preserves_next_function")
            passed += 1
        else:
            print("FAIL recovery_preserves_next_function")
    except Exception as e:
        print(f"FAIL recovery_preserves_next_function: {e}")

    print(f"\nPassed {passed}/{total}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())