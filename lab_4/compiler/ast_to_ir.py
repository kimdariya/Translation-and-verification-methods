"""AST → линейный IR."""
from .ir import IRFunction, Instr, Temp, Var, Const
from .parser import (Num, Bool, Var as VarNode, Bin, Un, Assign, If,
                     While, Return, Call, Block, Program)


BINOP_MAP = {"+":"ADD","-":"SUB","*":"MUL","/":"DIV",
             "==":"EQ","!=":"NE","<":"LT","<=":"LE",">":"GT",">=":"GE"}


def gen(node, fn: IRFunction):
    t = type(node).__name__

    if t == "Num":
        tmp = fn.new_temp()
        fn.emit(Instr("CONST", tmp, [Const(node.value)]))
        return tmp

    if t == "Bool":
        tmp = fn.new_temp()
        fn.emit(Instr("CONST", tmp, [Const(1 if node.value else 0)]))
        return tmp

    if t == "Var":
        return Var(node.name)

    if t == "Bin":
        l = gen(node.left, fn)
        r = gen(node.right, fn)
        tmp = fn.new_temp()
        fn.emit(Instr(BINOP_MAP[node.op], tmp, [l, r]))
        return tmp

    if t == "Un":
        e = gen(node.expr, fn)
        if node.op == "-":
            tmp = fn.new_temp()
            fn.emit(Instr("NEG", tmp, [e]))
            return tmp
        raise NotImplementedError(f"Unary {node.op}")

    if t == "Assign":
        v = gen(node.expr, fn)
        fn.emit(Instr("COPY", Var(node.name), [v]))
        return None

    if t == "If":
        c = gen(node.cond, fn)
        l_else = fn.new_label("else")
        l_end  = fn.new_label("endif")
        fn.emit(Instr("BRZ", None, [c, l_else]))
        gen(node.then, fn)
        fn.emit(Instr("JMP", None, [l_end]))
        fn.emit(Instr("LABEL", l_else))
        if node.else_ is not None:
            gen(node.else_, fn)
        fn.emit(Instr("LABEL", l_end))
        return None

    if t == "While":
        l_head = fn.new_label("head")
        l_end  = fn.new_label("wend")
        fn.emit(Instr("LABEL", l_head))
        c = gen(node.cond, fn)
        fn.emit(Instr("BRZ", None, [c, l_end]))
        gen(node.body, fn)
        fn.emit(Instr("JMP", None, [l_head]))
        fn.emit(Instr("LABEL", l_end))
        return None

    if t == "Return":
        if node.expr is None:
            fn.emit(Instr("RET", None, []))
        else:
            v = gen(node.expr, fn)
            fn.emit(Instr("RET", None, [v]))
        return None

    if t == "Call":
        args = [gen(a, fn) for a in node.args]
        tmp = fn.new_temp()
        fn.emit(Instr("CALL", tmp, [Var(node.name), *args]))
        return tmp

    if t == "Block":
        for s in node.stmts:
            gen(s, fn)
        return None

    if t == "Program":
        for s in node.stmts:
            gen(s, fn)
        return None

    raise NotImplementedError(f"AST node not supported: {t}")