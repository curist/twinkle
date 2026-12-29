"""Vectors of Int, Float, Bool, Byte and a record that move between places, in one module.

The compiler can store a vector of the first four in several ways and has to convert it wherever two places
differ: variables, records, enums, tuples, closures, helpers and variables of the top level.
Vectors of
the record share the array of their last elements with the versions made from them by appending.
Statements are generated together with functions that do the same to a model."""
import random

from case import Program, Ran

TYS = ["Int", "Float", "Bool", "Byte", "Item"]
# element = f(int expr): Twinkle text, and the model's integer image of it
MK = {
    "Int": lambda e: f"({e})",
    "Float": lambda e: f"Int.to_float({e})",
    "Bool": lambda e: f"(({e}) % 2 == 1)",
    "Byte": lambda e: f"mb({e})",
    "Item": lambda e: f"Item.{{ n: {e} }}",
}
IMG = {"Int": lambda n: n, "Float": lambda n: n, "Bool": lambda n: n % 2, "Byte": lambda n: n % 256, "Item": lambda n: n}
TOI = {
    "Int": lambda e: f"({e})",
    "Float": lambda e: f"Float.to_int({e})",
    "Bool": lambda e: f"(if {e} {{ 1 }} else {{ 0 }})",
    "Byte": lambda e: f"({e}).to_int()",
    "Item": lambda e: f"({e}).n",
}


def prelude():
    out = ["fn mb(n: Int) Byte {\n  case Byte.from_int(n % 256) {\n    .Some(b) => b,\n    .None => error(\"byte\"),\n  }\n}"]
    out.append("type Item = .{ n: Int }")
    out.append("fn idv<T>(x: T) T { x }")
    for t in TYS:
        V = f"Vector<{t}>"
        out += [
            f"type R{t} = .{{ x: Int, vs: {V} }}",
            f"type E{t} = {{ No{t}, Has{t}({V}) }}",
            f"fn h{t}(v: {V}) Int {{\n  s := v.len()\n  for x in v {{ s = (s * 31 + {TOI[t]('x')}) % 1000003 }}\n  s\n}}",
            f"fn mk{t}(n: Int) {V} {{ collect i in 0..n {{ {MK[t]('i')} }} }}",
            f"fn grow{t}(v: {V}, k: Int) {V} {{\n  for i in 0..k {{ v = .append({MK[t]('i')}) }}\n  v\n}}",
            f"fn at{t}(v: {V}, i: Int) Int {{ {TOI[t]('v[i % v.len()]')} }}",
            f"fn put{t}(v: {V}, i: Int, k: Int) {V} {{\n  v[i % v.len()] = {MK[t]('k')}\n  v\n}}",
            f"fn wrap{t}(v: {V}, n: Int) R{t} {{ R{t}.{{ x: n, vs: v }} }}",
            f"g{t} := {'collect i in 0..5 { ' + MK[t]('i') + ' }'}",
        ]
    return "\n".join(out) + "\n"


def h(v):
    s = len(v)
    for x in v:
        s = (s * 31 + x) % 1000003
    return s


