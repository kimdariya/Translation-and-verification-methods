from collections import defaultdict, deque
import json

class State:
    _id = 0
    def __init__(self):
        self.id = State._id
        State._id += 1
        self.trans = defaultdict(set)
        self.eps = set()

class NFA:
    def __init__(self, start, accept):
        self.start = start
        self.accept = accept

def char_nfa(c):
    s = State()
    a = State()
    s.trans[c].add(a)
    return NFA(s, a)

def concat(n1, n2):
    n1.accept.eps.add(n2.start)
    return NFA(n1.start, n2.accept)

def alt(n1, n2):
    s = State() # новое состояние
    a = State()
    s.eps.add(n1.start) # ε-переход в старт
    s.eps.add(n2.start)
    n1.accept.eps.add(a)
    n2.accept.eps.add(a)
    return NFA(s, a)

def star(n):
    s = State()
    a = State()
    s.eps.add(n.start)
    s.eps.add(a)
    n.accept.eps.add(n.start)
    n.accept.eps.add(a)
    return NFA(s, a)

def plus(n):
    return concat(n, star(n))

def opt(n):
    s = State()
    a = State()
    s.eps.add(n.start)
    s.eps.add(a)
    n.accept.eps.add(a)
    return NFA(s, a)

def parse_regex(regex):
    def parse_class(i):
        """Парсит [ ... ] с поддержкой escapes и ranges"""
        chars = set()
        negate = False
        i += 1
        if i < len(regex) and regex[i] == '^':
            negate = True
            i += 1
        while i < len(regex) and regex[i] != ']':
            if regex[i] == '\\' and i + 1 < len(regex):
                i += 1
                esc = regex[i]
                if esc == 't':
                    chars.add('\t')
                elif esc == 'n':
                    chars.add('\n')
                elif esc == 'r':
                    chars.add('\r')
                else:
                    chars.add(esc)
                i += 1
            elif i + 2 < len(regex) and regex[i+1] == '-' and regex[i+2] != ']':
                start = regex[i]
                end = regex[i+2]
                for k in range(ord(start), ord(end) + 1):
                    chars.add(chr(k))
                i += 3
            else:
                chars.add(regex[i])
                i += 1
        if negate:
            chars = {chr(k) for k in range(128)} - chars
        n = None
        for ch in sorted(chars):
            cn = char_nfa(ch)
            n = alt(n, cn) if n else cn
        return n, i

    def parse(i=0):
        nodes = []
        while i < len(regex):
            c = regex[i]
            if c == '(':
                n, i = parse(i + 1)
                nodes.append(n)
            elif c == ')':
                break
            elif c == '|':
                left = nodes.pop() if nodes else None
                right, i = parse(i + 1)
                nodes.append(alt(left, right) if left else right)
                continue
            elif c == '[':
                n, i = parse_class(i)
                nodes.append(n)
            elif c == '\\':
                i += 1
                nodes.append(char_nfa(regex[i]))
            else:
                nodes.append(char_nfa(c))
            i += 1
            if i < len(regex) and regex[i] in '*+?':
                q = regex[i]
                n = nodes.pop()
                if q == '*':
                    nodes.append(star(n))
                elif q == '+':
                    nodes.append(plus(n))
                else:
                    nodes.append(opt(n))
                i += 1
        if not nodes:
            # пустое
            s = State()
            return NFA(s, s), i
        res = nodes[0]
        for n in nodes[1:]:
            res = concat(res, n)
        return res, i

    nfa, _ = parse()
    return nfa

def epsilon_closure(states):
    stack = list(states)
    closure = set(states)
    while stack:
        s = stack.pop()
        for t in s.eps:
            if t not in closure:
                closure.add(t)
                stack.append(t)
    return frozenset(closure)

def move(states, c):
    res = set()
    for s in states:
        res |= s.trans.get(c, set())
    return res

class DFA:
    def __init__(self):
        self.trans = {}
        self.start = None
        self.accept = {}
        self.skip = {}
        self.prio = {}          # NEW: приоритет accepting-состояний
        self.states = set()
        self.trap = None

