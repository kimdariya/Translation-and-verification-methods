"""
Lexer for the Funny Language.
Supports line comments (//), block comments (/* */), literals, types (int, bool, int[], array<int>),
contracts (requires, ensures, invariant, assert, assume, old), quantifiers (forall, exists),
and operators (+, -, *, /, %, ==, !=, <, <=, >, >=, &&, and, ||, !, ->, →, <=>, =>, |).
"""

from dataclasses import dataclass
from typing import List


class LexerError(Exception):
    def __init__(self, message: str, line: int, col: int):
        super().__init__(f"{line}:{col}: LexerError: {message}")
        self.line = line
        self.col = col


@dataclass(frozen=True)
class Token:
    kind: str
    value: str
    line: int
    col: int


KEYWORDS = {
    "fun", "returns", "if", "else", "while", "return",
    "true", "false", "int", "bool", "array", "length", "new",
    "requires", "ensures", "invariant", "assert", "assume", "old",
    "forall", "exists", "and",
}

TWO_CHAR_OPS = {
    "==": "EQEQ",
    "!=": "NEQ",
    "<=": "LTE",
    ">=": "GTE",
    "&&": "ANDAND",
    "||": "OROR",
    "->": "ARROW",
    "<->": "IFF",
    "=>": "FAT_ARROW",
}

SINGLE_CHAR_TOKENS = {
    "(": "LPAREN",
    ")": "RPAREN",
    "{": "LBRACE",
    "}": "RBRACE",
    "[": "LBRACKET",
    "]": "RBRACKET",
    "<": "LT",
    ">": "GT",
    ",": "COMMA",
    ":": "COLON",
    ";": "SEMI",
    ".": "DOT",
    "=": "ASSIGN",
    "+": "PLUS",
    "-": "MINUS",
    "*": "STAR",
    "/": "SLASH",
    "%": "PERCENT",
    "!": "BANG",
    "|": "PIPE",
    "→": "ARROW",
}


def tokenize(source: str) -> List[Token]:
    tokens: List[Token] = []
    n = len(source)
    i = 0
    line = 1
    col = 1

    def advance(count: int = 1):
        nonlocal i, line, col
        for _ in range(count):
            if i < n:
                if source[i] == "\n":
                    line += 1
                    col = 1
                else:
                    col += 1
                i += 1

    while i < n:
        ch = source[i]

        if ch.isspace():
            advance(1)
            continue

        # Line comment //
        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            while i < n and source[i] != "\n":
                advance(1)
            continue

        # Block comment /* ... */
        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            start_line, start_col = line, col
            advance(2)
            closed = False
            while i < n:
                if source[i] == "*" and i + 1 < n and source[i + 1] == "/":
                    advance(2)
                    closed = True
                    break
                advance(1)
            if not closed:
                raise LexerError("Unterminated block comment", start_line, start_col)
            continue

        # Numbers & malformed numeric identifiers like 123abc
        if ch.isdigit():
            start_line, start_col = line, col
            start_i = i
            while i < n and source[i].isdigit():
                advance(1)
            if i < n and (source[i].isalpha() or source[i] == "_"):
                while i < n and (source[i].isalnum() or source[i] == "_"):
                    advance(1)
                bad_lexeme = source[start_i:i]
                raise LexerError(f"Invalid number literal '{bad_lexeme}'", start_line, start_col)
            tokens.append(Token("INT", source[start_i:i], start_line, start_col))
            continue

        # Identifiers / Keywords
        if ch.isalpha() or ch == "_":
            start_line, start_col = line, col
            start_i = i
            while i < n and (source[i].isalnum() or source[i] == "_"):
                advance(1)
            ident = source[start_i:i]
            if ident == "and":
                tokens.append(Token("ANDAND", ident, start_line, start_col))
            else:
                kind = "KW_" + ident.upper() if ident in KEYWORDS else "IDENT"
                tokens.append(Token(kind, ident, start_line, start_col))
            continue

        # Two-char operators
        if i + 1 < n:
            two = source[i:i + 2]
            if two in TWO_CHAR_OPS:
                tokens.append(Token(TWO_CHAR_OPS[two], two, line, col))
                advance(2)
                continue

        # Single-char tokens
        if ch in SINGLE_CHAR_TOKENS:
            tokens.append(Token(SINGLE_CHAR_TOKENS[ch], ch, line, col))
            advance(1)
            continue

        raise LexerError(f"Unexpected character '{ch}'", line, col)

    tokens.append(Token("EOF", "", line, col))
    return tokens
