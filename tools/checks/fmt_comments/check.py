#!/usr/bin/env python3
"""Put a comment at every place of a program and check what `twk fmt` makes of it.

For each place between two tokens, and each form of comment, the formatter has to keep the
comment exactly once, change nothing in a second run, and leave the rest of the program as it
is with only the line breaks. Places where a line break is an error are left out.

    tools/checks/fmt_comments/check.py [--twk target/twk] [--run] [--pairs] [FILE.tw ...]

Without files it takes src/tests/suites/fmt_cases/comment_positions/*.tw.
--run    also run each formatted program, and compare its output with that before
--pairs  put a second comment at the next place too
--tracked  take the tracked .tw files below src/, with a comment in every 40th place
"""
import argparse
import collections
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
MARK = re.compile(r'[ \t]*///?@\d+@$', re.M)
FORMS = {
    'own line': '\n//@%d@\n',
    'end of line': ' //@%d@\n',
    'doc': '\n///@%d@\n',
    'doc at end of line': ' ///@%d@\n',
}
SIMPLE = re.compile(r'0x[0-9a-fA-F_]+|\d[\d_]*(\.\d+)?([eE][+-]?\d+)?|\w+|:=|=>|==|!=|<=|>=|<<|>>|\.\.|.', re.S)


def tokens(src):
    """The (start, end) of each token, and the ends of multiline strings, where the rest of the
    line is text. Parts of a string around `${..}` are tokens as well."""
    out, i, hosts, text_ends = [], 0, [], set()

    def segment(start, i, host):
        """Read string text up to its end, or up to an interpolation."""
        while i < len(src):
            if src.startswith('${', i):
                hosts.append([host, 0])
                i += 2
                break
            if host == 'block':
                if src[i] == '\n':
                    more = re.compile(r'\n[ \t]*\\\\').match(src, i)
                    if not more:
                        text_ends.add(i)
                        break
                    i = more.end()
                    continue
            elif src[i] == '"':
                i += 1
                break
            elif src[i] == '\\' and host == 'cooked':
                i += 1
            i += 1
        out.append((start, i))
        return i

    while i < len(src):
        if src[i].isspace():
            i += 1
        elif src.startswith('//', i):
            while i < len(src) and src[i] != '\n':
                i += 1
        elif src.startswith('\\\\', i):
            i = segment(i, i + 2, 'block')
        elif src.startswith('r"', i):
            i = segment(i, i + 2, 'raw')
        elif src[i] == '"':
            i = segment(i, i + 1, 'cooked')
        elif src[i] == "'":
            end = re.compile(r"'(\\u\{[^}]*\}|\\.|[^'\\])+'").match(src, i).end()
            out.append((i, end))
            i = end
        elif src[i] == '}' and hosts and hosts[-1][1] == 0:
            i = segment(i, i + 1, hosts.pop()[0])
        else:
            if hosts and src[i] in '{}':
                hosts[-1][1] += 1 if src[i] == '{' else -1
            end = SIMPLE.match(src, i).end()
            out.append((i, end))
            i = end
    return out, text_ends


class Formatter:
    def __init__(self, twk, folder):
        self.twk, self.folder, self.count = twk, folder, 0

    def format(self, texts):
        """Format all texts. The result of one that does not parse is None."""
        self.count += 1
        folder = f'{self.folder}/{self.count}'
        os.makedirs(folder)
        paths = [f'{folder}/p{i}.tw' for i in range(len(texts))]
        for path, text in zip(paths, texts):
            with open(path, 'w') as f:
                f.write(text)
        parts = [paths[i:i + 200] for i in range(0, len(paths), 200)]
        with ThreadPoolExecutor(6) as pool:
            errors = ''.join(pool.map(self.run, parts))
        errors = re.sub(r'\x1b\[[0-9;]*m', '', errors)
        bad = set(re.findall(r'^error: .*\n *--> .*/p(\d+)\.tw:\d', errors, re.M))
        result = []
        for i, path in enumerate(paths):
            with open(path) as f:
                result.append(None if str(i) in bad else f.read())
        shutil.rmtree(folder)
        return result

    def run(self, paths):
        p = subprocess.run([self.twk, 'fmt', *paths], capture_output=True, text=True)
        if p.returncode and '.tw:' not in p.stderr:
            sys.exit(f'fmt failed: {p.stderr[:2000]}')
        return p.stderr


def without_marks(text):
    """The text without the added comments. A line that has only such a comment goes away as a
    whole: an empty line in its place would separate what is above it from what is below."""
    return MARK.sub('', re.sub(r'^[ \t]*///?@\d+@\n', '', text, flags=re.M))


def without_blanks(text):
    return re.sub(r'\n([ \t]*\n)+', '\n', text).lstrip('\n')


def output(twk, text, folder, name):
    path = f'{folder}/{name}.tw'
    with open(path, 'w') as f:
        f.write(text)
    p = subprocess.run([twk, 'run', path], capture_output=True, text=True)
    os.remove(path)
    return p.returncode, p.stdout


