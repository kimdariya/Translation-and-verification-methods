import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from tokens import TOKENS
from lexer_core import build_dfa

def run_dfa(dfa, text):
    state = dfa.start
    tokens = []
    i = 0
    n = len(text)
    while i < n:
        start_i = i
        last_accept = None
        last_pos = i
        while i < n:
            c = text[i]
            if ord(c) >= 128:
                state = dfa.trap
            else:
                key = (state, c)
                state = dfa.trans.get(key, dfa.trap)
            i += 1
            if state in dfa.accept:
                cur_len = i - start_i
                prev_len = last_pos - start_i
                cur_prio = dfa.prio.get(state, float("inf"))
                prev_prio = dfa.prio.get(last_accept, float("inf")) if last_accept is not None else float("inf")
                if last_accept is None or cur_len > prev_len or (cur_len == prev_len and cur_prio < prev_prio):
                    last_accept = state
                    last_pos = i
            if state == dfa.trap:
                break
        if last_accept is None:
            return None, f"Error at position {start_i}"
        name = dfa.accept[last_accept]
        if not dfa.skip.get(last_accept, False):
            tokens.append((name, text[start_i:last_pos]))
        state = dfa.start
        i = last_pos
    return tokens, None

def test():
    dfa, before, after = build_dfa(TOKENS)
    print(f"States: {before} → {after}, trap={dfa.trap}")

    cases = [
        ("", []),
        ("   \t\n\r", []),
        ("0", [("INT", "0")]),
        ("00", [("INT", "0"), ("INT", "0")]),
        ("01", [("INT", "0"), ("INT", "1")]),
        ("_abc", [("IDENT", "_abc")]),
        ("function", [("FUNCTION", "function")]),
        ("returns", [("RETURNS", "returns")]),
        ("while", [("WHILE", "while")]),
        ("if", [("IF", "if")]),
        ("else", [("ELSE", "else")]),
        ("assert", [("ASSERT", "assert")]),
        ("assume", [("ASSUME", "assume")]),
        ("invariant", [("INVARIANT", "invariant")]),
        ("length", [("LENGTH", "length")]),
        ("()[]{},;", [("OP", "("), ("OP", ")"), ("OP", "["), ("OP", "]"),
                      ("OP", "{"), ("OP", "}"), ("OP", ","), ("OP", ";")]),
        ("+-*/", [("OP", "+"), ("OP", "-"), ("OP", "*"), ("OP", "/")]),
        ("== != <= >= < > =", [("EQ", "=="), ("NE", "!="), ("LE", "<="),
                               ("GE", ">="), ("OP", "<"), ("OP", ">"), ("OP", "=")]),
        ("// comment\n", []),
        ("abc//comment", [("IDENT", "abc")]),
        ("привет", None),
        ("a = 42;", [("IDENT", "a"), ("OP", "="), ("INT", "42"), ("OP", ";")]),

        ("@", None),
        ("#", None),
        ("$", None),
        ("3.14159", None),
        ("~", None),
        ("%^&", None),
        ("∫∑∞", None),
        ("😀", None),
    ]

    ok = 0
    for text, expected in cases:
        tokens, err = run_dfa(dfa, text)
        if expected is None:
            if err:
                print(f"OK  (error): {repr(text)}")
                ok += 1
            else:
                print(f"FAIL: {repr(text)} expected error, got {tokens}")
        else:
            if tokens == expected:
                print(f"OK  : {repr(text)} → {tokens}")
                ok += 1
            else:
                print(f"FAIL: {repr(text)}\n  expected {expected}\n  got      {tokens}")

    print(f"\nPassed {ok}/{len(cases)}")

def test_priority_equal_length():
    """Пример со слайда: maximal munch + приоритет при равной длине."""
    cases = [
        ("RE ;|==|=", [("OP", r";", False), ("OP", r"==", False), ("OP", r"=", False)],
         "==", [("OP", "==")]),
        ("RE ;|=|==", [("OP", r";", False), ("OP", r"=", False), ("OP", r"==", False)],
         "==", [("OP", "==")]),
    ]

    ok = 0
    for desc, toks, text, expected in cases:
        dfa, _, _ = build_dfa(toks)
        tokens, err = run_dfa(dfa, text)
        if tokens == expected:
            print(f"OK  : {desc}  {repr(text)} → {tokens}")
            ok += 1
        else:
            print(f"FAIL: {desc}  {repr(text)}\n  expected {expected}\n  got      {tokens}  err={err}")

    print(f"\nPassed {ok}/{len(cases)}")

def test_class_range_order():
    """Пример со слайда: перестановка диапазонов внутри [ ] не влияет на язык.
    Два IDENT с разным порядком диапазонов внутри класса должны дать
    эквивалентные DFA (одинаковое число состояний и одинаковый разбор)."""
    print("\n" + "=" * 60)
    print("test_class_range_order")
    print("=" * 60)

    regex_v1 = r"[A-Za-z_][A-Za-z0-9_]*"
    regex_v2 = r"[A-Za-z_][A-Za-z_0-9]*"
    print(f"regex #1: {regex_v1}")
    print(f"regex #2: {regex_v2}")

    dfa1, before1, after1 = build_dfa([("IDENT", regex_v1, False)])
    dfa2, before2, after2 = build_dfa([("IDENT", regex_v2, False)])

    print(f"\nDFA #1: states {before1} -> {after1}  (trap={dfa1.trap})")
    print(f"DFA #2: states {before2} -> {after2}  (trap={dfa2.trap})")

    if before1 == before2 and after1 == after2:
        print(f"OK  : размеры DFA совпадают: {before1}->{after1}  vs  {before2}->{after2}")
    else:
        print(f"FAIL: размеры DFA РАЗНЫЕ: {before1}->{after1}  vs  {before2}->{after2}")

    inputs = ["a", "Z", "_", "abc", "a1", "_x9", "A0Z", "9a", "@", ""]
    print(f"\nПроверка {len(inputs)} входов:")
    print(f"{'input':<10} {'DFA #1':<25} {'DFA #2':<25} {'match'}")

    mismatches = []
    for text in inputs:
        t1, e1 = run_dfa(dfa1, text)
        t2, e2 = run_dfa(dfa2, text)
        match = (t1, e1) == (t2, e2)
        if not match:
            mismatches.append((text, t1, e1, t2, e2))
        mark = "OK" if match else "FAIL"
        print(f"{repr(text):<10} {str(t1) + ' err=' + str(e1):<25} {str(t2) + ' err=' + str(e2):<25} {mark}")

    ok = 0
    if before1 == before2 and after1 == after2:
        ok += 1
    if not mismatches:
        ok += 1
    print(f"\nPassed {ok}/2")

if __name__ == "__main__":
    test()
    test_priority_equal_length()
    test_class_range_order()