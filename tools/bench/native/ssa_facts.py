"""Reads the SSA that src/tests/helpers/facts.tw writes, and says what follows from the questions that were answered on the way to a block, for
tools/bench/native/known_facts.py.

This is for counting, and no model of what the compiler may leave out: numbers are taken to fit, and what the language does not change counts as
constant also where the runtime writes it somewhere else.
"""
import collections
import sys

sys.setrecursionlimit(100000)

OPPOSITE = {'Equal': 'NotEqual', 'Less': 'GreaterEqual', 'Greater': 'LessEqual', 'LessUnsigned': 'GreaterEqualUnsigned',
            'GreaterUnsigned': 'LessEqualUnsigned'}
OPPOSITE.update({b: a for a, b in OPPOSITE.items()})
COMPARE = {'Equal': lambda a, b: a == b, 'NotEqual': lambda a, b: a != b, 'Less': lambda a, b: a < b, 'LessEqual': lambda a, b: a <= b,
           'Greater': lambda a, b: a > b, 'GreaterEqual': lambda a, b: a >= b}
SAME_NUMBER = ('WithSign', 'WithZeros', 'LowerHalf', 'AsAddress', 'AsReference')
CAN_BE_LEFT_OUT = ('int', 'float', 'address', 'stack', 'calc', 'convert', 'compare', 'overflows', 'either', 'read')
# What an analysis does at most for one question.
MOST_STEPS = 3000

Block = collections.namedtuple('Block', 'id params steps end n')


def read(base):
    """(name, kinds, blocks) of each function of BASE.ssa, with how often each block ran, from BASE.counted."""
    counts = memoryview(open(f'{base}.counted', 'rb').read()).cast('Q')
    functions, at = [], 0
    with open(f'{base}.ssa') as f:
        for line in f:
            line = line.rstrip('\n')
            if line[0] == 'F':
                _, name, kinds = line.split(' ')
                functions.append((name, kinds, []))
            elif line[0] == 'B':
                blocks = functions[-1][2]
                blocks.append(Block(len(blocks), split(line[2:]), [], [], counts[at]))
                at += 1
            else:
                what, _, results, op = line.split('\t', 3)
                if what == 'S':
                    functions[-1][2][-1].steps.append((split(results), op.split(' ')))
                else:
                    functions[-1][2][-1].end.extend(op.split(' '))
    assert at == len(counts)
    return functions


def split(text):
    return [x for x in text.split(',') if x]


def targets(end):
    if end[0] == 'go':
        return [int(end[1])]
    if end[0] == 'branch':
        return [int(end[2]), int(end[3])]
    if end[0] == 'choose':
        return list(dict.fromkeys([int(x) for x in split(end[2])] + [int(end[3])]))
    return []


def arguments(op):
    """Of a call, or a jump with values."""
    return split(op[-1]) if len(op) > {'call': 3, 'tail': 3, 'go': 2, 'return': 1}[op[0]] else []


def used(op):
    kind = op[0]
    if kind in ('calc', 'compare', 'overflows'):
        return op[2:4]
    if kind in ('convert', 'choose', 'branch'):
        return [op[2]] if kind == 'convert' else [op[1]]
    if kind == 'either':
        return op[1:4]
    if kind in ('read', 'readcell', 'write', 'publish', 'writecell', 'swap'):
        return op[1:2] + [x for x in op[2:3] if x != '-'] + ([] if kind.startswith('read') else op[6:])
    if kind in ('call', 'tail'):
        return (op[2:3] if op[1] == 'closure' else []) + arguments(op)
    if kind in ('go', 'return'):
        return arguments(op)
    return []


