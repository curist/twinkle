"""Updates of vectors, records and dicts that share parts under several names."""
from case import Program, Ran
from language import Code, program


class Values(Code):
    LET = ['Vec', 'Vec', 'Vec', 'Rec', 'Rec', 'Out', 'Nest', 'Recs', 'Map', 'Map', 'Pair', 'Int']
    STATEMENTS = dict(Code.STATEMENTS, alias=8, loop=3)
    START = 3
    DEPTH = 2


def make(seed):
    code = Values(seed)
    for _ in range(code.r.randrange(2, 5)):
        code.function()
    text, run = code.main(code.r.randrange(4, 10))
    if code.r.random() < .3:
        return code, (text, run)
    # Variables of a function are tracked more closely than those of the top level.
    code.live = {}
    return code, (f'fn run() Void {{\n{text}\n}}\nrun()', run)


def generate(seed):
    text, printed, error = program(make, seed)
    return [Program({'main': text}, Ran(printed, error))]
