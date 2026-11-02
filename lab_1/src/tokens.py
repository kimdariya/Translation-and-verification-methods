# Список токенов: (имя, regex, skip)
#True — Токен не попадает в итоговый список токенов, а просто отбрасывается.
TOKENS = [
    ("WS",       r"[ \t\r\n]+", True), # пробелы — выбрасываем
    ("COMMENT",  r"//[^\n]*", True),   # комментарии — выбрасываем
    ("FUNCTION", r"function", False), # ключевое слово — сохраняем
    ("RETURNS",  r"returns", False),
    ("WHILE",    r"while", False),
    ("IF",       r"if", False),
    ("ELSE",     r"else", False),
    ("ASSERT",   r"assert", False),
    ("ASSUME",   r"assume", False),
    ("INVARIANT",r"invariant", False),
    ("LENGTH",   r"length", False),
    ("IDENT",    r"[a-zA-Z_][a-zA-Z0-9_]*", False),
    ("INT",      r"0|[1-9][0-9]*", False),
    ("EQ",       r"==", False),
    ("NE",       r"!=", False),
    ("LE",       r"<=", False),
    ("GE",       r">=", False),
    ("OP",       r"[+\-*/=<>()\[\]{},;]", False),
]