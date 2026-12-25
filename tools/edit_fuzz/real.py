"""Random edits in the text of real modules: a copy of one module of the compiler and of all it
imports."""
import os
import random
import re

FN = re.compile(r'^(pub )?fn (\w+)(<[^>]*>)?\(([^)]*)\)([^{\n]*)\{$', re.M)
TYPE = re.compile(r'^(pub )?type (\w+)', re.M)


def closure(root, entry):
    """The files that `entry` needs, by their path below boot/."""
    found, open_files = {}, [entry.removeprefix('boot/')]
    while open_files:
        file = open_files.pop()
        if file in found:
            continue
        with open(f'{root}/boot/{file}') as f:
            found[file] = f.read()
        for dots, name in re.findall(r'^use (\.*)([\w.]+)', found[file], re.M):
            base = f'{os.path.dirname(file)}/' if dots else ''
            path = base + name.rstrip('.').replace('.', '/') + '.tw'
            if os.path.exists(f'{root}/boot/{path}'):
                open_files.append(path)
    return found


def edit(r, text):
    """An edit as people make them. Returns its name and the new text."""
    lines = text.split('\n')
    fns, types = list(FN.finditer(text)), list(TYPE.finditer(text))
    kind = r.choice(['line', 'line', 'comment', 'comment', 'delete', 'char', 'pub', 'name', 'parameter', 'result', 'type', 'doc',
                     'private function', 'private type', 'public function', 'import', 'field', 'bound', 'order'])
    at = r.randrange(len(lines))
    if kind == 'line':
        inside = [i for i, x in enumerate(lines) if x.startswith('  ') and x.endswith('{')]
        if inside:
            lines.insert(r.choice(inside) + 1, f'  added{r.randrange(99)} := {r.randrange(99)}')
    elif kind == 'comment':
        lines.insert(r.randrange(3), '// a line')
    elif kind == 'delete':
        del lines[at]
    elif kind == 'char':
        i = r.randrange(len(text))
        return kind, text[:i] + r.choice(['', 'x', '}', '(']) + text[i + 1:]
    elif kind == 'private function':
        lines.append(f'fn added_{r.randrange(9999)}(x: Int) Int {{\n  x\n}}\n')
    elif kind == 'public function':
        lines.append(f'pub fn added_{r.randrange(9999)}(x: Int) Int {{\n  x\n}}\n')
    elif kind == 'private type':
        lines.append(f'type Added{r.randrange(9999)} = .{{ x: Int }}\n')
    elif kind == 'import':
        uses = [i for i, x in enumerate(lines) if x.startswith('use ')]
        if uses:
            del lines[r.choice(uses)]
    elif kind == 'field':
        fields = [i for i, x in enumerate(lines) if re.match(r'  \w+: [^=]*,$', x)]
        if fields:
            i = r.choice(fields)
            lines[i] = r.choice(['', '  more: Int,\n' + lines[i], lines[i].split(':')[0] + ': Bool,'])
    elif kind == 'type' and types:
        m = r.choice(types)
        return kind, text[:m.start()] + ('' if m[1] else 'pub ') + text[m.start() + len(m[1] or ''):]
    elif fns:
        m = r.choice(fns)
        pub, name, generic, params, ret = (x or '' for x in m.groups())
        before = ''
        if kind == 'pub':
            pub = '' if pub else 'pub '
        elif kind == 'name':
            name += 'x'
        elif kind == 'parameter':
            params = r.choice([params + ', extra: Int' if params else 'extra: Int', '', params.replace(': Int', ': String')])
        elif kind == 'result':
            ret = r.choice([' Int ', ' ', ' String? '])
        elif kind == 'doc':
            before = f'/// Added {r.randrange(99)}.\n'
        elif kind == 'bound':
            generic = generic.replace('T', 'T: Eq', 1) if ':' not in generic else re.sub(r': \w+', '', generic)
        elif kind == 'order':
            before = 'fn first_of_all() Void {}\n\n'
        return kind, f'{text[:m.start()]}{before}{pub}fn {name}{generic}({params}){ret}{{{text[m.end():]}'
    return kind, '\n'.join(lines)


def steps(root, entry, seed, count, folder):
    r = random.Random(seed)
    files = closure(root, entry)
    # The entry must reach all of them, and the compiler finds its own modules from the root.
    disk = {file: r.random() < .8 for file in files}
    for file in files:
        os.makedirs(os.path.dirname(f'{folder}/{file}') or folder, exist_ok=True)
    now = dict(files)
    yield 'start', {f: (t, disk[f]) for f, t in now.items()}
    for _ in range(count):
        file = r.choice(list(files))
        if r.random() < .35:
            name, now = 'all repaired', dict(files)
        elif r.random() < .3:
            name, now[file] = 'repaired', files[file]
        else:
            name, now[file] = edit(r, now[file])
        yield f'{name} in {file}', {f: (t, disk[f]) for f, t in now.items()}
