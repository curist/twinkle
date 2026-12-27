"""Random projects and random edits of them, as steps for boot/tests/replay_edits.tw.

A project is a model: modules with types, functions, methods and values that use each other. The
text of a module is written from the model, so a project starts without errors. An edit changes the
model and writes the text of one module again. The modules that use the changed thing keep their old
text until a later step writes them again too, so they can have errors in between."""
import random
import re

LEAVES = ['Int', 'String', 'Bool', 'Float']
FUNCTION = 'fn(Int) Int'
FUNCTION_VALUE = re.escape('fn(x: Int) Int { x }')


class Type:
    def __init__(self, module, name, kind):
        self.module, self.name, self.kind = module, name, kind
        self.pub, self.doc, self.generic = True, '', False
        self.fields, self.variants, self.target = [], [], None

    def ways(self):
        """The ways to make a value, each with the declared types it needs. A container can be empty,
        so it needs nothing."""
        if self.kind == 'enum':
            ways = [[payload] for _, payload in self.variants]
        else:
            ways = [[t for _, t in self.fields] if self.kind == 'record' else [self.target]]
        return [[t[0] for t in way if isinstance(t, tuple) and isinstance(t[0], Type)] for way in ways]


def heights(t):
    """How deep the smallest value is, for `t` and the types it uses. Those without a finite value
    are left out."""
    used = [t]
    for u in used:
        used += {d: None for way in u.ways() for d in way if d not in used}
    found, height = {}, 0
    while ready := [u for u in used if u not in found and any(all(d in found for d in way) for way in u.ways())]:
        found.update(dict.fromkeys(ready, height))
        height += 1
    return found


class Fn:
    def __init__(self, module, name):
        self.module, self.name = module, name
        self.pub, self.doc, self.bound, self.generic = True, '', '', False
        self.params, self.ret, self.shown, self.self_type = [], 'Int', True, None
        self.body, self.extra = 0, ''


class Value:
    def __init__(self, module, name, type):
        self.module, self.name, self.type, self.pub, self.seed = module, name, type, True, 0


class Module:
    def __init__(self, name):
        self.name, self.doc, self.types, self.fns, self.values = name, '', [], [], []
        # The other module, and how it is imported: 'module', 'alias' or 'names'.
        self.imports, self.gap, self.statement, self.unused = {}, 0, False, False
        self.on_disk = False


class Project:
    def __init__(self, seed):
        self.r = random.Random(seed)
        self.modules, self.count = [], 0
        self.text = {}
        for _ in range(self.r.randint(3, 6)):
            self.add_module()

    def fresh(self, prefix):
        self.count += 1
        return f'{prefix}{self.count}'

    # ── The model ──
    def add_module(self):
        r, m = self.r, Module(self.fresh('m'))
        m.on_disk = r.random() < .5
        for other in self.modules:
            if r.random() < .6:
                m.imports[other] = r.choice(['module', 'alias', 'names', 'names'])
        self.modules.append(m)
        for _ in range(r.randint(1, 3)):
            self.add_type(m)
        for _ in range(r.randint(2, 4)):
            self.add_fn(m)
        if r.random() < .3:
            self.add_value(m)
        return m

    def visible_types(self, m):
        return m.types + [t for o in m.imports for t in o.types if t.pub]

    def some_type(self, m, depth=2, generic=False):
        """`Int`, ('Vector', type), or a declared (Type, argument or None)."""
        r = self.r
        if generic and r.random() < .3:
            return 'T'
        if depth and r.random() < .35:
            kind = r.choice(['Vector', 'Option', 'Dict'])
            return kind, self.some_type(m, depth - 1, generic)
        known = self.visible_types(m)
        if known and r.random() < .6:
            t = r.choice(known)
            return t, r.choice(LEAVES) if t.generic else None
        return r.choice(LEAVES)

    def add_type(self, m):
        r = self.r
        t = Type(m, self.fresh('T'), r.choice(['record', 'record', 'enum', 'alias']))
        t.pub, t.generic = r.random() < .75, r.random() < .25 and t.kind != 'alias'
        self.fill_type(m, t)
        m.types.append(t)
        return t

    def fill_type(self, m, t):
        # Modules that import each other can have types that need each other. That is fine as long
        # as a value can end somewhere, which an alias of itself or a record inside itself cannot.
        self.draw_type(m, t)
        while t not in heights(t):
            self.draw_type(m, t)

    def draw_type(self, m, t):
        r = self.r
        if t.kind == 'record':
            t.fields = [(self.fresh('f'), self.some_type(m, 1, t.generic)) for _ in range(r.randint(1, 3))]
        elif t.kind == 'enum':
            t.variants = [(self.fresh('V'), self.some_type(m, 1, t.generic) if r.random() < .5 else None)
                          for _ in range(r.randint(1, 3))]
        else:
            t.target = self.some_type(m, 1)

    def add_fn(self, m):
        r = self.r
        f = Fn(m, self.fresh('g'))
        f.pub, f.generic = r.random() < .75, r.random() < .35
        if f.generic:
            f.bound = r.choice(['', '', 'Eq', 'Stringify', 'Eq + Stringify'])
        own = [t for t in m.types if t.kind != 'alias' and (t.pub or not f.pub)]
        if own and r.random() < .4:
            f.self_type = r.choice(own)
        f.params = [(self.fresh('p'), self.some_type(m, 1, f.generic)) for _ in range(r.randint(0, 2))]
        if f.generic:
            f.params.insert(0, (self.fresh('p'), 'T'))
        f.ret, f.body = self.some_type(m, 1), r.random()
        f.shown, f.extra = r.random() < .7, r.choice(['', 'bad'])
        f.doc = r.choice(['', f'About {f.name}.'])
        m.fns.append(f)
        return f

    def add_value(self, m):
        m.values.append(Value(m, self.fresh('v'), self.some_type(m, 1)))

    # ── The text ──
    def write(self, m):
        self.text[m] = Writer(self, m).module()


