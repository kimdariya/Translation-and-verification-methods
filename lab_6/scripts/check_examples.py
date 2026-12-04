
### `scripts/check_examples.py`

#!/usr/bin/env python3
"""Прогон постусловий на нескольких входах (не заменяет доказательство)."""

def max_func(a, b):
    return a if a >= b else b

def sum_to(n):
    s, i = 0, 1
    while i <= n:
        s += i
        i += 1
    return s

def factorial(n):
    f, i = 1, 1
    while i <= n:
        f *= i
        i += 1
    return f

def abs_func(x):
    return x if x >= 0 else -x

if __name__ == "__main__":
    print("=== max ===")
    for a, b in [(3,5),(7,2),(-1,-5),(0,0),(10,10)]:
        r = max_func(a, b)
        ok = (r >= a and r >= b) and (r == a or r == b)
        print(f"  max({a},{b})={r} -> {'OK' if ok else 'FAIL'}")

    print("\n=== sum_to ===")
    for n in [0,1,5,10]:
        r = sum_to(n)
        exp = n*(n+1)//2
        print(f"  sum_to({n})={r} (exp {exp}) -> {'OK' if r==exp else 'FAIL'}")

    print("\n=== factorial ===")
    for n, exp in [(0,1),(1,1),(5,120),(7,5040)]:
        r = factorial(n)
        print(f"  factorial({n})={r} (exp {exp}) -> {'OK' if r==exp else 'FAIL'}")

    print("\n=== abs ===")
    for x in [5,-3,0,-100,42]:
        r = abs_func(x)
        ok = r >= 0 and (r == x or r == -x)
        print(f"  abs({x})={r} -> {'OK' if ok else 'FAIL'}")