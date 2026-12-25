"""Operands and branches that leave instead of having a value: `return`, `break`, `continue`
and `error`, also where nothing after them can run."""
from case import Program, Ran
from language import Code, program


class Exits(Code):
    LEAVE = .12
    LET = Code.LET + ['Fun']
    EXPRESSIONS = dict(Code.EXPRESSIONS, choose=6, cases=3, block=4)
    STATEMENTS = dict(Code.STATEMENTS, leave=4, branch=5, loop=4, scan=2, defer=2)

    def make_bool(self, s):
        """Conditions are often constant."""
        if self.r.random() < .4:
            text, value = self.r.choice([('true', True), ('false', False), ('(1 > 2)', False),
                                         ('(3 % 2 == 1)', True), ('(true and false)', False), ('(!false)', True)])
            return text, lambda e: value
        return super().make_bool(s)


def make(seed):
    code = Exits(seed)
    for _ in range(code.r.randrange(2, 5)):
        code.function()
    # Most programs do not end with an error at once.
    code.LEAVE = code.r.choice([0, .03])
    return code, code.main(code.r.randrange(3, 8))


def generate(seed):
    text, printed, error = program(make, seed)
    return [Program({'main': text}, Ran(printed, error))]
