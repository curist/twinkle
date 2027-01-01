"""One compiler with all mistakes of a check in it, each behind a switch. So it is built once, and not once for each mistake.

A mistake has a list of changes `(file, text, becomes)`. The text has to be in the file once, and has the wrong part between « and », which is an
expression, or a statement that fills its line. That part turns into `if mistake_is(N) { becomes } else { it }`. Where this is no valid program, the text is without
marks, and what it becomes has `mistake_is()` in it.

A program of this compiler wants to know by TWK_MISTAKE which one is on, or 0 for none. Anything else is an error, so that no mistake goes missing
without a word. Two mistakes that touch the same line never come into the same copy.
"""
import os
import shutil
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(f'{HERE}/../../..')
SWITCH = '''use @std.proc

numbers: Vector<Int> = [{numbers}]

chosen := case proc.env("TWK_MISTAKE").and_then(fn(text) {{ Int.from_string(text) }}) {{
  .Some(n) => if n == 0 or numbers.any(fn(k) {{ k == n }}) {{
    n
  }} else {{
    error("TWK_MISTAKE: there is no mistake with this number here")
  }},
  .None => error("TWK_MISTAKE has to be the number of a mistake, or 0 for none"),
}}

pub fn mistake_is(n: Int) Bool {{
  chosen == n
}}
'''

NATIVE = 'compiler/codegen/native'
INLINE, SITES, CALLS, MAKE_SSA, ENCODE = (f'{NATIVE}/{name}.tw' for name in ('inline', 'sites', 'calls', 'make_ssa', 'arm64/encode'))
# What the code of whole programs can have wrong, for machine_code_traces.py and machine_code_tasks.py. Both build the same compiler, so that clang
# has to compile it once.
IN_TRACES = [
    ('nobody knows who called a function in a function that is in place', [(SITES, '«s.call.behind(first)»', 'call')]),
    ('a function in place is still there when it has called another one at its end', [(INLINE, 'op: .Call(callee, args), span: «s.span» }', 'b.span')]),
    ('a function that is in place of the last call comes back', [(INLINE, 'w.sites_for(body, call, «false»)', 'true')]),
    ('a question that is written again at the end of a loop has no place', [(ENCODE, 'b.code.concat(«start.code»)', 'start.code.map(fn(i) { (i._0, nowhere) })')]),
    ('a variable that has no value yet is not noticed', [(MAKE_SSA, '.Ok(«references.trap_if_null(b, b.peek(0))»)', 'b')]),
    ('a function in place counts as its caller', [(INLINE, 'in_source := «f.sites.len() > 0»', 'false')]),
]
IN_TASKS = [
    ('one check is enough for a whole loop', [(CALLS, 'rounds_in_piece := «4096»', '(1 << 63) - 1')]),
    ('a function in place of a call has no checks', [(INLINE, 'for s in «b.steps» {\n    s.span =', 'b.steps.filter(fn(s) { s.op != .Check })')]),
    ('a loop ends with its first piece', [(CALLS, '.Either(is_less, x, y)', '.Either(is_less, if mistake_is() { y } else { x }, if mistake_is() { x } else { y })')]),
]


def place(text, old, file):
    plain = old.replace('«', '').replace('»', '')
    if text.count(plain) != 1:
        raise SystemExit(f'{text.count(plain)} times in {file}, not once: {plain}')
    return text.index(plain)


def behind_switch(text, number, old, becomes, file):
    """The text with this change, which only the number brings about."""
    at = place(text, old, file)
    if '«' not in old:
        if 'mistake_is()' not in becomes:
            raise SystemExit(f'no switch in what this becomes: {old}')
        return text[:at] + becomes.replace('mistake_is()', f'mistake_is({number})') + text[at + len(old):]
    before, rest = old.split('«')
    right, _ = rest.split('»')
    start = at + len(before)
    choice = f'if mistake_is({number}) {{ {becomes} }} else {{ {right} }}'
    fills_line = not text[text.rindex('\n', 0, start):start].strip() and text[start + len(right)] == '\n'
    return text[:start] + (choice if fills_line else f'({choice})') + text[start + len(right):]


