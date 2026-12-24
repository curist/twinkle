"""Closures, variables of the top level that they and functions read, and `defer`."""
from case import Program, Ran
from language import Code, program


class Closures(Code):
    LET = ['Int', 'Int', 'Vec', 'Vec', 'Rec', 'Nest', 'Fun', 'Fun', 'Fun', 'Str']
    EXPRESSIONS = dict(Code.EXPRESSIONS, make=6)
    STATEMENTS = dict(Code.STATEMENTS, defer=5, block=4, let=6, stash=2)
    SHADOW = .25


def make(seed):
    code = Closures(seed)
    # The first variables of the top level are bound before any function is called.
    first, bind = code.main(code.r.randrange(3, 6), share=.2)
    for _ in range(code.r.randrange(1, 4)):
        code.function()
    then, run = code.main(code.r.randrange(4, 10))
    return code, (f'{first}\n{then}', lambda e, d: (bind(e, d), run(e, d)))


def generate(seed):
    text, printed, error = program(make, seed)
    return [Program({'main': text}, Ran(printed, error))]