def calculated(op, a, b):
    """A name for the result, the same one for some ways to write the same."""
    numbers = {'Add': lambda: a + b, 'Sub': lambda: a - b, 'Mul': lambda: a * b, 'And': lambda: a & b, 'Or': lambda: a | b, 'Xor': lambda: a ^ b,
               'ShiftLeft': lambda: a << (b & 63), 'ShiftRight': lambda: a >> (b & 63)}
    if isinstance(a, int) and isinstance(b, int) and op in numbers:
        return numbers[op]()
    if op in ('Add', 'Mul', 'And', 'Or', 'Xor') and (isinstance(a, int) or not isinstance(b, int) and repr(a) > repr(b)):
        a, b = b, a
    if b == 0 and op in ('Add', 'Sub', 'Or', 'Xor', 'ShiftLeft', 'ShiftRight', 'ShiftRightUnsigned') or b == 1 and op in ('Mul', 'DivSigned'):
        return a
    if b == 0 and op in ('And', 'Mul'):
        return 0
    if op == 'Sub' and isinstance(b, int):
        return calculated('Add', a, -b)
    if op == 'Add' and isinstance(b, int) and isinstance(a, tuple) and a[0] == 'Add' and isinstance(a[2], int):
        return calculated('Add', a[1], a[2] + b)
    return op, a, b


def compared(op, a, b):
    if isinstance(a, int) and isinstance(b, int) and op in COMPARE:
        return int(COMPARE[op](a, b))
    return 'compare', op, a, b


def with_value(name, old, new):
    """The name when `old` is `new`."""
    if name == old:
        return new
    if not isinstance(name, tuple):
        return name
    parts = [with_value(x, old, new) if isinstance(x, (tuple, str)) else x for x in name]
    if parts[0] == 'compare':
        return compared(*parts[1:])
    return calculated(*parts) if parts[0] in ('Add', 'Sub', 'And') else tuple(parts)


