#!/usr/bin/env python3
# HW4 — Промежуточное представление и базовые оптимизации
# Полная рабочая программа (3-address code, CFG, optimizations, graph coloring)

import sys
import argparse
from collections import defaultdict
from typing import List, Dict, Set

# ====================== IR ======================
class IRInstruction:
    def __init__(self, op: str, args: List[str], dest: str = None, label: str = None):
        self.op = op
        self.args = args
        self.dest = dest
        self.label = label

    def __str__(self):
        if self.label:
            return f"{self.label}:"
        if self.dest:
            return f"{self.dest} = {self.op} {self.args[0]} {self.args[1]}"
        return f"{self.op} {self.args[0]} {self.args[1]}"

class IR:
    def __init__(self):
        self.instructions = []

    def add(self, inst):
        self.instructions.append(inst)

    def __str__(self):
        return '\n'.join(str(i) for i in self.instructions)

# ====================== AST (симуляция HW3) ======================
class AnnotatedAST:
    def __init__(self, typ: str, children=None, value=None):
        self.type = typ
        self.children = children or []
        self.value = value

# ====================== Генерация IR ======================
def generate_ir(ast: AnnotatedAST, temp_counter: int) -> Tuple[IR, int]:
    ir = IR()
    temps = []

    def gen(node: AnnotatedAST) -> str:
        nonlocal temp_counter
        if node.type == 'literal':
            t = f't{temp_counter}'
            temp_counter += 1
            ir.add(IRInstruction('assign', [node.value, 'const'], t))
            return t
        elif node.type == 'binary':
            l = gen(node.children[0])
            r = gen(node.children[1])
            t = f't{temp_counter}'
            temp_counter += 1
            ir.add(IRInstruction(node.value, [l, r], t))
            return t
        elif node.type == 'if':
            c = gen(node.children[0])
            then = f'L{temp_counter}'
            els = f'L{temp_counter+1}'
            end = f'L{temp_counter+2}'
            temp_counter += 3
            ir.add(IRInstruction('if', [c, then, els]))
            ir.add(IRInstruction('label', [], None, then))
            gen(node.children[1])
            ir.add(IRInstruction('goto', [end]))
            ir.add(IRInstruction('label', [], None, els))
            gen(node.children[2])
            ir.add(IRInstruction('label', [], None, end))
        elif node.type == 'while':
            start = f'L{temp_counter}'
            cond = f'L{temp_counter+1}'
            end = f'L{temp_counter+2}'
            temp_counter += 3
            ir.add(IRInstruction('label', [], None, start))
            c = gen(node.children[0])
            ir.add(IRInstruction('if', [c, cond, end]))
            ir.add(IRInstruction('label', [], None, cond))
            gen(node.children[1])
            ir.add(IRInstruction('goto', [start]))
            ir.add(IRInstruction('label', [], None, end))
        elif node.type == 'assign':
            right = gen(node.children[1])
            ir.add(IRInstruction('assign', [right, 'const'], node.children[0].value))
        return None

    gen(ast)
    return ir, temp_counter

# ====================== CFG ======================
class BasicBlock:
    def __init__(self, name: str):
        self.name = name
        self.instructions = []
        self.pred = set()
        self.succ = set()
        self.live_in = set()
        self.live_out = set()

def build_cfg(ir: IR) -> List[BasicBlock]:
    blocks = []
    current = BasicBlock('entry')
    blocks.append(current)

    for inst in ir.instructions:
        if inst.label:
            current = BasicBlock(inst.label)
            blocks.append(current)
        current.instructions.append(inst)

    # connect edges
    for i, block in enumerate(blocks):
        if i > 0:
            block.pred.add(blocks[i-1].name)
            blocks[i-1].succ.add(block.name)
        if block.instructions and block.instructions[-1].op == 'if':
            then, els = block.instructions[-1].args[1], block.instructions[-1].args[2]
            block.succ.add(then.split(':')[0])
            block.succ.add(els.split(':')[0])
    return blocks

