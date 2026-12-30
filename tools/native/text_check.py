#!/usr/bin/env python3
"""The versions in C of functions for strings (tools/native/twinkle_text.h). That they do the same as the
shared versions is for `strings.tw` in tools/native/programs, which check.py compares with Wasm. This makes
mistakes in them, one at a time, and sees that `strings.tw` notices each, or clang. A search that gives a place
before the one where it began would keep a program busy forever, so these answers are looked at first, by themselves.
It also calls them with null,
which no program does: that has to end with the error that Wasm has.

    tools/native/text_check.py
"""
import argparse
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import BUILDS, HERE, ROOT, builder, copy_of_runtime, ended, jobs, natively, outcome, read_c, write_c

CPU_SECONDS = 20

# A name, a text that is in twinkle_text.h exactly once, what comes in its place, and the build that notices
# it. A read outside of a string changes nothing that is printed, or only by chance, so that is for the
# sanitizers of `check`, where it exists.
MISTAKES = [
    ('the order of 16 bytes looks at the first half only', 'return order ? order : tw_order_8(a + 8, b + 8);', 'return order;', 'O2'),
    ('the order looks at the second half first', 'int order = tw_order_8(a, b);\n      return order ? order : tw_order_8(a + 8, b + 8);',
     'int order = tw_order_8(a + 8, b + 8);\n      return order ? order : tw_order_8(a, b);', 'O2'),
    ('the order of 8 bytes begins with the last one', '__builtin_bswap64(x) < __builtin_bswap64(y)', 'x < y', 'O2'),
    ('the order of 4 bytes begins with the last one', '__builtin_bswap32(x) < __builtin_bswap32(y)', 'x < y', 'O2'),
    ('the order leaves out what follows 8 bytes', 'order : tw_order_8(a + length - 8, b + length - 8)', 'order : 0', 'O2'),
    ('the order leaves out what follows 4 bytes', 'order : tw_order_4(a + length - 4, b + length - 4)', 'order : 0', 'O2'),
    ('the order leaves out the last of a few bytes', 'for (; length; a++, b++, length--) {\n    if (*a != *b) return *a - *b;',
     'for (; length > 1; a++, b++, length--) {\n    if (*a != *b) return *a - *b;', 'O2'),
    ('8 bytes are compared where there are fewer', 'if (length >= 8) {\n    int order', 'if (length >= 7) {\n    int order', 'check'),
    ('== takes blocks that differ for the same', 'if (__builtin_reduce_or(x ^ y)) return 0;', '', 'O2'),
    ('== leaves out what follows 8 bytes', 'memcpy(&last_y, b + length - 8, 8);', 'last_y = last_x;', 'O2'),
    ('== leaves out what follows 4 bytes', 'memcpy(&last_y, b + length - 4, 4);', 'last_y = last_x;', 'O2'),
    ('== leaves out the last of a few bytes', 'for (; length; a++, b++, length--) {\n    if (*a != *b) return 0;',
     'for (; length > 1; a++, b++, length--) {\n    if (*a != *b) return 0;', 'O2'),
    ('== does not compare lengths', 'if (length != tw_text_length(b)) return 0;', '', 'check'),
    ('== leaves out the last byte', 'tw_text_bytes(b), (size_t)length)',
     'tw_text_bytes(b), (size_t)(length > 0 ? length - 1 : 0))', 'O2'),
    ('bytes above 127 are less than others', 'int order = tw_compare_bytes(tw_text_bytes(a), tw_text_bytes(b), (size_t)shorter);',
     'int order = 0; for (int i = 0; i < shorter && !order; i++) order = (int8_t)tw_text_bytes(a)[i] - (int8_t)tw_text_bytes(b)[i];',
     'O2'),
    ('the order ends at a zero, as for strings of C', 'int order = tw_compare_bytes(', 'int order = strncmp((char *)', 'O2'),
    ('the order leaves out lengths', 'if (order == 0) order = length_a - length_b;', '', 'O2'),
    ('the order compares too much', '? length_a : length_b;', '? length_b : length_a;', 'check'),
    ('a part may be too long by one', 'if (at < 0 || at > last) return 0;', 'if (at < 0 || at > last + 1) return 0;', 'check'),
    ('a part may be before the start', 'if (at < 0 || at > last) return 0;', 'if (at > last) return 0;', 'check'),
    ('one byte is not looked for at the last place', '(size_t)(last - from + 1)', '(size_t)(last - from)', 'O2'),
    ('one byte is found from the start only', 'found - text', 'found - text - from', 'O2'),
    ('a part is not found at the last place', 'while (at <= last)', 'while (at < last)', 'O2'),
    ('the middle is not compared', 'tw_same_bytes(text + at + 1, wanted + 1, (size_t)(length - 2))', 'true', 'O2'),
    ('the last byte is taken from another place', '*ends = text + length - 1', '*ends = text + length - 2', 'O2'),
    ('a block with a candidate is skipped', '(b == lasts))) at = next', '(b == lasts)) || 1) at = next', 'O2'),
    ('a block goes past the end', 'if (next - at >= 16)', 'if (next - at >= 15)', 'check'),
]
# What the compiler expects of the versions in C, see boot/compiler/codegen/c/versions.tw. Without these
# the program must not even be built.
NOT_BUILT = [
    ('a version is missing', 'static int32_t rt_str__cmp(', 'static int32_t rt_str__compare('),
    ('a version has other parameters', 'twinkle_text__same_at(tw_ref s, int64_t at,', 'twinkle_text__same_at(tw_ref s, int32_t at,'),
]
NO_MISTAKE = ('no mistake', '#pragma once', '#pragma once')