class Function:
    """Values have names, which are numbers, texts of values, or tuples. Equal names are equal values."""

    def __init__(self, name, kinds, blocks):
        self.symbol, self.kinds, self.blocks = name, kinds, blocks
        self.before = [[] for _ in blocks]
        for b in blocks:
            for to in targets(b.end):
                self.before[to].append(b.id)
        self.made, self.at, self.parameter = {}, {}, {}
        for b in blocks:
            for i, v in enumerate(b.params):
                self.at[v], self.parameter[v] = b.id, (b.id, i)
            for results, op in b.steps:
                for v in results:
                    self.at[v], self.made[v] = b.id, op
        self._dominators()
        self.fails = [False] * len(blocks)
        for b in reversed(blocks):
            ways = targets(b.end)
            self.fails[b.id] = b.end[0] in ('trap', 'never') or bool(ways) and all(self.fails[to] for to in ways)
        self.loops = [set() for _ in blocks]
        for b in blocks:
            for to in targets(b.end):
                for inside in range(to, b.id + 1):
                    self.loops[inside].add(to)
        # Where it writes to objects that others have made. What it reads there has no name that lasts.
        self.written = {(op[4], op[5]) for b in blocks for _, op in b.steps
                        if op[0] in ('write', 'publish') and not self.is_stack(op[1]) and not self.is_new(op[1])}
        self.names, self.facts_at = {}, {}

    def _dominators(self):
        self.above = [None] * len(self.blocks)
        self.above[0] = 0
        changed = True
        while changed:
            changed = False
            for b in range(1, len(self.blocks)):
                new = None
                for p in self.before[b]:
                    if self.above[p] is not None:
                        new = p if new is None else self._common(p, new)
                changed = changed or new != self.above[b]
                self.above[b] = new
        # What is never reached is below the first one.
        self.above = [a or 0 for a in self.above]

    def _common(self, a, b):
        while a != b:
            a, b = (self.above[a], b) if a > b else (a, self.above[b])
        return a

    def dominates(self, a, b):
        while b > a:
            b = self.above[b]
        return a == b

    def is_stack(self, v):
        return v in self.made and self.made[v][0] == 'stack'

    def is_new(self, v):
        if v in self.parameter and self.at[v]:
            b, i = self.parameter[v]
            return any(a in self.made and self.made[a][:3] == ['call', 'c', 'tw_allocate_slowly'] for p in self.before[b] for a in self.handed(p)[i:i + 1])
        return v in self.made and self.made[v][:2] == ['call', 'c']

    def kind(self, v):
        return self.kinds[int(v[1:])]

    def handed(self, b):
        end = self.blocks[b].end
        return arguments(end) if end[0] == 'go' else []

    def name(self, v):
        if v not in self.names:
            self.names[v] = v
            self.names[v] = self._name(v)
        return self.names[v]

    def _name(self, v):
        if v in self.parameter:
            b, i = self.parameter[v]
            given = {self.handed(p)[i] for p in self.before[b]} - {v} if b else set()
            if len(given) == 1:
                a = given.pop()
                if self.at[a] <= b and a not in self.blocks[b].params:
                    return self.name(a)
            return v
        op = self.made[v]
        kind = op[0]
        if kind == 'int':
            return int(op[1])
        if kind in ('float', 'address'):
            return tuple(op)
        if kind == 'stack':
            return 'stack'
        if kind == 'convert':
            return self.name(op[2]) if op[1] in SAME_NUMBER else (op[1], self.name(op[2]))
        if kind == 'either':
            return ('either', *map(self.name, op[1:4]))
        if kind == 'calc':
            return calculated(op[1], self.name(op[2]), self.name(op[3]))
        if kind == 'compare':
            a, b = self.name(op[2]), self.name(op[3])
            if op[1] == 'Equal' and b == 0 and isinstance(a, tuple) and a[0] == 'compare' and self.kind(self.made[op[2]][2]) != 'f':
                return compared(OPPOSITE[a[1]], *a[2:])
            return compared(op[1], a, b)
        if kind == 'overflows':
            return kind, op[1], self.name(op[2]), self.name(op[3])
        if kind == 'read' and not self.is_stack(op[1]) and (op[6] == 'Never' or (op[4], op[5]) not in self.written):
            return self.name_of_read(op)
        return v

    def name_of_read(self, op):
        return 'read', self.name(op[1]), op[2] if op[2] == '-' else self.name(op[2]), op[3], int(op[4]), op[5]

    # ── What was answered on the way ──

    def facts(self, b):
        """What holds in the block: ('le', a, b, n) for a <= b + n, ('equal', a, b), ('other', a, b), and ('answer', op, a, b)."""
        known = self._known(b)
        while known:
            fact, known = known
            yield fact

    def _known(self, b):
        if b not in self.facts_at:
            known = self._known(self.above[b]) if b else None
            if len(self.before[b]) == 1:
                end = self.blocks[self.before[b][0]].end
                if end[0] == 'branch' and end[2] != end[3]:
                    known = learn(known, self.name(end[1]), int(end[2]) == b)
                elif end[0] == 'choose' and int(end[3]) != b and split(end[2]).count(str(b)) == 1:
                    known = ('equal', self.name(end[1]), split(end[2]).index(str(b))), known
            self.facts_at[b] = known
        return self.facts_at[b]

    def _in_each_round(self, v, holds):
        """Whether it holds for each value that a parameter can get, in the block that hands it over."""
        b, i = self.parameter.get(v, (0, 0)) if isinstance(v, str) else (0, 0)
        return b > 0 and all(holds(self.name(self.handed(p)[i]), p) for p in self.before[b])

    def at_most(self, v, limit, n, b, asked=None, steps=None):
        """Whether v <= limit + n in the block b. After "ABCD: eliminating array bounds checks on demand" by Bodik, Gupta and Sarkar: the same
        question again is answered by yes if it came through a round of a loop, and not for less than before."""
        asked, steps = asked or {}, steps or [MOST_STEPS]
        steps[0] -= 1
        if steps[0] <= 0:
            return False
        if v == limit:
            return n >= 0
        if isinstance(v, int):
            return v <= limit + n if isinstance(limit, int) else self.at_least(limit, v - n, b, {}, steps)
        key = v, limit
        if key in asked:
            return asked[key] is not None and n >= asked[key]
        here = {**asked, key: None}

        def less(a, more, x=limit, b=b):
            return self.at_most(a, x, n + more, b, here, steps)

        def positive(a, from_=0):
            return self.at_least(a, from_, b, {}, steps)
        if isinstance(v, tuple):
            op, rest = v[0], v[1:]
            a, c = (*rest, None, None)[:2]
            if (op == 'Add' and isinstance(c, int) and less(a, -c)
                    or op == 'Sub' and positive(c) and less(a, 0)
                    or op == 'And' and any(positive(x) and less(x, 0) for x in rest)
                    or op in ('ShiftRight', 'ShiftRightUnsigned') and positive(a) and less(a, 0)
                    or op == 'DivSigned' and positive(c, 1) and positive(a) and less(a, 0)
                    or op == 'RemSigned' and positive(c, 1) and less(c, 1)
                    or op == 'either' and less(c, 0) and less(rest[2], 0)
                    or op == 'read' and v[5] == '1' and less(255, 0)):
                return True
        if isinstance(limit, tuple) and limit[0] == 'Add' and isinstance(limit[2], int) and less(v, limit[2], limit[1]):
            return True
        for fact in self.facts(b):
            if (fact[0] == 'le' and fact[1] == v and less(fact[2], -fact[3])
                    or fact[0] == 'equal' and (fact[1] == v and less(fact[2], 0) or fact[2] == v and less(fact[1], 0))):
                return True
        return self._in_each_round(v, lambda a, p: self.at_most(a, limit, n, p, {**asked, key: n}, steps))

    def at_least(self, v, n, b, asked=None, steps=None):
        asked, steps = asked or {}, steps or [MOST_STEPS]
        steps[0] -= 1
        if steps[0] <= 0:
            return False
        if isinstance(v, int):
            return v >= n
        if v in asked:
            return asked[v] is not None and n <= asked[v]
        here = {**asked, v: None}

        def more(a, m):
            return self.at_least(a, m, b, here, steps)
        if isinstance(v, tuple):
            op, rest = v[0], v[1:]
            a, c = (*rest, None, None)[:2]
            # Lengths, sizes, bytes and numbers of variants have at most 4 bytes, and are never negative.
            if (n <= 0 and (op == 'read' and v[5] in ('1', '4') or op in ('compare', 'ShiftRightUnsigned'))
                    or op == 'Add' and isinstance(c, int) and more(a, n - c)
                    or n <= 0 and op in ('Add', 'Mul') and more(a, 0) and more(c, 0)
                    or op == 'Sub' and self.at_most(c, a, -n, b, {}, steps)
                    or n <= 0 and op == 'And' and (more(a, 0) or more(c, 0))
                    or n <= 0 and op in ('ShiftRight', 'RemSigned') and more(a, 0)
                    or n <= 0 and op == 'DivSigned' and more(a, 0) and more(c, 1)
                    or op == 'either' and more(c, n) and more(rest[2], n)):
                return True
        for fact in self.facts(b):
            if (fact[0] == 'le' and fact[2] == v and more(fact[1], n + fact[3])
                    or fact[0] == 'equal' and fact[1] == v and more(fact[2], n)):
                return True
        if ('other', v, n - 1) in self.facts(b) and self.at_least(v, n - 1, b, {}, [50]):
            return True
        return self._in_each_round(v, lambda a, p: self.at_least(a, n, p, {**asked, v: n}, steps))

    def answer(self, question, b):
        """True or False if the block b knows it, or else None."""
        if isinstance(question, int):
            return question != 0
        facts = list(self.facts(b))
        if not isinstance(question, tuple) or question[0] != 'compare':
            if ('equal', question, 0) in facts:
                return False
            if ('other', question, 0) in facts:
                return True
            if isinstance(question, tuple) and question[0] in ('And', 'Or'):
                parts = [self.answer(x, b) if isinstance(x, tuple) and x[0] == 'compare' else None for x in question[1:]]
                ends = question[0] == 'Or'
                return ends if ends in parts else None if None in parts else not ends
            return None
        _, op, a, c = question
        for yes, same in ((True, op), (False, OPPOSITE[op])):
            if ('answer', same, a, c) in facts:
                return yes
        if op in ('Equal', 'NotEqual'):
            if not isinstance(c, int):
                return None
            numbers = [f[2] for f in facts if f[0] == 'equal' and f[1] == a and isinstance(f[2], int)]
            if numbers:
                return (numbers[0] == c) == (op == 'Equal')
            return op == 'NotEqual' if self.at_least(a, c + 1, b) or self.at_most(a, c, -1, b) else None
        unsigned, op = 'Unsigned' in op, op.replace('Unsigned', '')
        turned, apart = op.startswith('Greater'), 0 if op in ('LessEqual', 'Greater') else -1
        if self.at_most(a, c, apart, b) and (not unsigned or self.at_least(a, 0, b)):
            return not turned
        if not unsigned and self.at_most(c, a, -1 - apart, b):
            return turned
        return None


