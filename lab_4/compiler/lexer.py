"""Токенизатор для учебного языка HW4."""
from dataclasses import dataclass

KEYWORDS = {"var", "if", "else", "while", "return", "true", "false"}
OPS = ["==", "!=", "<=", ">=", "<", ">", "=", "+", "-", "*", "/",
       "(", ")", "{", "}", ";", ","]


@dataclass
class Token:
    kind: str      # "num", "ident", "kw", "op", "eof"
    value: str
    line: int
    col: int


def tokenize(src: str) -> list[Token]:
    toks: list[Token] = []
    i, line, col = 0, 1, 1
    n = len(src)

    def adv(k=1):
        nonlocal i, line, col
        for _ in range(k):
            if i < n and src[i] == "\n":
                line += 1
                col = 1
            else:
                col += 1
            i += 1

    while i < n:
        c = src[i]
        if c in " \t\r\n":
            adv(); continue
        if c == "#":                       # комментарий до конца строки
            while i < n and src[i] != "\n":
                adv()
            continue
        if c.isdigit():
            s, l, cl = i, line, col
            while i < n and src[i].isdigit():
                adv()
            toks.append(Token("num", src[s:i], l, cl))
            continue
        if c.isalpha() or c == "_":
            s, l, cl = i, line, col
            while i < n and (src[i].isalnum() or src[i] == "_"):
                adv()
            word = src[s:i]
            toks.append(Token("kw" if word in KEYWORDS else "ident", word, l, cl))
            continue
        matched = False
        for op in OPS:
            if src.startswith(op, i):
                toks.append(Token("op", op, line, col))
                adv(len(op))
                matched = True
                break
        if not matched:
            raise SyntaxError(f"Unexpected char {c!r} at line {line}, col {col}")
    toks.append(Token("eof", "", line, col))
    return toks