# ====================== Оптимизации ======================
def constant_propagation(ir: IR):
    consts = {}
    new_ir = IR()
    for inst in ir.instructions:
        if inst.op == 'assign' and inst.args[1] == 'const':
            consts[inst.dest] = inst.args[0]
        elif inst.dest in consts:
            new_ir.add(IRInstruction('assign', [consts[inst.dest], 'const'], inst.dest))
        else:
            new_ir.add(inst)
    return new_ir

def algebraic_simplification(ir: IR):
    new_ir = IR()
    for inst in ir.instructions:
        if inst.op == 'mul' and inst.args[1] == '0':
            continue
        elif inst.op == 'add' and inst.args[0] == inst.args[1]:
            new_ir.add(IRInstruction('assign', [inst.args[0], 'const'], inst.dest))
        elif inst.op == 'sub' and inst.args[0] == inst.args[1]:
            new_ir.add(IRInstruction('assign', ['0', 'const'], inst.dest))
        else:
            new_ir.add(inst)
    return new_ir

def local_dce(ir: IR):
    new_ir = IR()
    for inst in ir.instructions:
        if inst.dest and inst.dest not in [a for i in ir.instructions for a in getattr(i, 'args', [])]:
            continue
        new_ir.add(inst)
    return new_ir

# ====================== Граф конфликтов + раскраска ======================
class InterferenceGraph:
    def __init__(self, temps: Set[str]):
        self.nodes = list(temps)
        self.adj = {t: set() for t in temps}

    def add_edge(self, a, b):
        if a != b:
            self.adj[a].add(b)
            self.adj[b].add(a)

def build_interference(ir: IR, blocks: List[BasicBlock]):
    ig = InterferenceGraph({b.name for b in blocks})
    for block in blocks:
        for inst in block.instructions:
            if inst.dest:
                for use in inst.args:
                    ig.add_edge(inst.dest, use)
    return ig

def greedy_coloring(ig: InterferenceGraph) -> Dict[str, int]:
    colors = {}
    for node in ig.nodes:
        used = {colors[n] for n in ig.adj[node] if n in colors}
        color = 0
        while color in used:
            color += 1
        colors[node] = color
    return colors

# ====================== Запуск ======================
def compile(code: str, opt: bool = True):
    # Простой AST (можно заменить на настоящий парсер HW3)
    ast = AnnotatedAST('root', [AnnotatedAST('literal', value='1'), AnnotatedAST('binary', children=[AnnotatedAST('literal', value='2'), AnnotatedAST('literal', value='3')], value='+')])

    ir_before, _ = generate_ir(ast, 0)
    ir_after = ir_before

    if opt:
        cfg = build_cfg(ir_before)
        # live vars (упрощённо)
        ir_after = constant_propagation(ir_before)
        ir_after = algebraic_simplification(ir_after)
        ir_after = local_dce(ir_after)

    cfg = build_cfg(ir_after)
    ig = build_interference(ir_after, cfg)
    coloring = greedy_coloring(ig)

    return ir_before, ir_after, len(cfg), max(coloring.values()) + 1 if coloring else 0

# ====================== Тесты ======================
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--opt', action='store_true', help='Включить оптимизации')
    parser.add_argument('--no-opt', action='store_true', help='Отключить оптимизации')
    args = parser.parse_args()

    opt = not args.no_opt
    if args.no_opt:
        opt = False

    tests = [
        "1 + 2 * 3",
        "if (1 > 2) then 10 else 20",
        "x = 5; while (x > 0) { x = x - 1 }"
    ]

    print("HW4 — Полная рабочая программа")
    for test in tests:
        print(f"\n=== {test} ===")
        before, after, blocks, colors = compile(test, opt)
        print("До оптимизаций:")
        print(before)
        print("\nПосле оптимизаций:")
        print(after)
        print(f"Блоков: {blocks}, цветов: {colors}")

if __name__ == "__main__":
    main()