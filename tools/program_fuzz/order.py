"""Operands, arguments and update targets that change the variables used beside them.

In half of the programs an operand can also wait, while another task changes two variables
of the top level."""
from case import Program, Ran
from language import Code, program

TASK = '''moving := 0
moving_too := 0
asked := Cell.new(false)
finished := Cell.new(false)
fn wait(n: Int) Int {
asked.set(true)
for asked.get() { Task.yield() }
n
}
fn run() Void {
BODY
finished.set(true)
}
job := Task.spawn(fn() {
run()
0
})
for !finished.get() {
if asked.get() {
moving = (moving + 1) % 3
moving_too = (moving_too + 1) % 3
asked.set(false)
}
Task.yield()
}
println("${job.await()}")'''


class Order(Code):
    LET = ['Int', 'Vec', 'Rec', 'Out', 'Nest', 'Recs', 'Map', 'Str']
    EXPRESSIONS = dict(Code.EXPRESSIONS, variable=6, literal=1, make=9, block=7, call=1)
    STATEMENTS = dict(Code.STATEMENTS, let=3, assign=12, update=4, loop=1)
    SIMPLE = .1
    LONG = 2
    waits = False
    root = None

    def make_int(self, s):
        if self.waits and self.r.random() < .4:
            return self.moves(self.expr('Int', s))
        return super().make_int(s)

    def moves(self, piece):
        """A variable that another task changes, or a wait in which it does so."""
        if self.r.random() < .5:
            return self.r.choice(['moving', 'moving_too']), lambda e: self.moving

        def wait(e):
            value = piece[1](e)
            self.moving = (self.moving + 1) % 3
            return value
        return f'wait({piece[0]})', wait

    def index(self, s, simple=False):
        """An index can change the variable that is being indexed."""
        n = self.r.randrange(3)
        if self.waits and self.r.random() < .4:
            return self.moves((str(n), lambda e: n))
        if s.depth <= self.DEPTH and self.r.random() < .5:
            root, inner = self.root, s.inner().but(depth=s.depth + 2)
            if piece := self.do_assign(inner, only=root):
                text, assign = piece

                def change(e):
                    assign(e, [])
                    return n
                return f'{{\n{text}\n{n}\n}}', change
        return super().index(s, simple)


def make(seed, waits):
    code = Order(seed)
    code.waits, code.moving = waits, 0
    if waits:
        code.ZERO = 0      # the program would wait forever for a task that has failed
    else:
        for _ in range(code.r.randrange(2)):
            code.function(2)
        return code, code.main(code.r.randrange(4, 9))
    # The statements become the body of a function, whose variables are its own.
    text, run = code.main(code.r.randrange(4, 9))
    code.live = {}
    return code, (TASK.replace('BODY', text), lambda e, d: (run(e, d), code.print('0')))


def generate(seed):
    waits = seed % 2 == 1
    text, printed, error = program(lambda s: make(s, waits), seed)
    return [Program({'main': text}, Ran(printed, error))]