def places(src, args):
    """(number, form, position, text) of each variant of a program."""
    toks, text_ends = tokens(src)
    gaps = [toks[0][0]] + [a[1] for a in toks]
    shown = [''] + [src[a:b] for a, b in toks] + ['<end>']
    if args.tracked:
        # A single place where a line break is not possible would spoil the whole variant.
        usable = [n for n in range(len(gaps)) if shown[n] not in ('return', 'break', '.', '=')
                  and shown[n + 1] not in ('(', '[', '.') and gaps[n] not in text_ends]
        for form, comment in FORMS.items():
            for first in range(0, min(40, len(usable)), 8):
                chosen, text, last = usable[first::40], '', 0
                for n in chosen:
                    text += src[last:gaps[n]] + comment % n
                    last = gaps[n]
                yield form, f'every 40th from {first}', text + src[last:], chosen
        return
    for form, comment in FORMS.items():
        for n, at in enumerate(gaps):
            if 'end of line' in form and at in text_ends:
                continue
            line = src.count('\n', 0, at) + 1
            where = f'{line}: {shown[n][-20:]!r} | {shown[n + 1][:20]!r}'
            if not args.pairs:
                yield form, where, src[:at] + comment % n + src[at:], [n]
            elif n + 1 < len(gaps):
                then = gaps[n + 1]
                yield (form, where, src[:at] + comment % n + src[at:then] + comment % (n + 1) + src[then:],
                       [n, n + 1])


def check(path, args, fmt):
    with open(path) as f:
        src = f.read()
    if MARK.search(src):
        sys.exit(f'{path} already has a comment like the ones that this tool adds')
    found = list(places(src, args))
    variants = [v[2] for v in found]
    bare = [without_marks(v) for v in variants]
    # An empty line can decide where a comment belongs: above an extern item, whether it goes into
    # the block with it. So the formatter gets the empty lines, and only the results are compared
    # without them.
    plain = fmt.format(bare)
    again = fmt.format([p or '' for p in plain])
    keep = [i for i, p in enumerate(plain) if p is not None and again[i] is not None]
    failures = [('the result without the comment does not parse', *found[i], plain[i])
                for i, p in enumerate(plain) if p is not None and again[i] is None]
    failures += [('a second run changes it, also without the comment', *found[i], plain[i])
                 for i in keep if again[i] != plain[i]]
    once = fmt.format([variants[i] for i in keep])
    twice = fmt.format([o or '' for o in once])
    stripped = fmt.format([without_marks(o or '') for o in once])
    # The comments that a file already has can move, when there is a new one next to them.
    shape = (lambda t: [t[a:b] for a, b in tokens(t)[0]]) if args.tracked else without_blanks
    good = []
    for i, one, two, rest in zip(keep, once, twice, stripped):
        form, where, text, numbers = found[i]
        if one is None:
            problem = 'the variant does not parse'
        else:
            counts = [one.count(f'//@{n}@') for n in numbers]
            if min(counts) == 0:
                problem = 'deleted'
            elif max(counts) > 1:
                problem = 'repeated'
            elif two is None or rest is None:
                problem = 'the result does not parse'
            elif shape(rest) != shape(plain[i]):
                problem = 'the program changed'
            elif two != one:
                problem = 'a second run changes it'
            else:
                good.append((form, where, one, bare[i]))
                continue
        failures.append((problem, form, where, text, numbers, one))
    if args.run:
        programs = sorted({text for g in good for text in (g[2], g[3])})
        with ThreadPoolExecutor(6) as pool:
            ran = dict(zip(programs, pool.map(
                lambda p: output(args.twk, p[1], fmt.folder, f'v{p[0]}'), enumerate(programs))))
        for form, where, one, without in good:
            if ran[one] != ran[without]:
                failures.append((f'the output changed: {ran[one]}', form, where, '', [], one))
    return len(found), len(keep), failures


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('files', nargs='*')
    parser.add_argument('--twk', default=f'{ROOT}/target/twk')
    parser.add_argument('--run', action='store_true')
    parser.add_argument('--pairs', action='store_true')
    parser.add_argument('--tracked', action='store_true')
    parser.add_argument('--show', action='store_true', help='print the result of each failure')
    args = parser.parse_args()
    files = args.files
    if not files and args.tracked:
        files = subprocess.run(['git', '-C', ROOT, 'ls-files', 'src/*.tw'], capture_output=True, text=True).stdout.split()
        files = [f'{ROOT}/{f}' for f in files]
    files = files or sorted(glob.glob(f'{ROOT}/src/tests/suites/fmt_cases/comment_positions/*.tw'))
    failed = False
    with tempfile.TemporaryDirectory() as folder:
        with open(f'{folder}/twinkle.toml', 'w') as f:
            f.write('name = "comments"\n')
        fmt = Formatter(args.twk, folder)
        for path in files:
            total, tried, failures = check(path, args, fmt)
            kinds = collections.Counter(f[0] for f in failures)
            print(f'{os.path.basename(path)}: {total} variants, {tried} tried, '
                  + (', '.join(f'{n} {k}' for k, n in kinds.items()) or 'all good'), flush=True)
            for problem, form, where, _, _, one in failures:
                failed = True
                print(f'  {problem}: {form}, line {where}')
                if args.show and one:
                    print('    ' + one.replace('\n', '\n    '))
    sys.exit(failed)


main()