def nfa_to_dfa(nfa_list):
    start = State()
    for name, nfa, skip in nfa_list:
        start.eps.add(nfa.start)

    dfa = DFA()
    state_map = {}
    accept_map = {}  # id -> (name, skip, prio)

    q0 = epsilon_closure({start})
    state_map[q0] = 0
    dfa.start = 0
    dfa.states.add(0)

    # приоритет — чем раньше в nfa_list, тем выше
    def best_accept(states):
        best = None
        best_prio = len(nfa_list) + 1
        for s in states:
            for prio, (name, nfa, skip) in enumerate(nfa_list):
                if s == nfa.accept and prio < best_prio:
                    best = (name, skip, prio)
                    best_prio = prio
        return best

    acc = best_accept(q0)
    if acc:
        accept_map[0] = acc

    queue = deque([q0])
    next_id = 1
    alphabet = [chr(i) for i in range(128)]

    while queue:
        current = queue.popleft()
        cur_id = state_map[current]

        for c in alphabet:
            nxt = epsilon_closure(move(current, c))
            if not nxt:
                continue
            if nxt not in state_map:
                state_map[nxt] = next_id
                dfa.states.add(next_id)
                acc = best_accept(nxt)
                if acc:
                    accept_map[next_id] = acc
                queue.append(nxt)
                next_id += 1
            dfa.trans[(cur_id, c)] = state_map[nxt]

    # NEW: сохраняем prio
    dfa.accept = {sid: name for sid, (name, skip, prio) in accept_map.items()}
    dfa.skip = {sid: skip for sid, (name, skip, prio) in accept_map.items()}
    dfa.prio = {sid: prio for sid, (name, skip, prio) in accept_map.items()}

    # ловушка
    trap = next_id
    dfa.trap = trap
    dfa.states.add(trap)
    for s in list(dfa.states):
        for c in alphabet:
            if (s, c) not in dfa.trans:
                dfa.trans[(s, c)] = trap
    for c in alphabet:
        dfa.trans[(trap, c)] = trap

    return dfa

def minimize_dfa(dfa):
    from collections import defaultdict
    partitions = defaultdict(set)
    for s in dfa.states:
        if s == dfa.trap:
            key = ("TRAP",)
        elif s in dfa.accept:
            key = ("ACC", dfa.accept[s], dfa.skip.get(s, False))
        else:
            key = ("NON",)
        partitions[key].add(s)

    partition_list = list(partitions.values())
    worklist = list(partition_list)
    alphabet = [chr(i) for i in range(128)]

    while worklist:
        A = worklist.pop()
        for c in alphabet:
            X = {s for s in dfa.states if dfa.trans.get((s, c)) in A}
            new_partitions = []
            changed = False
            for Y in partition_list:
                inter = Y & X
                diff = Y - X
                if inter and diff:
                    new_partitions.append(inter)
                    new_partitions.append(diff)
                    if Y in worklist:
                        worklist.remove(Y)
                        worklist.append(inter)
                        worklist.append(diff)
                    else:
                        worklist.append(inter if len(inter) <= len(diff) else diff)
                    changed = True
                else:
                    new_partitions.append(Y)
            if changed:
                partition_list = new_partitions

    state_map = {}
    new_dfa = DFA()
    for i, part in enumerate(partition_list):
        for s in part:
            state_map[s] = i
        if dfa.start in part:
            new_dfa.start = i
        if dfa.trap in part:
            new_dfa.trap = i
        # NEW: среди accepting-состояний класса берём с НАИВЫСШИМ приоритетом (мин. prio)
        best_s = None
        best_prio = float("inf")
        for s in part:
            if s in dfa.accept and dfa.prio.get(s, float("inf")) < best_prio:
                best_s = s
                best_prio = dfa.prio[s]
        if best_s is not None:
            new_dfa.accept[i] = dfa.accept[best_s]
            new_dfa.skip[i] = dfa.skip.get(best_s, False)
            new_dfa.prio[i] = dfa.prio.get(best_s, 0)

    new_dfa.states = set(range(len(partition_list)))
    for (s, c), t in dfa.trans.items():
        new_dfa.trans[(state_map[s], c)] = state_map[t]

    return new_dfa

def build_dfa(tokens):
    State._id = 0
    nfa_list = []
    for name, regex, skip in tokens:
        nfa = parse_regex(regex)
        nfa_list.append((name, nfa, skip))
    dfa = nfa_to_dfa(nfa_list)
    size_before = len(dfa.states)
    dfa = minimize_dfa(dfa)
    size_after = len(dfa.states)
    return dfa, size_before, size_after

def dump_dfa(dfa, path_json, path_py):
    data = {
        "start": dfa.start,
        "trap": dfa.trap,
        "accept": {str(k): v for k, v in dfa.accept.items()},
        "skip": {str(k): v for k, v in dfa.skip.items()},
        "transitions": {f"{s},{c}": t for (s, c), t in dfa.trans.items()},
    }
    with open(path_json, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    with open(path_py, "w", encoding="utf-8") as f:
        f.write("# Auto-generated DFA transition table\n")
        f.write(f"START = {dfa.start}\n")
        f.write(f"TRAP = {dfa.trap}\n")
        f.write(f"ACCEPT = {repr(dfa.accept)}\n")
        f.write(f"SKIP = {repr(dfa.skip)}\n")
        f.write("TRANS = {\n")
        for (s, c), t in sorted(dfa.trans.items()):
            f.write(f"    ({s}, {repr(c)}): {t},\n")
        f.write("}\n")