class Writer:
    """Writes one module. Its choices depend only on the module, so the same model gives the same text."""

    def __init__(self, project, m):
        self.p, self.m = project, m
        self.names = {}

    def alias(self, o):
        return f'{o.name}x' if self.m.imports[o] == 'alias' else o.name

    def name(self, thing):
        o = thing.module
        if o is self.m:
            return thing.name
        if self.m.imports[o] == 'names':
            self.names.setdefault(o, {})[thing.name] = True
            return thing.name
        return f'{self.alias(o)}.{thing.name}'

    def known(self, t):
        """Whether the module can still write the type."""
        if t is None or t == 'T':
            return t == 'T' and self.of_t is not None
        if isinstance(t, str):
            return True
        if isinstance(t[0], str):
            return self.known(t[1])
        d = t[0]
        there = d in d.module.types and (d.module is self.m or d.pub and d.module in self.m.imports)
        return there and (t[1] is not None) == d.generic and (t[1] is None or self.known(t[1]))

    def type(self, t):
        if not self.known(t):
            return 'Int'
        if isinstance(t, str):
            return t
        if t[0] == 'Vector':
            return f'Vector<{self.type(t[1])}>'
        if t[0] == 'Option':
            return f'{self.type(t[1])}?' if t[1] != 'T' else 'Option<T>'
        if t[0] == 'Dict':
            return f'Dict<String, {self.type(t[1])}>'
        return self.name(t[0]) + (f'<{self.type(t[1])}>' if t[1] is not None else '')

    def fill(self, t, arg):
        if t == 'T':
            return arg
        if isinstance(t, str):
            return t
        return t[0], self.fill(t[1], arg) if t[1] is not None else None

    def value(self, r, t, depth=3):
        """An expression of the type `t`."""
        if not self.known(t):
            t = 'Int'
        if depth > 0 and r.random() < .5:
            call = self.call(r, t, depth)
            if call:
                return call
        if t == 'Int':
            return str(r.randint(0, 99))
        if t == 'String':
            return f'"s{r.randint(0, 99)}"'
        if t == 'Bool':
            return r.choice(['true', 'false'])
        if t == 'Float':
            return f'{r.randint(0, 99)}.5'
        if t == FUNCTION:
            return 'fn(x: Int) Int { x }'
        if t == 'T':
            return self.of_t
        kind, arg = t
        # From here on only the smallest values, so that the value of a recursive type ends.
        ends = depth < -6
        if ends and isinstance(kind, str):
            return {'Vector': '[]', 'Option': 'Option.None', 'Dict': 'Dict.new()'}[kind]
        if kind == 'Vector':
            return f'[{self.value(r, arg, depth - 1)}]'
        if kind == 'Option':
            return f'Option.Some({self.value(r, arg, depth - 1)})'
        if kind == 'Dict':
            return f'Dict.new().set("k", {self.value(r, arg, depth - 1)})'
        if kind.kind == 'alias':
            return self.value(r, kind.target, depth) if self.known(kind.target) else 'error("alias")'
        inner = depth - 1
        if kind.kind == 'record':
            fields = ', '.join(f'{n}: {self.part(r, kind, t, arg, inner)}' for n, t in kind.fields)
            return f'{self.name(kind)}.{{ {fields} }}'
        v, payload = self.smallest(kind) if ends else r.choice(kind.variants)
        return f'{self.name(kind)}.{v}' + (f'({self.part(r, kind, payload, arg, inner)})' if payload else '')

    def smallest(self, enum):
        """The variant that needs the least depth."""
        found = heights(enum)
        return min(zip(enum.variants, enum.ways()),
                   key=lambda x: max((found.get(d, len(found)) for d in x[1]), default=-1))[0]

    def part(self, r, owner, t, arg, depth):
        t = self.fill(t, arg)
        return self.value(r, t, depth) if self.known(t) or owner.module is self.m else 'error("part")'

    def call(self, r, t, depth):
        """A call or a value with the result `t`, if one is known."""
        found = []
        for o in [self.m, *self.m.imports]:
            for f in o.fns:
                if f.ret == t and (o is self.m or f.pub) and f is not self.current and (o is not self.m or f.shown):
                    found.append(f)
            for v in o.values:
                if v.type == t and o is not self.m and v.pub:
                    found.append(v)
        if not found:
            return None
        f = r.choice(found)
        if isinstance(f, Value):
            return self.name(f)
        arg = 'Int' if self.of_t is None or r.random() < .7 else 'T'
        if arg == 'T' and f.bound:
            arg = 'String'
        return self.call_of(r, f, arg, depth)

    def call_of(self, r, f, arg, depth):
        """A call of `f` with `arg` as its type argument, if the types of its parameters are known."""
        args = []
        for _, p in f.params:
            p = self.fill(p, arg)
            if not self.known(p):
                return None
            args.append(self.value(r, p, depth - 1))
        if f.self_type:
            s = f.self_type, 'Int' if f.self_type.generic else None
            if not self.known(s):
                return None
            receiver = self.value(r, s, 0)
            if r.random() < .5:
                return f'({receiver}).{f.name}({", ".join(args)})'
            args.insert(0, receiver)
        return f'{self.name(f)}({", ".join(args)})'

    def module(self):
        m, out = self.m, []
        self.current = self.of_t = None
        for t in m.types:
            out.append(self.declare(t))
        for f in m.fns:
            out.append(self.function(f))
        for v in m.values:
            out.append(f'{"pub " if v.pub else ""}{v.name}: {self.type(v.type)} = {self.plain(v)}\n')
        if m.statement:
            out.append('println("loaded")\n')
        uses = []
        for o, how in m.imports.items():
            if how == 'names':
                names = sorted(self.names.get(o, {}))
                if m.unused:
                    names = sorted({*names, *(f.name for f in o.fns if f.pub)})
                uses.append(f'use {o.name}' + (f'.{{{", ".join(names)}}}' if names else ''))
            else:
                uses.append(f'use {o.name}' + (f' as {o.name}x' if how == 'alias' else ''))
        doc = f'//! {m.doc}\n\n' if m.doc else ''
        return doc + '\n'.join(uses) + '\n\n' + '// gap\n' * m.gap + '\n' + '\n'.join(out)

    def plain(self, v):
        return self.value(random.Random(f'{v.name}{v.seed}'), v.type, 1)

    def declare(self, t):
        head = (f'/// {t.doc}\n' if t.doc else '') + f'{"pub " if t.pub else ""}type {t.name}{"<T>" if t.generic else ""} = '
        self.of_t = 'x' if t.generic else None
        if t.kind == 'record':
            return head + '.{ ' + ', '.join(f'{n}: {self.type(f)}' for n, f in t.fields) + ' }\n'
        if t.kind == 'enum':
            return head + '{ ' + ', '.join(n + (f'({self.type(p)})' if p else '') for n, p in t.variants) + ' }\n'
        return head + self.type(t.target) + '\n'

    def function(self, f):
        r = random.Random(f'{f.name}{f.body}')
        self.current = f
        self.of_t = next((n for n, p in f.params if p == 'T'), None) if f.generic else None
        params = [f'{n}: {self.type(p)}' for n, p in f.params]
        if f.self_type and f.self_type in self.m.types:
            params.insert(0, f'self: {self.type((f.self_type, "Int" if f.self_type.generic else None))}')
        lines = []
        if f.extra == 'key' and self.of_t:
            lines.append(f'  keys: Dict<T, Int> = Dict.new()\n  keys[{self.of_t}] = 1\n')
        if f.extra == 'equal' and self.of_t:
            lines.append(f'  same := {self.of_t} == {self.of_t}\n')
        if f.extra == 'bad':
            # An error once the parameter gets a bound or is used as a key.
            free = [g for o in self.m.imports for g in o.fns if g.generic and not g.bound and g.pub]
            call = self.call_of(r, r.choice(free), FUNCTION, 0) if free else None
            lines.append(f'  _ := {call}\n' if call else '')
        for n in range(r.randint(0, 2)):
            t = r.choice(LEAVES + [(d, 'Int' if d.generic else None) for d in self.p.visible_types(self.m)])
            lines.append(f'  l{n}: {self.type(t)} = {self.value(r, t)}\n')
            if isinstance(t, str) or not self.known(t):
                continue
            if t[0].kind == 'record':
                lines.append(f'  l{n}.{t[0].fields[0][0]}\n')
            if t[0].kind == 'enum':
                v, payload = t[0].variants[0]
                lines.append(f'  case l{n} {{\n    .{v}{"(x)" if payload else ""} => {{}},\n    _ => {{}},\n  }}\n')
        ret = f' {self.type(f.ret)}' if f.shown else ''
        bound = f': {f.bound}' if f.bound else ''
        doc = f'/// {f.doc}\n' if f.doc else ''
        body = f'{"".join(lines)}  {self.value(r, f.ret)}\n'
        return (f'{doc}{"pub " if f.pub else ""}fn {f.name}{f"<T{bound}>" if f.generic else ""}'
                f'({", ".join(params)}){ret} {{\n{body}}}\n')


