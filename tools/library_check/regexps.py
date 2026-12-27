"""Random patterns, compared with Python's `re`. The generator stays within what docs/API.md lists and
where both engines are defined alike; a group within a repetition is left out, because engines differ
on what it holds after a round that skips it."""
import re

from values import *

ATOMS = ['a', 'b', 'c', 'é', '日', '1', '_', ' ', '.', r'\d', r'\w', r'\s', r'\D', r'\W', r'\S', '[ab]', '[^ab]', '[a-c1]', r'[\d_]', r'\.',
         r'\n', r'\t', r'\\', r'\*', '[^é]']
QUANTIFIERS = ['', '', '', '', '*', '+', '?', '*?', '+?', '??', '{2}', '{1,}', '{0,2}', '{1,3}?']
SUBJECT = ['a', 'b', 'c', 'A', 'B', 'é', '日', '1', '2', '_', ' ', '\n', '.', '*', '\\', 'ab', 'aa', 'É']


# Within a repeated group. A `*` in a `*` can keep the backtracking of Python busy for ever.
SMALL = ['', '', '', '?', '??', '{2}']


def branch(r, depth, repeated):
    out = ''
    for _ in range(r.randint(1, 4)):
        k = r.random()
        if k < .75 or depth == 0:
            out += r.choice(ATOMS) + r.choice(SMALL if repeated else QUANTIFIERS)
        elif k < .85 and not repeated:
            out += '(' + alternatives(r, depth - 1, False) + ')'
        else:
            q = r.choice(SMALL if repeated else QUANTIFIERS)
            inner = '(?:' + alternatives(r, depth - 1, True) + ')'
            # Engines also differ on repeating what can match nothing.
            out += inner + (q if q in ('', '?', '??') or not re.fullmatch(inner, '') else '')
    if r.random() < .1:
        out = '^' + out
    if r.random() < .1:
        out += '$'
    return out


def alternatives(r, depth, repeated):
    return '|'.join(branch(r, depth, repeated) for _ in range(r.choice([1, 1, 2, 3])))


def compiled(pattern, flags):
    # `$` of Python also matches before a line end at the end of the text, unless in multi-line mode.
    if 'm' not in flags:
        pattern = re.sub(r'(?<!\\)\$', r'\\Z', pattern)
    return re.compile(pattern, re.ASCII | sum(getattr(re, f.upper()) for f in flags))


class Case:
    def __init__(self, r):
        self.pattern = alternatives(r, 2, False)
        self.flags = ''.join(f for f in 'ims' if r.random() < .2)
        self.subject = ''.join(r.choice(SUBJECT) for _ in range(r.choice([0, 1, 3, 8, 15])))


def make(r):
    c = Case(r)
    return (c.pattern, c.flags, c.subject)


Pattern = Type('(String, String, String)', lambda r, e: make(r), lambda v: '(' + ', '.join(map(text_literal, v)) + ')', None, None)
Groups = Vec(Opt(Text))
Found = Tup(Int, Int, Groups)
RE = 'regexp.must_with(a._0, .{ ignore_case: a._1.contains("i"), multiline: a._1.contains("m"), dotall: a._1.contains("s") })'


def match(m):
    return m.start(), m.end(), [(m.group(i),) if m.group(i) is not None else None for i in range(m.re.groups + 1)]


def every(c):
    """The matches as JavaScript finds them: after an empty one the search goes on one character later,
    where Python would first look for a longer one at the same place."""
    regexp, at = compiled(*c[:2]), 0
    while m := regexp.search(c[2], at):
        yield m
        at = m.end() + (m.end() == m.start())
        if at > len(c[2]):
            return


def replaced(c, matches):
    out, at = '', 0
    for m in matches:
        out += c[2][at:m.start()] + '<' + m.group() + '$>'
        at = m.end()
    return out + c[2][at:]


def rules(F):
    uses = ['regexp']
    p = '@std.regexp.'
    SHOWN = 'fn(m) { (m.start, m.end, m.groups) }'
    F(p + 'test', RE + '.test(a._2)', [Pattern], Bool, lambda c: bool(compiled(*c[:2]).search(c[2])), uses=uses)
    F(p + 'find', RE + f'.find(a._2).map({SHOWN})', [Pattern], Opt(Found),
      lambda c: (lambda m: (match(m),) if m else None)(compiled(*c[:2]).search(c[2])), uses=uses)
    F(p + 'find_all', RE + f'.find_all(a._2).map({SHOWN}).to_vector()', [Pattern], Vec(Found),
      lambda c: [match(m) for m in every(c)], uses=uses)
    F(p + 'replace', RE + '.replace(a._2, "<$0$$>")', [Pattern], Text, lambda c: replaced(c, list(every(c))[:1]), uses=uses)
    F(p + 'replace_all', RE + '.replace_all(a._2, "<$0$$>")', [Pattern], Text, lambda c: replaced(c, every(c)), uses=uses)
    F(p + 'regexp.must_with', RE + '.test("a")', [Pattern], Bool, lambda c: bool(compiled(*c[:2]).search('a')), uses=uses)
    dates = Type('String', lambda r, e: f'{"x" * r.randint(0, 3)}{r.randint(0, 9999)}-{r.randint(1, 12):02}{r.choice(["", "-07"])} é',
                 text_literal, None, None)
    DATE = r'(?<y>[0-9]+)-(?P<m>[0-9]{2})(?:-(?<d>[0-9]+))?'
    PY = re.compile(DATE.replace('?<', '?P<'), re.ASCII)
    lit = text_literal(DATE)
    F(p + 'regexp.must', f'regexp.must({lit}).test(a)', [dates], Bool, lambda s: bool(PY.search(s)), uses=uses)
    F(p + 'regexp.compile', f'regexp.compile({lit}).is_ok()', [], Bool, lambda: True, uses=uses)
    bad = Type('String', lambda r, e: r.choice(['(', ')', '[a', '*', 'a**', '(?<A>x)', '(?<a>x)(?<a>y)', r'\1', '(?=a)', '(?<!a)', 'a{2,1}', '[z-a]', r'[a-\n]', 'a{99999999999999999999}', '\\']),
               text_literal, None, None)
    F(p + 'regexp.compile', 'regexp.compile(a).is_ok()', [bad], Bool, lambda s: False, uses=uses)
    F(p + 'regexp.compile_with', RE.replace('must_with', 'compile_with') + '.is_ok()', [Pattern], Bool, lambda c: True, uses=uses)
    m = f'regexp.must({lit}).find(a).unwrap()'
    F(p + 'Match.group', f'(collect i in 0..5 {{ {m}.group(i) }})', [dates], Groups,
      lambda s: match(PY.search(s))[2] + [None], uses=uses)
    F(p + 'Match.group_named', f'(collect n in ["y", "m", "d", "z"] {{ {m}.group_named(n) }})', [dates], Groups,
      lambda s: match(PY.search(s))[2][1:] + [None], uses=uses)
    F(p + 'Match.text', f'{m}.text()', [dates], Text, lambda s: PY.search(s).group(), uses=uses)
