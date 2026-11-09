#Это лексер. Читает текст → режет на токены.

#Содержит:
#Token — коробочка (kind, value, line, col)
#LexError — ошибка с позицией
#load_transitions — загрузка таблицы HW1
#_step — один шаг автомата
#_run_one — прочитать один токен
#tokenize — прочитать все токены

#Как работает:
#Загружает таблицу переходов из HW1.
#Идёт по тексту посимвольно, как ДКА.
#Помнит последнее принимающее состояние → так находит границы токена.
#Пропускает пробелы/комментарии.
#Собирает список Token.

from __future__ import annotations

import importlib.util
import os
import sys
from dataclasses import dataclass
from typing import List, Optional


class LexError(Exception):
    def __init__(self, line: int, col: int, message: str):
        super().__init__(f"LexError: line {line} col {col}: {message}")
        self.line = line
        self.col = col
        self.message = message


@dataclass
class Token:
    kind: str
    value: str
    line: int
    col: int

    def __repr__(self) -> str:
        return f"Token({self.kind!r}, {self.value!r}, {self.line}:{self.col})"


class _Transitions:
    def __init__(self, module):
        self.START = module.START
        self.TRAP = module.TRAP
        self.ACCEPT = dict(module.ACCEPT)
        self.SKIP = dict(module.SKIP)
        self.TRANS = dict(module.TRANS)
        self.SKIP_KINDS = {
            name for state, name in self.ACCEPT.items()
            if self.SKIP.get(state, False)
        }


def load_transitions(path: str) -> _Transitions:
    if not os.path.isfile(path):
        raise FileNotFoundError(f"transitions.py not found: {path!r}")
    spec = importlib.util.spec_from_file_location("hw1_transitions", path) #вот файл по такому-то пути, назовём его hw1_transitions
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load transitions.py: {path!r}")
    module = importlib.util.module_from_spec(spec) #создаётся пустая «коробка»-модуль
    sys.modules["hw1_transitions"] = module
    spec.loader.exec_module(module) #Python запускает код из transitions.py внутри этой коробки.
    return _Transitions(module)


def _step(trans: _Transitions, state: int, ch: str) -> int:
    return trans.TRANS.get((state, ch), trans.TRAP)


def _run_one(text: str, pos: int, line: int, col: int,
             trans: _Transitions):
    state = trans.START
    i = pos
    l, c = line, col

    last_accept_state: Optional[int] = None
    last_accept_pos = pos
    last_accept_line = line
    last_accept_col = col

    while i < len(text):
        ch = text[i]
        if ord(ch) >= 128:
            nxt = trans.TRAP
        else:
            nxt = _step(trans, state, ch)
        if nxt == trans.TRAP:
            break
        state = nxt
        if ch == "\n":
            l += 1
            c = 1
        else:
            c += 1
        i += 1
        if state in trans.ACCEPT:
            last_accept_state = state
            last_accept_pos = i
            last_accept_line = l
            last_accept_col = c

    if last_accept_state is None:
        return None, None, pos, line, col

    kind = trans.ACCEPT[last_accept_state]
    value = text[pos:last_accept_pos]
    return kind, value, last_accept_pos, last_accept_line, last_accept_col


def tokenize(text: str, trans: _Transitions) -> List[Token]:
    tokens: List[Token] = []
    pos = 0
    line = 1
    col = 1

    while pos < len(text):
        kind, value, new_pos, new_line, new_col = _run_one(
            text, pos, line, col, trans
        )
        if kind is None:
            ch = text[pos]
            raise LexError(line, col, f"unexpected character {ch!r}")
        if kind not in trans.SKIP_KINDS:
            tokens.append(Token(kind, value, line, col))
        pos = new_pos
        line = new_line
        col = new_col

    return tokens