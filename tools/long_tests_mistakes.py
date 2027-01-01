#!/usr/bin/env python3
"""Checks that the tests notice mistakes in which tests are named for their time (boot/stdlib/testing/long_tests.tw). How the times get there
is checked with mistakes in tools/native/exit_check.py for Wasm, and in tests_check.py there for native programs.

    python3 tools/long_tests_mistakes.py [NAME ...]
"""
import sys

import compiler_mistakes

SUITES = ['tests/library/long_tests.tw']
LONG = 'stdlib/testing/long_tests.tw'

MISTAKES = [
    ('short tests are named', LONG, 't.us >= least_us and ', ''),
    ('small parts are named', LONG, ' and t.us * 100 >= whole * least_percent', ''),
    ('exactly 5 percent are too little', LONG, 't.us * 100 >= whole', 't.us * 100 > whole'),
    ('exactly 100 ms are too little', LONG, 't.us >= least_us', 't.us > least_us'),
    ('there is a heading for nothing', LONG, 'if rows.is_empty() {', 'if false {'),
    ('a program is measured alone', LONG, 'whole: a.whole + b.whole', 'whole: a.whole.max(b.whole)'),
    ('what stands out in one program is not looked at again', LONG,
     '.filter(fn(t) { t.stands_out(times.whole) })', '.filter(fn(_) { true })'),
    ('the tests of the second program are lost', LONG, 'a.tests.concat(b.tests)', 'a.tests'),
    ('the programs of the second one are lost', LONG, 'a.programs.concat(b.programs)', 'a.programs'),
    ('the shortest is first', LONG, 'b._0.us.compare(a._0.us)', 'a._0.us.compare(b._0.us)'),
    ('a test that works is said to wait', LONG, 'us * waits_from', 'us'),
    ('nobody is said to wait', LONG, 't.us > us * waits_from', 'false'),
    ('a program that works is named', LONG, ' and p.has_waited()', ''),
    ('a program that is a small part is named', LONG, 'p.stands_out(times.whole) and ', ''),
    ('a program counts beside its tests', LONG,
     '  times.programs = .append(program)\n', '  times.programs = .append(program)\n  times.whole = times.whole + program.us\n'),
    ('a name can take two lines', LONG, 'name.replace("\\n", " ")', 'name'),
    ('a name ends at its first space', LONG, 'line.slice(at + 1, line.len())', 'line.slice(at + 1, line.len()).split(" ")[0]'),
    ('a program does not tell the whole', LONG, '["${times.whole}"]', '["0"]'),
    ('1000 ms are shown', LONG, 'us < 999500', 'us < 1000000'),
    ('times are cut', LONG, '(us + 500) / 1000', 'us / 1000'),
    ('parts are cut', LONG, 'us * 200 + whole', 'us * 200'),
    ('a run that took no time divides by it', LONG, '(whole * 2).max(1)', '(whole * 2)'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