class Edits:
    """The random steps. Each one returns its name; the changed modules are in `self.changed`."""

    def __init__(self, project):
        self.p, self.r = project, project.r
        self.kinds = [getattr(self, k) for k in dir(self) if k.startswith('edit_')]

    def step(self):
        self.changed = []
        kind = self.r.choice(self.kinds)
        while kind() is False:
            kind = self.r.choice(self.kinds)
        for m in self.changed:
            self.p.write(m)
        if self.r.random() < .4:
            for m in self.p.modules:
                self.p.write(m)
            return kind.__name__[5:] + ', and the others follow'
        return kind.__name__[5:]

    def pick(self, kind=None):
        m = self.r.choice(self.p.modules)
        self.changed.append(m)
        return m, self.r.choice(getattr(m, kind)) if kind and getattr(m, kind) else None

    def pick_generic(self):
        """A generic function, if possible one that another module calls with a function."""
        generic = [f for m in self.p.modules for f in m.fns if f.generic]
        called = [f for f in generic if any(re.search(rf'\b{f.name}\(.*{FUNCTION_VALUE}', text)
                                            for text in self.p.text.values())]
        if not generic: return None
        f = self.r.choice(called or generic)
        self.changed.append(f.module)
        return f

    def refill(self, m, t):
        all_types = m.types
        m.types = all_types[:all_types.index(t)]
        self.p.fill_type(m, t)
        m.types = all_types

    def edit_body(self):
        _, f = self.pick('fns')
        if not f: return False
        f.body = self.r.random()

    edit_body_again = edit_body

    def edit_use_parameter(self):
        f = self.pick_generic()
        if not f: return False
        f.extra = self.r.choice(['', 'key', 'key', 'equal', 'bad', 'bad'])

    edit_use_parameter_again = edit_use_parameter

    def edit_move_lines(self):
        m, _ = self.pick()
        m.gap = self.r.randint(0, 5)

    edit_move_lines_again = edit_move_lines

    def edit_parameter(self):
        m, f = self.pick('fns')
        if not f: return False
        if f.params and self.r.random() < .4:
            f.params.pop()
            f.generic = f.generic and any(p == 'T' for _, p in f.params)
        else:
            f.params.append((self.p.fresh('p'), self.p.some_type(m, 1, f.generic)))

    def edit_parameter_name(self):
        _, f = self.pick('fns')
        if not f or not f.params: return False
        f.params[-1] = self.p.fresh('p'), f.params[-1][1]

    def edit_result(self):
        m, f = self.pick('fns')
        if not f: return False
        f.ret = self.p.some_type(m, 1)

    def edit_annotation(self):
        _, f = self.pick('fns')
        if not f: return False
        f.shown = not f.shown

    def edit_bound(self):
        f = self.pick_generic()
        if not f: return False
        f.bound = self.r.choice(['', 'Eq', 'Stringify', 'Ord', 'Eq + Stringify'])

    edit_bound_again = edit_bound

    def edit_function_doc(self):
        _, f = self.pick('fns')
        if not f: return False
        f.doc = self.r.choice(['', self.p.fresh('Text ')])

    def edit_type_doc(self):
        _, t = self.pick('types')
        if not t: return False
        t.doc = self.r.choice(['', self.p.fresh('Text ')])

    def edit_module_doc(self):
        m, _ = self.pick()
        m.doc = self.r.choice(['', self.p.fresh('Text ')])

    def edit_type(self):
        m, t = self.pick('types')
        if not t: return False
        self.refill(m, t)

    def edit_type_kind(self):
        m, t = self.pick('types')
        if not t or t.generic: return False
        t.kind = self.r.choice(['record', 'enum', 'alias'])
        self.refill(m, t)

    def edit_public(self):
        _, thing = self.pick(self.r.choice(['fns', 'types', 'values']))
        if not thing: return False
        thing.pub = not thing.pub

    def edit_name(self):
        _, thing = self.pick(self.r.choice(['fns', 'types', 'values']))
        if not thing: return False
        thing.name = self.p.fresh(thing.name[0])

    def edit_swap_names(self):
        kind = self.r.choice(['fns', 'types', 'values'])
        m = self.r.choice(self.p.modules)
        if len(getattr(m, kind)) < 2: return False
        a, b = self.r.sample(getattr(m, kind), 2)
        a.name, b.name = b.name, a.name
        self.changed.append(m)

    def edit_order(self):
        m, _ = self.pick()
        self.r.shuffle(m.fns)

    def edit_new_type(self):
        self.p.add_type(self.pick()[0])

    def edit_new_function(self):
        self.p.add_fn(self.pick()[0])

    def edit_new_value(self):
        self.p.add_value(self.pick()[0])

    def edit_value(self):
        m, v = self.pick('values')
        if not v: return False
        v.type, v.seed = self.p.some_type(m, 1), self.r.random()

    def edit_no_value(self):
        m, v = self.pick('values')
        if not v: return False
        m.values.remove(v)

    def edit_no_function(self):
        m, f = self.pick('fns')
        if not f: return False
        m.fns.remove(f)

    def edit_no_type(self):
        m, t = self.pick('types')
        if not t: return False
        m.types.remove(t)

    def edit_statement(self):
        m, _ = self.pick()
        m.statement = not m.statement

    def edit_unused(self):
        m, _ = self.pick()
        m.unused = not m.unused

    def edit_import(self):
        m, _ = self.pick()
        o = self.r.choice(self.p.modules)
        if o is m: return False
        if o in m.imports and self.r.random() < .5:
            del m.imports[o]
        else:
            m.imports[o] = self.r.choice(['module', 'alias', 'names'])

    def edit_cycle(self):
        m, _ = self.pick()
        users = [o for o in self.p.modules if m in o.imports and o not in m.imports]
        if not users: return False
        m.imports[self.r.choice(users)] = 'names'
        if self.r.random() < .8:
            for o in self.p.modules:
                o.values, o.statement = [], False
            self.changed = list(self.p.modules)

    def edit_new_module(self):
        if len(self.p.modules) > 7: return False
        self.changed.append(self.p.add_module())

    def edit_no_module(self):
        loose = [m for m in self.p.modules if not m.on_disk]
        if len(self.p.modules) < 4 or not loose: return False
        m = self.r.choice(loose)
        self.p.modules.remove(m)
        for o in self.p.modules:
            o.imports.pop(m, None)

    def edit_break(self):
        """A step that breaks the text of a module. The next time it is written it is whole again."""
        m, _ = self.pick()
        self.changed.clear()
        text = self.p.text[m]
        at = self.r.randrange(len(text))
        self.p.text[m] = self.r.choice([text[:at], text[:at] + text[at + 1:], text[:at] + '}' + text[at:]])


def steps(seed, count):
    """The states of one project: the name of the edit, and all texts by the name of the file."""
    project = Project(seed)
    for m in project.modules:
        project.write(m)
    edits = Edits(project)
    names = ['start'] + [None] * count
    for n in range(count + 1):
        if n:
            names[n] = edits.step()
        yield names[n], {m.name + '.tw': (project.text[m], m.on_disk) for m in project.modules}
