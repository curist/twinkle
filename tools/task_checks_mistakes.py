#!/usr/bin/env python3
"""Checks that the test suite notices mistakes in where a program with tasks can be stopped (boot/compiler/codegen/c/checks.tw).

    python3 tools/task_checks_mistakes.py [NAME ...]

That a program without a check gives no turn is in tools/native/turn_check.py.
"""
import sys

import compiler_mistakes

SUITES = ['task_checks']
CHECKS = 'compiler/codegen/c/checks.tw'
COUNTED = 'compiler/codegen/c/counted_loops.tw'
GRAPH = 'compiler/codegen/c/call_graph.tw'
MODULE = 'compiler/codegen/c/module.tw'

MISTAKES = [
    # Loops
    ('a loop that does not count has no check', CHECKS,
     '.None => LoopCheck.EachRound,', '.None => LoopCheck.NotNeeded,'),
    ('a loop that counts has no check', CHECKS,
     'c.has_only_end() => .InPieces(c),', 'c.has_only_end() => .NotNeeded,'),
    ('no check between two pieces', COUNTED,
     '.concat([.Call(check.name), .Br(outer)])', '.concat([.Br(outer)])'),
    ('every number is a small one', COUNTED,
     'start > -4096 and end < 4096', 'start > -4096 and end < 4096000'),
    ('a loop that counts only sometimes runs in pieces', COUNTED,
     '      .Differs => .Differs,\n      .Times(m) => if n == m {\n        a\n      } else {\n        .Differs\n      },',
     '      .Differs => a,\n      .Times(m) => if n > m {\n        a\n      } else {\n        b\n      },'),
    ('the check of a loop inside is always enough', CHECKS,
     'if always_checks(a.body, label) {',
     'if a.pieces or always_checks(a.body, label) {'),
    ('a loop with a loop inside is short', CHECKS,
     '    .Loop(_, _, _) => true,\n    .ArrayCopy', '    .Loop(_, _, _) => false,\n    .ArrayCopy'),
    # Circles
    ('a circle of several functions has no check', CHECKS,
     '  for left.len() > 0 {', '  for left.len() < 0 {'),
    ('each function of a circle has a check', CHECKS,
     'next = .concat(circle.nodes.filter(fn(n) { n != node }))',
     'for n in circle.nodes {\n            chosen[n] = true\n          }'),
    ('nobody knows what a function value leads to', GRAPH,
     '  g.nodes = .concat(there.keys())\n', ''),
    ('the check is also on the way that ends', CHECKS,
     '    go.check_on_the_way(body)\n  }\n}', '    begin_with_check(body)\n  }\n}'),
    # What has none
    ('the runtime has checks', CHECKS,
     '  sym.starts_with(from_source)\n', '  true\n'),
    ('a program without tasks has checks', MODULE,
     '    } else {\n      linked\n    },', '    } else {\n      with_checks(types, linked)\n    },'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
