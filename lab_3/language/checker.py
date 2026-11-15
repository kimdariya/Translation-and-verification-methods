"""HW3: таблицы символов, проверки имён, типов, сигнатур, аннотация AST.

Коды ошибок:
  E000 неизвестный оператор (защитный)
  E001 неизвестное имя / функция
  E002 повторное объявление (переменной, параметра, функции)
  E003 несовместимые типы (присваивание, return, условие, оператор, аргумент)
  E004 использование неинициализированной переменной
  E005 return вне функции
  E006 не удалось вывести тип переменной (бонус)
  E007 имя функции используется не как функция / присваивание функции
  E008 неверное число аргументов
  E009 недопустимое использование void
  E010 не все пути функции возвращают значение
"""

from dataclasses import dataclass
from typing import List, Optional, Dict, Any

from .ast_nodes import (
    Program, FuncDecl, Block, VarDecl, Assign, Return, If, While, Expr,
    VarRef, BinOp, UnaryOp, Call,
)
from .lang_types import (
    Type, INT, BOOL, STRING, VOID, ERROR, UNKNOWN,
    FuncType, ErrorType, UnknownType, VoidType, unify,
)


@dataclass
class Diagnostic:
    code: str
    message: str
    span: Any

    def __str__(self):
        return f"{self.span}: error[{self.code}]: {self.message}"

    def to_dict(self):
        return {"code": self.code, "message": self.message,
                "line": self.span.line, "col": self.span.col}


@dataclass
class Symbol:
    name: str
    type: Type
    kind: str                 # "var" | "func" | "param"
    span: Any
    initialized: bool = True
    decl: Any = None          # узел VarDecl (чтобы записать итоговый тип)


class Scope:
    def __init__(self, parent: Optional["Scope"] = None):
        self.parent = parent
        self.symbols: Dict[str, Symbol] = {}

    def define(self, sym: Symbol) -> bool:
        if sym.name in self.symbols:
            return False
        self.symbols[sym.name] = sym
        return True

    def lookup(self, name: str) -> Optional[Symbol]:
        scope = self
        while scope is not None:
            if name in scope.symbols:
                return scope.symbols[name]
            scope = scope.parent
        return None

    def lookup_local(self, name: str) -> Optional[Symbol]:
        return self.symbols.get(name)


def always_returns(stmt) -> bool:
    """Гарантированно ли инструкция завершается через return."""
    if isinstance(stmt, Return):
        return True
    if isinstance(stmt, Block):
        return any(always_returns(s) for s in stmt.stmts)
    if isinstance(stmt, If):
        return (stmt.else_branch is not None
                and always_returns(stmt.then_branch)
                and always_returns(stmt.else_branch))
    return False                      # while может не выполниться ни разу


