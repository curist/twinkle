#!/usr/bin/env python3
"""Compare the names of parameters in the tables of docs/API.md with those in the library.

A call can use these names, so a wrong one there leads to a program that does not compile. A row has the function as it is called, and
then its signature. Both need the names, the first without the receiver of a method. The function is the one in the prelude or in
`@std` with this name whose parameters have the same types.

    python3 tools/checks/api_names.py [--fix]

--fix    write the names of the library into the tables
"""
import argparse
import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = f'{ROOT}/docs/API.md'
DECLARED = re.compile(r'^(?P<in> *)(?P<pub>pub )?fn (?P<name>\w+)', re.M)
ROW = re.compile(r'^\| `(?P<call>[^`]*?)(?P<args>\([^`]*\))?` \| `fn(?P<sig>[^`]*)`')


def closing(text, at):
    """Behind the bracket that closes the one at `at`. The `>` of an arrow does not occur in types."""
    depth = 0
    for i in range(at, len(text)):
        depth += (text[i] in '(<[{') - (text[i] in ')>]}')
        if not depth:
            return i + 1
    raise ValueError(text[at:at + 80])


def params_at(text, at):
    """(name, type) of each parameter of the signature whose type parameters or `(` are at `at`, and where the list is."""
    if text[at] == '<':
        at = closing(text, at)
    end = closing(text, at)
    parts, depth, start = [], 0, at + 1
    for i in range(at + 1, end):
        if (text[i] == ',' and not depth) or i == end - 1:
            parts.append(text[start:i].strip())
            start = i + 1
        depth += (text[i] in '(<[{') - (text[i] in ')>]}')
    found = []
    for part in filter(None, parts):
        name, colon, kind = part.partition(':')
        found.append((name.strip(), ''.join(kind.split()).rstrip(',')) if colon else (None, part))
    return found, at + 1, end - 1


def library():
    """The parameters of all public functions, by the name of the function."""
    functions = {}
    files = glob.glob(f'{ROOT}/src/prelude/**/*.tw', recursive=True) + glob.glob(f'{ROOT}/src/stdlib/**/*.tw', recursive=True)
    for file in sorted(files):
        with open(file, encoding='utf-8') as f:
            text = f.read()
        for m in DECLARED.finditer(text):
            if m['pub'] or '/signatures/' in file:
                functions.setdefault(m['name'], []).append(params_at(text, m.end())[0])
    return functions


def shape(params):
    """Their types, without what may be written in several ways."""
    return [re.sub(r'\b(?:\w+\.)+(?=[A-Z])', '', kind) for _, kind in params]


def check(line, functions):
    """The line as it should be, None if it is not about a function, or '' if the library does not have it."""
    row = ROW.match(line)
    if not row or not row['sig'].startswith(('(', '<')):
        return None
    name = re.split(r'\W', row['call'])[-1]
    shown, start, end = params_at(row['sig'], 0)
    same = [p for p in functions.get(name, []) if len(p) == len(shown)]
    fits = [p for p in same if shape(p) == shape(shown)] or same
    if not fits or any(n is None for n, _ in shown):
        return ''
    names = [n for n, _ in shown]
    right = names if any([n for n, _ in p] == names for p in fits) else [n for n, _ in fits[0]]
    sig = row['sig'][:start] + ', '.join(f'{n}: {line_kind}' for n, line_kind in zip(right, kinds(row['sig'][start:end]))) + row['sig'][end:]
    args = row['args']
    if args and re.fullmatch(r'\((\w+(, \w+)*)?\)', args):
        count = len(re.findall(r'\w+', args))
        if count in (len(right), len(right) - 1):
            args = '(' + ', '.join(right[len(right) - count:]) + ')'
    return f"| `{row['call']}{args or ''}` | `fn{sig}`" + line[row.end():]


def kinds(text):
    """The types of a list of parameters, as they are written."""
    found, depth, start = [], 0, 0
    for i, c in enumerate(text + ','):
        if c == ',' and not depth:
            found.append(text[start:i].partition(':')[2].strip())
            start = i + 1
        depth += (c in '(<[{') - (c in ')>]}')
    return found


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--fix', action='store_true')
    fix = p.parse_args().fix
    functions = library()
    with open(API, encoding='utf-8') as f:
        lines = f.read().split('\n')
    checked = wrong = 0
    for i, line in enumerate(lines):
        right = check(line, functions)
        checked += right is not None
        if right is None or right == line:
            continue
        wrong += 1
        if not right:
            sys.exit(f'docs/API.md:{i + 1}: no such function in the library: {line[:110]}')
        if not fix:
            print(f'docs/API.md:{i + 1}: {line[:110]}\n  should be: {right[:110]}')
        lines[i] = right
    if not checked:
        sys.exit('no function found')
    if fix:
        with open(API, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines))
    print(f'{checked} functions, {wrong} with other names' + (', now as in the library' if fix and wrong else ''))
    sys.exit(bool(wrong) and not fix)


if __name__ == '__main__':
    main()
