#!/usr/bin/env python3
"""Tests of compiler_mistakes.py with the target/twk that exists: what counts as a mistake that was noticed. And whether
each script `*_mistakes.py` still finds its tests and the texts that it changes, which takes no time, while the scripts take long."""
import importlib
import os
import re
import signal
import unittest
from pathlib import Path

from compiler_mistakes import ROOT, STARTED, in_blocks, judge, not_once, run

COMPILER = Path(os.environ.get('TWK', ROOT / 'target/twk')).resolve()
FILE = 'lib/text/line_index.tw'


def noticed(tests, old, new):
    assert (ROOT / 'boot' / FILE).read_text().count(old) == 1, old
    return judge(*run(COMPILER, tests, 100, ('a mistake', FILE, old, new)))


class Mistakes(unittest.TestCase):
    def test_a_test_block_notices(self):
        self.assertRegex(noticed([FILE], '== 10', '== 11'), r'^[^:]+ and \d+ more$')

    def test_nothing_is_noticed_without_a_mistake(self):
        self.assertIsNone(noticed([FILE], '== 10', '== 5 + 5'))

    def test_a_mistake_that_the_compiler_rejects_is_not_noticed(self):
        self.assertIsNone(noticed([FILE], '== 10', '== "10"'))

    def test_a_suite_and_a_test_block_each_notice(self):
        self.assertRegex(noticed(['repeated_calls', FILE], '== 10', '== 11'), r'^[^:]+ and \d+ more$')
        in_the_suite = ('a mistake', 'lib/debug/repeated_calls.tw', 'times == 1 => "once more"', 'times == 1 => "again"')
        self.assertRegex(judge(*run(COMPILER, ['repeated_calls', FILE], 100, in_the_suite)), '::')

    def test_what_only_hangs_has_noticed_nothing(self):
        self.assertIsNone(judge(-signal.SIGXCPU, STARTED))
        self.assertIsNone(judge(-signal.SIGXCPU, ''))
        self.assertEqual(judge(1, STARTED), 'a test stops the run')

    def test_a_text_that_is_not_there_once_is_named(self):
        self.assertEqual(not_once([('gone', FILE, 'no such text', '')]), [f'0 times in {FILE}, not once: gone'])

    def test_all_scripts_find_what_they_change(self):
        names = [f.stem for f in Path(__file__).parent.glob('*_mistakes.py') if re.search('^(from|import) compiler_mistakes', f.read_text(), re.M)]
        self.assertLess({'parts_mistakes', 'native_codegen_mistakes', 'record_results_mistakes'}, set(names))
        for name in names:
            with self.subTest(name):
                script = importlib.import_module(name)
                self.assertEqual(not_once([*script.MISTAKES, *getattr(script, 'HARMLESS', [])]), [])
                files = [t if in_blocks(t) else f'tests/suites/{t}_suite.tw' for t in script.SUITES]
                self.assertEqual([f for f in files if not (ROOT / 'boot' / f).exists()], [])

    def test_the_first_test_that_noticed_is_named(self):
        self.assertEqual(judge(1, f'{STARTED}\n  x one::a b\n    -> no\n'), 'one::a b')
        self.assertEqual(judge(1, 'boot/a.tw\n  x a b\n    no\n  x c\n\nRan 3 tests: 1 passed, 2 failed\n'), 'a b and 1 more')


if __name__ == '__main__':
    unittest.main()