# Calls with null, for the start of the program.
NULLS = ['rt_str__eq(0, 0)', 'rt_str__eq(s, 0)', 'rt_str__eq(0, s)', 'rt_str__cmp(0, s)', 'rt_str__cmp(s, 0)',
         'twinkle_text__find(0, s, 0)', 'twinkle_text__find(s, 0, 0)', 'twinkle_text__same_at(0, 0, s)',
         'twinkle_text__same_at(s, 0, 0)']
# Searches and the place that each has to find, also for the start.
ANSWERS = [('twinkle_text__find(tw_new_text("aa"), tw_new_text("a"), 1)', 1),
           ('twinkle_text__find(tw_new_text("abab"), tw_new_text("ab"), 1)', 2),
           ('twinkle_text__find(tw_new_text("abab"), tw_new_text("ab"), 3)', -1)]
NULL_ERROR = 'dereferencing a null pointer'
START = 'static void program(void) {\n'


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--jobs', type=int, default=jobs(6))
    args = p.parse_args()

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(args.jobs) as pool:
        source = f'{HERE}/programs/strings.tw'
        subprocess.run([builder(args.twk), 'build', source, '--c-files', f'{folder}/generated'], check=True, stdout=subprocess.DEVNULL)
        want = outcome([args.twk, 'run', source])

        def at_start(c, name, body):
            """Has the program call a function `name` first, which is in a file that knows the functions for strings."""
            assert c['program.c'].count(START) == 1
            c['program.c'] = c['program.c'].replace(START, f'void {name}(void);\n{START}  {name}();\n')
            c[next(f for f, text in c.items() if '#include "twinkle_text.h"' in text)] += f'void {name}(void) {{\n{body}}}\n'

        c = read_c(f'{folder}/generated')
        at_start(c, 'answers', ''.join(
            f'  if ({call} != {answer}) {{\n    fprintf(stderr, "error: wrong answer {i}\\n");\n    exit(3);\n  }}\n'
            for i, (call, answer) in enumerate(ANSWERS, 1)))
        write_c(f'{folder}/c', c)

        def run(number, build, name='', old='', new=''):
            """What the program does after the change, or an error of clang."""
            here = f'{folder}/{number}_{build}'
            copy_of_runtime(here)
            with open(f'{here}/twinkle_text.h') as f:
                text = f.read()
            if text.count(old) != 1:
                return f'the text to change is there {text.count(old)} times'
            with open(f'{here}/twinkle_text.h', 'w') as f:
                f.write(text.replace(old, new))
            built = subprocess.run([f'{here}/build.sh', f'{folder}/c', '-o', f'{here}/program', *BUILDS[build]],
                                   capture_output=True, text=True)
            if built.returncode:
                return built.stderr[:1000]
            return outcome(natively([f'{here}/program']), {}, CPU_SECONDS)

        failed = 0
        for i, (name, old, new) in enumerate(NOT_BUILT):
            got = run(f'not_built_{i}', 'O2', name, old, new)
            fine = isinstance(got, str) and ('rt_str__cmp' in got or 'conflicting types' in got)
            failed += not fine
            print(f'{"ok" if fine else "FAILED":7}{name}' + ('' if fine else f': {got}'), flush=True)

        runs = [r for r in [(*NO_MISTAKE, build) for build in ('O2', 'check')] + MISTAKES if r[3] in BUILDS]
        results = pool.map(lambda r: run(r[0], r[1][3], *r[1][:3]), enumerate(runs))
        for (name, _, _, build), got in zip(runs, results):
            fine = got == want if name == NO_MISTAKE[0] else not isinstance(got, str) and got != want and ended(got[2])
            failed += not fine
            reason = '' if fine else f': {got}' if isinstance(got, str) else ': nobody notices it'
            print(f'{"ok" if fine else "FAILED":7}{build} {name}{reason}', flush=True)

        cases = ''.join(f'    case {i}: printf("%d", (int){call}); exit(0);\n' for i, call in enumerate(NULLS, 1))
        c = read_c(f'{folder}/c')
        at_start(c, 'nulls', f'  tw_ref s = tw_new_text("s");\n  switch (tw_argc > 1 ? atoi(tw_argv[1]) : 0) {{\n{cases}  }}\n')
        write_c(f'{folder}/nulls_c', c)
        subprocess.run([f'{HERE}/build.sh', f'{folder}/nulls_c', '-o', f'{folder}/nulls'], check=True)
        for i, call in enumerate(NULLS, 1):
            got = outcome(natively([f'{folder}/nulls', str(i)]))
            fine = got == (b'', NULL_ERROR, 1)
            failed += not fine
            print(f'{"ok" if fine else "FAILED":7}{call}' + ('' if fine else f': {got}'))
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
