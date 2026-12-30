#!/usr/bin/env python3
"""Checks that the test suite notices mistakes in how a native program with tasks treats what these share.

    python3 tools/shared_by_tasks_mistakes.py [NAME ...]

Mistakes in the C are in tools/native/shared_check.py and forms_check.py, which run programs.
"""
import sys

import compiler_mistakes

SUITES = ['shared_by_tasks']
VARIABLES = 'compiler/opt/module_vars.tw'
OWNERSHIP = 'compiler/backend/runtime_ownership.tw'
BUILTINS = 'compiler/builtins.tw'
CODEGEN = 'compiler/codegen/codegen.tw'
INSTRUCTIONS = 'compiler/codegen/c/instructions.tw'

MISTAKES = [
    ('a module variable keeps its owner', OWNERSHIP,
     '.Anywhere => .Escape,', '.Anywhere => .Consume,'),
    ('a module variable has no owner on Wasm either', OWNERSHIP,
     '.AtWaits => .Consume,', '.AtWaits => .Escape,'),
    ('a loop does not see that a cell tells how far it is', VARIABLES,
     '.Anywhere => facts.publishes,', '.Anywhere => false,'),
    ('a loop stores on Wasm as if tasks ran at the same time', VARIABLES,
     '.AtWaits => false,\n          .Anywhere => facts', '.AtWaits => facts.publishes,\n          .Anywhere => facts'),
    ('a task that starts does not see what the loop stored', BUILTINS,
     '"channel$close", "task$spawn"].contains(entry.name)', '"channel$close"].contains(entry.name)'),
    ('a function value that starts tasks is not seen', VARIABLES,
     'f.calls.has(spawn.id) or f.taken.has(spawn.id)', 'f.calls.has(spawn.id)'),
    ('the runtime takes room in two steps', CODEGEN,
     'with_locked_memory(with_shared_room(modules))', 'with_locked_memory(modules)'),
    ('the memory for buffers has no lock', CODEGEN,
     'with_locked_memory(with_shared_room(modules))', 'with_shared_room(modules)'),
    ('a cell is read like any field', INSTRUCTIONS,
     '.Anywhere => "TW_LOAD_CELL",', '.Anywhere => "TW_FIELD",'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
