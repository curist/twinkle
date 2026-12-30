#!/usr/bin/env python3
"""The versions in C of functions for strings (tools/native/twinkle_text.h). `system/text.c` calls them directly and
compares each answer with that of a simple loop. This also makes mistakes in them, one at a time, and sees that it notices
each. That a program gets the same as from the shared versions is for `strings.tw` in tools/native/programs, which check.py
compares with Wasm.

It also calls them with null, which no program does: that has to end with the error that Wasm has. And clang has to refuse a
version that is not what the compiler expects.

    tools/native/text_check.py
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import BUILDS, HERE, ROOT, builder, copy_of_runtime, ended, jobs, limited, natively, not_killed, outcome, read_c, write_c

# Who notices a mistake, and with which message: the function that gives another answer than a simple loop, or the sanitizer of
# `check`, where it exists. A read outside of a string changes no answer, or only by chance.
SANITIZER = r'AddressSanitizer: heap-buffer-overflow'
CMP, EQ, FIND, SAME_AT = (rf'error: {name}\(.* but a simple loop says' for name in ('cmp', 'eq', 'find', 'same_at'))
# A name, a text that is in twinkle_text.h exactly once, what comes in its place, and the message.
MISTAKES = [
    ('the order of 16 bytes looks at the first half only', 'return order ? order : tw_order_8(a + 8, b + 8);', 'return order;', CMP),
    ('the order looks at the second half first', 'int order = tw_order_8(a, b);\n      return order ? order : tw_order_8(a + 8, b + 8);',
     'int order = tw_order_8(a + 8, b + 8);\n      return order ? order : tw_order_8(a, b);', CMP),
    ('the order of 8 bytes begins with the last one', '__builtin_bswap64(x) < __builtin_bswap64(y)', 'x < y', CMP),
    ('the order of 4 bytes begins with the last one', '__builtin_bswap32(x) < __builtin_bswap32(y)', 'x < y', CMP),
    ('the order leaves out what follows 8 bytes', 'order : tw_order_8(a + length - 8, b + length - 8)', 'order : 0', CMP),
    ('the order leaves out what follows 4 bytes', 'order : tw_order_4(a + length - 4, b + length - 4)', 'order : 0', CMP),
    ('the order leaves out the last of a few bytes', 'for (; length; a++, b++, length--) {\n    if (*a != *b) return *a - *b;',
     'for (; length > 1; a++, b++, length--) {\n    if (*a != *b) return *a - *b;', CMP),
    ('8 bytes are compared where there are fewer', 'if (length >= 8) {\n    int order', 'if (length >= 7) {\n    int order', SANITIZER),
    ('== takes blocks that differ for the same', 'if (__builtin_reduce_or(x ^ y)) return 0;', '', EQ),
    ('== leaves out what follows 8 bytes', 'memcpy(&last_y, b + length - 8, 8);', 'last_y = last_x;', EQ),
    ('== leaves out what follows 4 bytes', 'memcpy(&last_y, b + length - 4, 4);', 'last_y = last_x;', EQ),
    ('== leaves out the last of a few bytes', 'for (; length; a++, b++, length--) {\n    if (*a != *b) return 0;',
     'for (; length > 1; a++, b++, length--) {\n    if (*a != *b) return 0;', EQ),
    ('== does not compare lengths', 'if (length != tw_text_length(b)) return 0;', '', EQ),
    ('== leaves out the last byte', 'tw_text_bytes(b), (size_t)length)',
     'tw_text_bytes(b), (size_t)(length > 0 ? length - 1 : 0))', EQ),
    ('bytes above 127 are less than others', 'int order = tw_compare_bytes(tw_text_bytes(a), tw_text_bytes(b), (size_t)shorter);',
     'int order = 0; for (int i = 0; i < shorter && !order; i++) order = (int8_t)tw_text_bytes(a)[i] - (int8_t)tw_text_bytes(b)[i];', CMP),
    ('the order ends at a zero, as for strings of C', 'int order = tw_compare_bytes(', 'int order = strncmp((char *)', CMP),
    ('the order leaves out lengths', 'if (order == 0) order = length_a - length_b;', '', CMP),
    ('the order compares too much', '? length_a : length_b;', '? length_b : length_a;', SANITIZER),
    ('a part may be too long by one', 'if (at < 0 || at > last) return 0;', 'if (at < 0 || at > last + 1) return 0;', SAME_AT),
    ('a part may be before the start', 'if (at < 0 || at > last) return 0;', 'if (at > last) return 0;', SAME_AT),
    ('one byte is not looked for at the last place', '(size_t)(last - from + 1)', '(size_t)(last - from)', FIND),
    ('one byte is found from the start only', 'found - text', 'found - text - from', FIND),
    ('a part is not found at the last place', 'while (at <= last)', 'while (at < last)', FIND),
    ('the middle is not compared', 'tw_same_bytes(text + at + 1, wanted + 1, (size_t)(length - 2))', 'true', FIND),
    ('the last byte is taken from another place', '*ends = text + length - 1', '*ends = text + length - 2', FIND),
    ('a block with a candidate is skipped', '(b == lasts))) at = next', '(b == lasts)) || 1) at = next', FIND),
    ('a block goes past the end', 'if (next - at >= 16)', 'if (next - at >= 15)', SANITIZER),
]
# What the compiler expects of the versions in C, see boot/compiler/codegen/c/versions.tw. Without these
# the program must not even be built. The last text is in the message of clang.
NOT_BUILT = [
    ('a version is missing', 'static int32_t rt_str__cmp(', 'static int32_t rt_str__compare(', 'rt_str__cmp'),
    ('a version has other parameters', 'twinkle_text__same_at(tw_ref s, int64_t at,', 'twinkle_text__same_at(tw_ref s, int32_t at,', 'conflicting types'),
]
# Calls with null, for the start of the program.
NULLS = ['rt_str__eq(0, 0)', 'rt_str__eq(s, 0)', 'rt_str__eq(0, s)', 'rt_str__cmp(0, s)', 'rt_str__cmp(s, 0)',
         'twinkle_text__find(0, s, 0)', 'twinkle_text__find(s, 0, 0)', 'twinkle_text__same_at(0, 0, s)',
         'twinkle_text__same_at(s, 0, 0)']
NULL_ERROR = 'dereferencing a null pointer'
START = 'static void program(void) {\n'


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--jobs', type=int, default=jobs(6))
    args = p.parse_args()

    failed = 0

    def report(name, problem):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f': {problem}' if problem else ''), flush=True)

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(args.jobs) as pool:
        def build(name, source, options, old='', new=''):
            """The program with this change in twinkle_text.h, or None and the reason why there is none."""
            here = f'{folder}/{name}'
            copy_of_runtime(here)
            if old:
                with open(f'{here}/twinkle_text.h') as f:
                    text = f.read()
                if text.count(old) != 1:
                    return None, f'the text to change is there {text.count(old)} times'
                with open(f'{here}/twinkle_text.h', 'w') as f:
                    f.write(text.replace(old, new))
            tool = f'{here}/build.sh'
            if source.endswith('.c'):
                # It finds the changed file where it finds the others. Nothing else has it, so the runtime is the real one, and
                # only this file is compiled for each mistake.
                os.makedirs(f'{here}/system')
                shutil.copy(source, f'{here}/system')
                source, tool = f'{here}/system/{os.path.basename(source)}', f'{HERE}/build.sh'
            built = subprocess.run([tool, source, '-o', f'{here}/program', *options], capture_output=True, text=True)
            return (None, built.stderr[:2000]) if built.returncode else (f'{here}/program', None)

        def compared(name, which, old='', new=''):
            """What system/text.c says: whether it ended well, and its messages."""
            exe, problem = build(name, f'{HERE}/system/text.c', [*BUILDS[which], *([] if which == 'check' else ['-DTW_NEVER_FREE'])], old, new)
            if problem:
                return False, problem
            p = subprocess.run(limited(natively([exe]), 60), capture_output=True, text=True, errors='replace')
            not_killed(p.returncode)
            if not ended(p.returncode):
                return False, 'it does not end'
            return p.returncode == 0 and bool(re.fullmatch(r'\d+ answers are the same\n', p.stdout)), p.stdout + p.stderr

        def noticed(number, mistake):
            name, old, new, message = mistake
            _, said = compared(f'mistake_{number}', 'check' if message == SANITIZER else 'O2', old, new)
            return None if re.search(message, said) else f'nobody notices it: {said[:1000]}'

        for which in (b for b in ('O0', 'O2', 'check') if b in BUILDS):
            fine, said = compared(which, which)
            report(f'{which} the same answers as simple loops', None if fine else said[:1000])
        mistakes = [m for m in MISTAKES if m[3] != SANITIZER or 'check' in BUILDS]
        for (name, *_), problem in zip(mistakes, pool.map(noticed, range(len(mistakes)), mistakes)):
            report(f'mistake: {name}', problem)

        source = f'{HERE}/programs/strings.tw'
        subprocess.run([builder(args.twk), 'build', source, '--c-files', f'{folder}/generated'], check=True, stdout=subprocess.DEVNULL)
        for i, (name, old, new, message) in enumerate(NOT_BUILT):
            _, problem = build(f'not_built_{i}', f'{folder}/generated', BUILDS['O2'], old, new)
            report(name, None if problem and message in problem else problem or 'clang takes it')

        # The program calls one of these first, if it gets a number.
        cases = ''.join(f'    case {i}: printf("%d", (int){call}); exit(0);\n' for i, call in enumerate(NULLS, 1))
        c = read_c(f'{folder}/generated')
        assert c['program.c'].count(START) == 1
        c['program.c'] = c['program.c'].replace(START, f'void nulls(void);\n{START}  nulls();\n')
        c[next(f for f, text in c.items() if '#include "twinkle_text.h"' in text)] += (
            f'void nulls(void) {{\n  tw_ref s = tw_new_text("s");\n  switch (tw_argc > 1 ? atoi(tw_argv[1]) : 0) {{\n{cases}  }}\n}}\n')
        write_c(f'{folder}/nulls_c', c)
        exe, problem = build('nulls', f'{folder}/nulls_c', BUILDS['O2'])
        report('the program for calls with null', problem)
        if exe:
            got, want = outcome(natively([exe])), outcome([args.twk, 'run', source])
            report('strings.tw', None if got == want else f'{got}, wanted {want}')
            for i, call in enumerate(NULLS, 1):
                got = outcome(natively([exe, str(i)]))
                report(call, None if got == (b'', NULL_ERROR, 1) else got)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
