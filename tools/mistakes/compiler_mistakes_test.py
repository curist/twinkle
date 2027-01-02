#!/usr/bin/env python3
"""Tests of compiler_mistakes.py with the target/boot.wasm that exists: what counts as a mistake that was noticed. And whether
each list of mistakes still finds its suites and the texts that it changes, which takes no time, while the lists take long."""
import importlib
import signal
import unittest

from compiler_mistakes import ROOT, STARTED, judge, not_once, run

COMPILER = ROOT / 'tools/build/twk_for_suites.sh'
FILE = 'lib/debug/repeated_calls.tw'
LISTS = ['inlining_mistakes', 'native_codegen_mistakes', 'native_known_values_mistakes']


def noticed(old, new):
    return judge(*run(COMPILER, ['repeated_calls'], 100, ('a mistake', FILE, old, new)))


class Mistakes(unittest.TestCase):
    def test_a_suite_notices(self):
        self.assertIn('::', noticed('times == 1 => "once more"', 'times == 1 => "again"'))

    def test_nothing_is_noticed_without_a_mistake(self):
        self.assertIsNone(noticed('times == 1 => "once more"', 'times == 2 - 1 => "once more"'))

    def test_a_mistake_that_the_compiler_rejects_is_not_noticed(self):
        self.assertIsNone(noticed('times == 1 => "once more"', 'times == "1" => "once more"'))

    def test_what_only_hangs_has_noticed_nothing(self):
        self.assertIsNone(judge(-signal.SIGXCPU, STARTED))
        self.assertIsNone(judge(-signal.SIGXCPU, ''))
        self.assertEqual(judge(1, STARTED), 'a test stops the run')

    def test_a_failed_marker_is_noticed_before_a_hang(self):
        self.assertEqual(judge(-signal.SIGXCPU, f'{STARTED}\nxx'), 'a test fails')
        self.assertEqual(judge(-signal.SIGXCPU, f'{STARTED}\n.x.'), 'a test fails')

    def test_a_text_that_is_not_there_once_is_named(self):
        self.assertEqual(not_once([('gone', FILE, 'no such text', '')]), [f'0 times in {FILE}, not once: gone'])

    def test_all_lists_find_what_they_change(self):
        for name in LISTS:
            with self.subTest(name):
                script = importlib.import_module(name)
                self.assertEqual(not_once(script.MISTAKES), [])
                tests = getattr(script, 'SUITES', None) or script.TESTS
                self.assertEqual([s for s in tests if '/' not in s and not (ROOT / f'src/tests/suites/{s}_suite.tw').exists()], [])
                self.assertEqual([s for s in tests if s.endswith('.tw') and not (ROOT / 'src' / s).exists()], [])

    def test_the_first_test_that_noticed_is_named(self):
        self.assertEqual(judge(1, f'{STARTED}\n  x one::a b\n    -> no\n'), 'one::a b')
        self.assertEqual(judge(1, f'{STARTED}\n  x one::a b\n  x two::c\n'), 'one::a b and 1 more')


if __name__ == '__main__':
    unittest.main()