def read(file):
    with open(f'{ROOT}/boot/{file}', encoding='utf-8') as f:
        return f.read()


def lines_of(changes):
    """The lines that a mistake touches, as pairs of a file and a number."""
    touched = set()
    for file, old, _ in changes:
        text = read(file)
        at = place(text, old, file)
        first = text.count('\n', 0, at)
        touched |= {(file, first + i) for i in range(old.rstrip('\n').count('\n') + 1)}
    return touched


def divided(mistakes):
    """Which mistakes can be in the same copy: groups of numbers from 1 on."""
    groups = []
    for number, changes in enumerate(mistakes, 1):
        touched = lines_of(changes)
        for numbers, taken in groups:
            if not touched & taken:
                numbers.append(number)
                taken |= touched
                break
        else:
            groups.append(([number], touched))
    return [numbers for numbers, _ in groups]


class Compiler:
    """A copy of the compiler with the mistakes that have these numbers."""

    def __init__(self, folder, mistakes, numbers):
        self.folder, self.numbers, self.programs = folder, numbers, {}
        shutil.copytree(f'{ROOT}/boot', f'{folder}/boot')
        shutil.copy(f'{ROOT}/twinkle.toml', folder)
        with open(f'{folder}/boot/which_mistake.tw', 'w', encoding='utf-8') as f:
            f.write(SWITCH.format(numbers=', '.join(map(str, numbers))))
        texts = {}
        for number in numbers:
            for file, old, becomes in mistakes[number - 1]:
                texts[file] = behind_switch(texts.get(file) or read(file), number, old, becomes, file)
        for file, text in texts.items():
            first = text.index('\nuse ') + 1
            with open(f'{folder}/boot/{file}', 'w', encoding='utf-8') as f:
                f.write(f'{text[:first]}use which_mistake.{{mistake_is}}\n{text[first:]}')

    def command(self, source, number):
        """Runs the program `boot/SOURCE` with this mistake, or without one. It is built the first time."""
        if source not in self.programs:
            out = f'{self.folder}/{os.path.basename(source)[:-3]}'
            subprocess.run([f'{HERE}/../build.sh', f'{self.folder}/boot/{source}', '-o', out, '-O1'], check=True)
            self.programs[source] = out
        return ['env', f'TWK_MISTAKE={number}', self.programs[source]]


class Compilers:
    """All mistakes, in as few copies as possible. `mistakes` has the changes of each."""

    def __init__(self, folder, mistakes):
        """The first copies are for `folder`, which can be there or not."""
        self.copies = []
        for i, numbers in enumerate(divided(mistakes)):
            os.makedirs(f'{folder}/with_mistakes{i}')
            self.copies.append(Compiler(f'{folder}/with_mistakes{i}', mistakes, numbers))

    def command(self, source, number):
        """The command for the mistake with this number."""
        return next(c for c in self.copies if number in c.numbers).command(source, number)

    def without(self, source):
        """A command for each copy, with no mistake."""
        return [c.command(source, 0) for c in self.copies]


def of_whole_programs(folder, kind):
    """The compiler for IN_TRACES and IN_TASKS, and the names and numbers of those in `kind`."""
    both = [*IN_TRACES, *IN_TASKS]
    return Compilers(folder, [changes for _, changes in both]), [(name, both.index(m) + 1) for m in kind for name in [m[0]]]


def says_no_to_others(compilers, source):
    """Whether a number that no mistake has is an error, and so is none at all."""
    for command in compilers.without(source):
        for instead in (['env', 'TWK_MISTAKE=999999'], ['env', 'TWK_MISTAKE=x'], ['env', '-u', 'TWK_MISTAKE']):
            p = subprocess.run([*instead, command[-1]], capture_output=True, text=True, env={**os.environ, 'NO_COLOR': '1'})
            if p.returncode != 1 or 'error: TWK_MISTAKE' not in p.stderr:
                return False
    return True