def learn(known, question, yes):
    if isinstance(question, int):
        return known
    if isinstance(question, tuple) and question[0] == ('And' if yes else 'Or'):
        return learn(learn(known, question[1], yes), question[2], yes)
    if not isinstance(question, tuple) or question[0] != 'compare':
        return ('other' if yes else 'equal', question, 0), known
    _, op, a, b = question
    op = op if yes else OPPOSITE[op]
    known = ('answer', op, a, b), known
    if op in ('Equal', 'NotEqual'):
        return ('equal' if op == 'Equal' else 'other', a, b), known
    apart = 0 if 'Equal' in op else -1
    if op.startswith('Less'):
        known = ('le', a, b, apart), known
        # The limits that are asked for like this are lengths.
        return (('le', 0, a, 0), known) if 'Unsigned' in op else known
    return known if 'Unsigned' in op else (('le', b, a, apart), known)


class Cost:
    """About how many instructions each step becomes, and which go away with a question."""

    def __init__(self, f):
        self.f, self.uses, self.users = f, collections.Counter(), collections.defaultdict(list)
        self.where = {}
        for b in f.blocks:
            for results, op in [*b.steps, ([], b.end)]:
                for v in results:
                    self.where[v] = b, results, op
                for v in used(op):
                    self.uses[v] += 1
                    self.users[v].append(' '.join(op[:2]) if op[0] in ('calc', 'compare') else op[0])

    def step(self, results, op):
        kind, users = op[0], self.users[results[0]] if results else []
        if kind == 'int':
            # Others are in the instruction that needs them.
            return int(any(u in ('call', 'tail', 'go', 'return') for u in users))
        if kind == 'stack' or kind == 'convert' and op[1] in SAME_NUMBER[1:]:
            return 0
        if kind == 'compare':
            return 0 if all(u in ('branch', 'compare Equal', 'calc And', 'calc Or') for u in users) else 2
        if kind == 'overflows':
            # The instruction that calculates says it, except for a product.
            return 2 if op[1] == 'Mul' else 0
        if kind == 'calc':
            if op[1] == 'ShiftLeft' and users and all(u == 'calc Add' for u in users) or op[1] == 'And' and users == ['branch']:
                return 0
            return 2 if op[1] == 'RemSigned' else 1
        return {'call': 1 + len(arguments(op)) if kind == 'call' else 0, 'check': 5, 'swap': 4}.get(kind, 1)

    def end(self, end):
        if end[0] == 'branch':
            question = self.f.name(end[1])
            if not isinstance(question, tuple) or question[0] not in ('compare', 'And', 'Or'):
                return 1
            if question[0] == 'compare':
                return 1 if question[3] == 0 else 2
            return 4 if any(isinstance(x, tuple) and x[0] == 'compare' for x in question[1:]) else 1
        # With what a function does at its start, which is counted there.
        return {'choose': 5, 'return': 7, 'tail': 7 + len(arguments(end)) if end[0] == 'tail' else 0}.get(end[0], 0)

    def block(self, b):
        return sum(self.step(*s) for s in b.steps) + self.end(b.end)

    def all(self):
        return 8 * self.f.blocks[0].n + sum(b.n * self.block(b) for b in self.f.blocks if b.n)

    def without(self, blocks):
        """What goes away with the questions at the end of these blocks, and all that only they need."""
        left, out, done = collections.Counter(self.uses), 0, set()
        waiting = []
        for b in blocks:
            out += b.n * self.end(b.end)
            left[b.end[1]] -= 1
            waiting.append(b.end[1])
        while waiting:
            v = waiting.pop()
            if left[v] > 0 or v in done or v not in self.where:
                continue
            b, results, op = self.where[v]
            if op[0] not in CAN_BE_LEFT_OUT:
                continue
            done.add(v)
            out += b.n * self.step(results, op)
            for a in used(op):
                left[a] -= 1
                waiting.append(a)
        return out