class Gen:
    """Emits text and runs the model at the same time for straight-line code; loops
    and branches are modelled by replaying the recorded actions."""

    def __init__(s, seed):
        s.r = random.Random(seed)
        s.n = 0
        s.t = s.r.choice(TYS + ["Item"])
        s.other = s.r.choice(TYS)
        # Quiet programs keep to operations that leave a vector unboxed, so that the
        # typed and the in-place forms are actually chosen; the rest mix everything.
        s.quiet = s.r.random() < 0.65

    def fresh(s, p):
        s.n += 1
        return f"{p}{s.n}"

    # int expression: (text, fn(env)->int), always small and non-negative
    def iex(s, sc, d=0):
        r = s.r
        k = r.randrange(6 if d < 2 else 2)
        ints = [n for n, (t, _) in sc.items() if t == "I"]
        if k == 1 and ints:
            n = r.choice(ints)
            return n, lambda e: e[n]
        if k == 2:
            a, fa = s.iex(sc, d + 1)
            b, fb = s.iex(sc, d + 1)
            return f"({a} + {b}) % 97", lambda e: (fa(e) + fb(e)) % 97
        if k == 3:
            t, v, fv = s.anyv(sc, d + 1)
            i, fi = s.iex(sc, d + 1)
            return f"at{t}({v}, {i})", lambda e: (lambda q, j: q[j % len(q)])(fv(e), fi(e))
        if k == 4:
            t, v, fv = s.anyv(sc, d + 1)
            return f"({v}).len()", lambda e: len(fv(e))
        if k == 5:
            vs = [(n, t[1:]) for n, (t, _) in sc.items() if t[0] == "V"]
            if vs:
                n, t = r.choice(vs)
                c = r.randrange(3)
                if r.random() < 0.5:
                    return TOI[t](f"{n}[{c}]"), lambda e: e[n][c]
                m = MK[t]("0")
                return TOI[t](f"{n}.get({c + 2}).unwrap_or({m})"), lambda e: e[n][c + 2] if c + 2 < len(e[n]) else 0
        c = r.randrange(50)
        return str(c), lambda e: c

    def anyv(s, sc, d):
        t = s.t if s.r.random() < 0.8 else s.other
        v, f = s.vex(t, sc, d)
        return t, v, f

    # vector expression of element type t; every value has at least three elements
    def vex(s, t, sc, d=0):
        r = s.r
        vs = [n for n, (q, _) in sc.items() if q == "V" + t]
        rs = [n for n, (q, _) in sc.items() if q == "R" + t]
        fs = [n for n, (q, _) in sc.items() if q == "F" + t]
        img = IMG[t]
        if vs and (d > 2 or r.random() < (0.6 if s.quiet else 0.4)):
            n = r.choice(vs)
            return n, lambda e: e[n]
        k = r.randrange(20) if d <= 2 else r.randrange(3)
        if s.quiet:
            noisy = r.random() < 0.06 and d <= 2
            if not noisy:
                k = r.choice([0, 0, 0, 3, 4, 5, 7, 8, 16, 17, 18]) if d <= 1 else 0
        if k == 0:
            n = r.choice([3, 4, 5, 34])
            c = r.randrange(9)
            return f"(collect ci in 0..{n} {{ {MK[t](f'ci + {c}')} }})", lambda e: [img(i + c) for i in range(n)]
        if k == 1:
            n = r.choice([3, 5, 33])
            return f"mk{t}({n})", lambda e: [img(i) for i in range(n)]
        if k == 2:
            if r.random() < 0.5:
                return f"g{t}", lambda e: [img(i) for i in range(5)]
            xs = [r.randrange(9) for _ in range(3)]
            return "[" + ", ".join(MK[t](str(x)) for x in xs) + "]", lambda e: [img(x) for x in xs]
        if k == 3 and rs:
            n = r.choice(rs)
            return f"{n}.vs", lambda e: e[n][1]
        if k == 4 and fs:
            n = r.choice(fs)
            return f"{n}()", lambda e: e[n]
        if k == 16:
            c, fc = s.cond(sc, d)
            b, fb = s.vex(t, sc, d + 1)
            a, fa = s.vex(t, sc, d + 1)
            return f"(if {c} {{ {a} }} else {{ {b} }})", lambda e: fa(e) if fc(e) else fb(e)
        a, fa = s.vex(t, sc, d + 1)
        x, fx = s.iex(sc, d + 1)
        if k == 17:  # a tuple pattern
            return f"(case ({a}, {x}) {{ (q, 0) => q, (q, _) => q }})", fa
        if k == 18:  # tuple in tuple, tuple in variant, variant in tuple
            m = s.fresh("q")
            return r.choice([
                f"(case ((1, {a}), {x}) {{ ((_, {m}), 0) => {m}, ((_, {m}), _) => {m} }})",
                f"(case Option.Some(({a}, {x})) {{ .Some(({m}, _)) => {m}, .None => mk{t}(3) }})",
                f"(case (E{t}.Has{t}({a}), {x}) {{ (.Has{t}({m}), _) => {m}, _ => mk{t}(3) }})",
            ]), fa
        if k == 19:  # used in place, without leaving the pattern
            m = s.fresh("q")
            c = r.randrange(3)
            return f"mk{t}(3 + (case ({a}, {x}) {{ ({m}, _) => {TOI[t](m + f'[{c}]')} % 2 }}))", lambda e: [img(i) for i in range(3 + fa(e)[c] % 2)]
        if k in (3, 5, 6):
            return f"({a}).append({MK[t](x)})", lambda e: (lambda q, y: q + [img(y)])(fa(e), fx(e))
        if k in (4, 7):
            return f"({a}).append({MK[t](x)}).drop_last()", lambda e: (lambda q, y: q)(fa(e), fx(e))
        if k == 8:
            c = r.randrange(3)
            return f"({a}).set_at({c}, {MK[t](x)})", lambda e: (lambda q, y: q[:c] + [img(y)] + q[c + 1:])(fa(e), fx(e))
        if k == 9:
            return f"({a}).slice(0, 3)", lambda e: fa(e)[:3]
        if k == 10:
            b, fb = s.vex(t, sc, d + 1)
            return f"({a}).concat({b})", lambda e: s.cap(fa(e) + fb(e))
        if k == 11:
            c = r.randrange(4)
            return f"grow{t}({a}, {c})", lambda e: fa(e) + [img(i) for i in range(c)]
        if k == 12:
            i = r.randrange(3)
            return f"put{t}({a}, {i}, {x})", lambda e: (lambda q, y: q[:i] + [img(y)] + q[i + 1:])(fa(e), fx(e))
        if k == 13:
            return f"idv({a})", fa
        if k == 14:
            return f"wrap{t}({a}, 1).vs", fa
        return (
            f"(case E{t}.Has{t}({a}) {{ .No{t} => mk{t}(3), .Has{t}(q) => q }})",
            fa,
        )

    @staticmethod
    def cap(v):
        if len(v) > 4000:
            raise OverflowError
        return v

    def cond(s, sc, d):
        a, fa = s.iex(sc, d + 1)
        b, fb = s.iex(sc, d + 1)
        return f"({a}) < ({b})", lambda e: fa(e) < fb(e)

    def block(s, sc, d, n):
        sc = dict(sc)
        acts = [s.stmt(sc, d) for _ in range(n)]
        return "\n".join(a for a, _ in acts), [f for _, f in acts]

    def stmt(s, sc, d):
        r = s.r
        k = r.randrange(26)
        t = s.t if r.random() < 0.8 else s.other
        img = IMG[t]
        vs = [n for n, (q, m) in sc.items() if q == "V" + t and m]
        rs = [n for n, (q, m) in sc.items() if q == "R" + t and m]

        def assign(n, f):
            def go(e, o):
                e[n] = f(e)
            return go

        if k > 22 and vs:  # used as a stack that goes over the end of a leaf, with old versions
            v, old, i = r.choice(vs), s.fresh("v"), s.fresh("i")
            n, up, down = r.choice([4, 40, 90]), r.choice([1, 2, 35]), r.choice([1, 2, 35])
            keep = r.choice([None, n // 2, n - 1])
            (x, fx) = s.iex(sc)
            sc[old] = ("V" + t, True)

            def stack(e, o):
                q = list(e[v])
                e[old] = list(q)
                y = fx(e)
                for j in range(n):
                    if j % (up + down) < up:
                        q.append(img(y + j))
                    elif len(q) > 3:
                        q.pop()
                    if j == keep:
                        e[old] = list(q)
                e[v] = s.cap(q)
            kept = "" if keep is None else f"if {i} == {keep} {{ {old} = {v} }}\n"
            return (f"{old} := {v}\n{i}x := {x}\nfor {i} in 0..{n} {{\nif {i} % {up + down} < {up} {{ {v} = .append({MK[t](f'{i}x + {i}')}) }}"
                    f" else if {v}.len() > 3 {{ {v} = .drop_last() }}\n{kept}}}"), stack
        if k > 19 and vs:  # several versions made from the same one, and one made from those
            old, a, b, c = r.choice(vs), s.fresh("v"), s.fresh("v"), s.fresh("v")
            (x, fx), (y, fy), (z, fz) = s.iex(sc), s.iex(sc), s.iex(sc)
            i = r.randrange(3)
            write = r.random() < 0.5
            for n in (a, b, c):
                sc[n] = ("V" + t, True)

            def fork(e, o):
                va, vb, vz = [s.cap(e[old] + [img(f(e))]) for f in (fx, fy, fz)]
                if write:
                    e[old] = vz[:i] + [vz[-1]] + vz[i + 1:-1]
                e[a], e[b], e[c] = va, vb, va + [vz[-1]]
            text = f"{a} := {old}.append({MK[t](x)})\n{b} := {old}.append({MK[t](y)})\n{c}z := {MK[t](z)}\n"
            if write:
                text += f"{old}[{i}] = {c}z\n"
            return text + f"{c} := {a}.append({c}z)", fork
        if k < 4 or (k < 9 and not vs):
            e, f = s.vex(t, sc)
            n = s.fresh("v")
            sc[n] = ("V" + t, True)
            return f"{n} := {e}", assign(n, f)
        if k == 4:
            n = r.choice(vs)
            e, f = s.vex(t, sc)
            return f"{n} = {e}", assign(n, f)
        if k in (5, 6):
            n = r.choice(vs)
            i = r.randrange(3)
            x, fx = s.iex(sc)
            return f"{n}[{i}] = {MK[t](x)}", assign(n, lambda e: e[n][:i] + [img(fx(e))] + e[n][i + 1:])
        if k in (7, 8):
            n = r.choice(vs)
            x, fx = s.iex(sc)
            return f"{n} = .append({MK[t](x)})", assign(n, lambda e: s.cap(e[n] + [img(fx(e))]))
        if k in (9, 10) or (k == 11 and not rs):
            e, f = s.vex(t, sc)
            n = s.fresh("r")
            sc[n] = ("R" + t, True)
            return f"{n} := R{t}.{{ x: 1, vs: {e} }}", assign(n, lambda en: (1, f(en)))
        if k == 11:
            n = r.choice(rs)
            e, f = s.vex(t, sc)
            return f"{n}.vs = {e}", assign(n, lambda en: (1, f(en)))
        if k in (12, 13):
            e, f = s.vex(t, sc)
            n = s.fresh("f")
            sc[n] = ("F" + t, False)
            return f"{n} := fn() Vector<{t}> {{ {e} }}", assign(n, f)
        if k in (14, 15) and d < 2:
            c, fc = s.cond(sc, 0)
            a, fa = s.block(sc, d + 1, r.randrange(1, 4))
            b, fb = s.block(sc, d + 1, r.randrange(1, 3))

            def go(e, o):
                keep = set(e)
                for f in fa if fc(e) else fb:
                    f(e, o)
                for n in set(e) - keep:
                    del e[n]
            return f"if {c} {{\n{a}\n}} else {{\n{b}\n}}", go
        if k in (16, 17) and d < 2:
            i = s.fresh("i")
            m = r.randrange(1, 4)
            b, fb = s.block({**sc, i: ("I", False)}, d + 1, r.randrange(1, 4))

            def loop(e, o):
                keep = set(e)
                for q in range(m):
                    e[i] = q
                    for f in fb:
                        f(e, o)
                    for n in set(e) - keep:
                        del e[n]
            if r.random() < 0.6:
                return f"for {i} in 0..{m} {{\n{b}\n}}", loop
            # Left by an `if` with `break` in one arm, while the other arm adds an element.
            n = s.fresh("v")
            e, f = s.vex(t, sc)
            x, fx = s.iex({**sc, i: ("I", False)})
            grow = f"{{ {n} = .append({MK[t](x)}) }}"
            test = r.choice([f"if {i} == {m} {{ break }} else {grow}", f"if {i} != {m} {grow} else {{ break }}"])
            b, fb = s.block({**sc, i: ("I", False), n: ("V" + t, True)}, d + 1, r.randrange(1, 4))
            sc[n] = ("V" + t, True)
            fb.insert(0, lambda e, o: e.update({n: s.cap(e[n] + [img(fx(e))])}))

            def grown(e, o):
                e[n] = f(e)
                loop(e, o)
            return f"{n} := {e}\n{i} := -1\nfor true {{\n{i} = {i} + 1\n{test}\n{b}\n}}", grown
        if s.quiet and r.random() < 0.9:
            x, fx = s.iex(sc)
            return f'println("${{{x}}}")', lambda en, o: o.append(str(fx(en)))
        e, f = s.vex(t, sc)
        return f'println("${{h{t}({e})}}")', lambda en, o: o.append(str(h(f(en))))

    def program(s):
        text, runs = prelude(), []
        for _ in range(s.r.randrange(2, 6)):
            fn, p, q = s.fresh("t"), s.fresh("p"), s.fresh("n")
            sc = {p: ("V" + s.t, True), q: ("I", False)}
            acts = [s.stmt(sc, 0) for _ in range(s.r.randrange(4, 11))]
            for n, (ty, _) in list(sc.items()):
                if ty[0] == "V" and s.quiet:
                    acts.append(
                        (
                            f'println("${{{n}.len() * 1000 + {TOI[ty[1:]](n + "[1]")}}}")',
                            lambda e, o, n=n: o.append(str(len(e[n]) * 1000 + e[n][1])),
                        )
                    )
                elif ty[0] == "V":
                    acts.append((f'println("${{h{ty[1:]}({n})}}")', lambda e, o, n=n: o.append(str(h(e[n])))))
            ret, fr = s.vex(s.t, sc)
            text += f"fn {fn}({p}: Vector<{s.t}>, {q}: Int) Vector<{s.t}> {{\n" + "\n".join(a for a, _ in acts) + f"\n{ret}\n}}\n"
            for a in (4, 35):
                text += f'println("${{h{s.t}({fn}(mk{s.t}({a}), {a}))}}")\n'
                runs.append((p, q, a, [f for _, f in acts], fr))
        # the same statements at module level, where names are globals
        sc = {}
        acts = [s.stmt(sc, 0) for _ in range(s.r.randrange(2, 7))]
        text += "\n".join(a for a, _ in acts) + "\n"
        out = []
        for p, q, a, fs, fr in runs:
            e = {p: [IMG[s.t](i) for i in range(a)], q: a}
            for f in fs:
                f(e, out)
            out.append(str(h(fr(e))))
        e = {}
        for _, f in acts:
            f(e, out)
        return text, "".join(x + "\n" for x in out)


def generate(seed):
    for attempt in range(100):
        try:
            text, printed = Gen(f'{seed}/{attempt}').program()
        except OverflowError:     # a vector grew too long
            continue
        return [Program({'main': text}, Ran(printed))]