class SemanticChecker:
    def __init__(self):
        self.errors: List[Diagnostic] = []
        self.global_scope = Scope(None)
        self.current_scope = self.global_scope
        self.current_func: Optional[FuncDecl] = None

    # ─── API ───

    def run(self, program: Program):
        self.collect_functions(program)     # проход 1: сигнатуры
        self.check_program(program)         # проход 2: тела
        self.finish_scope(self.global_scope)
        self.errors.sort(key=lambda d: (d.span.line, d.span.col))
        return program, self.errors

    # ─── области видимости ───

    def push_scope(self):
        self.current_scope = Scope(self.current_scope)

    def pop_scope(self):
        self.finish_scope(self.current_scope)
        self.current_scope = self.current_scope.parent

    def finish_scope(self, scope: Scope):
        """При выходе из области: E006 для невыведенных, запись итогового типа."""
        for sym in scope.symbols.values():
            if sym.kind != "var":
                continue
            if isinstance(sym.type, UnknownType):
                self.error("E006",
                           f"не удалось вывести тип '{sym.name}': "
                           f"нет ни аннотации, ни присваивания", sym.span)
                sym.type = ERROR
            if sym.decl is not None:
                sym.decl.resolved_type = sym.type

    # ─── проход 1: функции ───

    def collect_functions(self, program: Program):
        for decl in program.decls:
            if isinstance(decl, FuncDecl):
                decl.sig = FuncType(tuple(p.type for p in decl.params),
                                    decl.ret_type)
                if not self.global_scope.define(
                        Symbol(decl.name, decl.sig, "func", decl.span)):
                    self.error("E002",
                               f"повторное объявление функции '{decl.name}'",
                               decl.span)

    # ─── проход 2: тела ───

    def check_program(self, program: Program):
        for decl in program.decls:
            if isinstance(decl, FuncDecl):
                self.check_function(decl)
            else:
                self.check_stmt(decl)

    def check_function(self, fn: FuncDecl):
        self.current_func = fn
        self.push_scope()
        for p in fn.params:
            ptype = p.type
            if isinstance(ptype, VoidType):
                self.error("E009",
                           f"параметр '{p.name}' не может иметь тип void", p.span)
                ptype = ERROR
            if not self.current_scope.define(
                    Symbol(p.name, ptype, "param", p.span)):
                self.error("E002",
                           f"повторное объявление параметра '{p.name}'", p.span)
        # тело проверяется в одной области с параметрами: var a при параметре a — E002
        for s in fn.body.stmts:
            self.check_stmt(s)
        if not isinstance(fn.ret_type, VoidType) and not always_returns(fn.body):
            self.error("E010",
                       f"функция '{fn.name}' должна возвращать {fn.ret_type} "
                       f"на всех путях выполнения", fn.span)
        self.pop_scope()
        self.current_func = None

    # ─── инструкции ───

    def check_stmt(self, stmt):
        if stmt is None:
            return
        if isinstance(stmt, Expr):          # выражение-инструкция, напр. вызов
            self.check_expr(stmt)
            return
        method = getattr(self, "check_" + type(stmt).__name__, None)
        if method is not None:
            method(stmt)

    def check_scoped(self, stmt):
        """Ветка if/while без { } тоже получает собственную область."""
        if isinstance(stmt, Block):
            self.check_stmt(stmt)
        else:
            self.push_scope()
            self.check_stmt(stmt)
            self.pop_scope()

    def check_Block(self, node: Block):
        self.push_scope()
        for s in node.stmts:
            self.check_stmt(s)
        self.pop_scope()

    def check_If(self, node: If):
        t = self.check_expr(node.cond) # 1. рекурсивно обходит AST выражения-условия и возвращает его тип.
        self.expect(t, BOOL, node.cond.span if node.cond else node.span,
                    "условие if") # 2. требуем bool, иначе ошибка E003
        self.check_scoped(node.then_branch)  # 3. проверяем ветки : проверить then в изолированной области
        self.check_scoped(node.else_branch) # проверить else в изолированной области (None допустим)

    def check_While(self, node: While):
        t = self.check_expr(node.cond)
        self.expect(t, BOOL, node.cond.span if node.cond else node.span,
                    "условие while")
        self.check_scoped(node.body)

    def check_Return(self, node: Return):
        t = self.check_expr(node.value) if node.value is not None else VOID
        if self.current_func is None:
            self.error("E005", "return вне функции", node.span)
            return
        fn = self.current_func
        span = node.value.span if node.value is not None else node.span
        if isinstance(fn.ret_type, VoidType):
            if node.value is not None:
                self.error("E003",
                           f"функция '{fn.name}' объявлена как void, "
                           f"но возвращает значение типа {t}", span)
        elif node.value is None:
            self.error("E003",
                       f"функция '{fn.name}' должна возвращать {fn.ret_type}, "
                       f"а return без значения", span)
        elif unify(t, fn.ret_type) is None:
            self.error("E003",
                       f"несовместимый тип возврата: ожидался {fn.ret_type}, "
                       f"получен {t}", span)

    # ─── переменные ───

    def check_VarDecl(self, node: VarDecl):
        # 1) инициализатор проверяется ДО появления имени в области:
        #    var x = x; ссылается на внешний x (или даёт E001)
        init_t = self.check_expr(node.init) if node.init is not None else None

        if self.current_scope.lookup_local(node.name) is not None:
            self.error("E002", f"повторное объявление '{node.name}'", node.span)
            return

        declared = node.declared_type
        if isinstance(declared, VoidType):
            self.error("E009", f"переменная '{node.name}' не может иметь тип void",
                       node.span)
            declared = ERROR

        if declared is not None:
            typ = declared
            if init_t is not None and unify(init_t, declared) is None:
                self.error("E003",
                           f"несовместимые типы: ожидался {declared}, получен {init_t}",
                           node.init.span)
            initialized = init_t is not None
        elif init_t is None:
            typ, initialized = UNKNOWN, False        # тип выведет первое присваивание
        else:                                        # бонус: var x = expr;
            if isinstance(init_t, VoidType):
                self.error("E009",
                           f"нельзя вывести тип '{node.name}' из значения void",
                           node.init.span)
                typ = ERROR
            elif isinstance(init_t, (ErrorType, UnknownType)):
                typ = ERROR
            else:
                typ = init_t
            initialized = True

        self.current_scope.define(Symbol(
            node.name, typ, "var", node.span, initialized, decl=node))
        node.resolved_type = typ

    def check_Assign(self, node: Assign):
        t = self.check_expr(node.value) if node.value else ERROR
        sym = self.current_scope.lookup(node.name)
        if sym is None:
            self.error("E001", f"неизвестное имя '{node.name}'", node.span)
            return
        if sym.kind == "func":
            self.error("E007", f"'{node.name}' — функция, нельзя присваивать",
                       node.span)
            return

        if isinstance(sym.type, UnknownType):        # бонус: первое присваивание
            if isinstance(t, VoidType):
                self.error("E009",
                           f"нельзя вывести тип '{node.name}' из значения void",
                           node.value.span)
                sym.type = ERROR
            elif isinstance(t, (ErrorType, UnknownType)):
                sym.type = ERROR
            else:
                sym.type = t
        elif unify(t, sym.type) is None:
            self.error("E003",
                       f"несовместимые типы при присваивании '{node.name}': "
                       f"ожидался {sym.type}, получен {t}",
                       node.value.span if node.value else node.span)
        sym.initialized = True
        node.type = sym.type

    # ─── выражения ───

    def check_expr(self, expr) -> Type:
        if expr is None:
            return ERROR
        method = getattr(self, "expr_" + type(expr).__name__, None)
        t = method(expr) if method is not None else ERROR
        expr.type = t
        return t

    def expr_IntLit(self, e):    return INT
    def expr_BoolLit(self, e):   return BOOL
    def expr_StringLit(self, e): return STRING

    def expr_VarRef(self, e: VarRef):
        sym = self.current_scope.lookup(e.name)
        if sym is None:
            self.error("E001", f"неизвестное имя '{e.name}'", e.span)
            return ERROR
        if sym.kind == "var" and not sym.initialized:
            self.error("E004",
                       f"использование неинициализированной '{e.name}'", e.span)
            if isinstance(sym.type, UnknownType):
                return ERROR
        return sym.type

    def expr_UnaryOp(self, e: UnaryOp):
        t = self.check_expr(e.operand)
        if isinstance(t, ErrorType):
            return ERROR
        if e.op == "-":
            if unify(t, INT) is None:
                self.error("E003", f"унарный '-' требует int, получен {t}", e.span)
                return ERROR
            return INT
        if e.op == "!":
            if unify(t, BOOL) is None:
                self.error("E003", f"унарный '!' требует bool, получен {t}", e.span)
                return ERROR
            return BOOL
        self.error("E000", f"неизвестный унарный оператор '{e.op}'", e.span)
        return ERROR

    def expr_BinOp(self, e: BinOp):
        lt = self.check_expr(e.left)
        rt = self.check_expr(e.right)
        if isinstance(lt, ErrorType) or isinstance(rt, ErrorType):
            return ERROR                      # уже есть ошибка ниже — не каскадим
        op = e.op

        if op == "+":                         # int + int  или  string + string
            u = unify(lt, rt)
            if u is None or not isinstance(u, (type(INT), type(STRING), UnknownType)):
                self.error("E003",
                           f"оператор '+' требует два int или две string, "
                           f"получены {lt} и {rt}", e.span)
                return ERROR
            return STRING if u == STRING else INT
        if op in ("-", "*", "/"):
            if unify(lt, INT) is None or unify(rt, INT) is None:
                self.error("E003",
                           f"оператор '{op}' требует int, получены {lt} и {rt}",
                           e.span)
                return ERROR
            return INT
        if op in ("<", ">", "<=", ">="):      # int/int или string/string
            u = unify(lt, rt)
            if u is None or not isinstance(u, (type(INT), type(STRING), UnknownType)):
                self.error("E003",
                           f"оператор '{op}' требует два int или две string, "
                           f"получены {lt} и {rt}", e.span)
                return ERROR
            return BOOL
        if op in ("==", "!="):
            u = unify(lt, rt)
            if u is None or isinstance(u, VoidType):
                self.error("E003",
                           f"сравнение несовместимых типов: {lt} и {rt}", e.span)
                return ERROR
            return BOOL
        if op in ("&&", "||"):
            if unify(lt, BOOL) is None or unify(rt, BOOL) is None:
                self.error("E003",
                           f"логический оператор '{op}' требует bool, "
                           f"получены {lt} и {rt}", e.span)
                return ERROR
            return BOOL
        self.error("E000", f"неизвестный бинарный оператор '{op}'", e.span)
        return ERROR

    def expr_Call(self, e: Call):
        sym = self.current_scope.lookup(e.name)
        arg_types = [self.check_expr(a) for a in e.args]   # всегда проверяем аргументы
        if sym is None:
            self.error("E001", f"вызов неизвестной функции '{e.name}'", e.span)
            return ERROR
        if not isinstance(sym.type, FuncType):
            if not isinstance(sym.type, ErrorType):
                self.error("E007", f"'{e.name}' не является функцией", e.span)
            return ERROR
        fn: FuncType = sym.type
        if len(arg_types) != len(fn.params):
            self.error("E008",
                       f"функция '{e.name}' ожидает {len(fn.params)} аргумент(ов), "
                       f"получено {len(arg_types)}", e.span)
            return fn.ret
        for i, (got, exp) in enumerate(zip(arg_types, fn.params)):
            if unify(got, exp) is None:
                self.error("E003",
                           f"аргумент {i+1} функции '{e.name}': "
                           f"ожидался {exp}, получен {got}", e.args[i].span)
        return fn.ret

    # ─── утилиты ───

    def expect(self, got: Type, expected: Type, span, what: str):
        if unify(got, expected) is None:
            self.error("E003", f"{what}: ожидался {expected}, получен {got}", span)

    def error(self, code: str, message: str, span):
        self.errors.append(Diagnostic(code, message, span))
