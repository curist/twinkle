"""What a generator makes, and what can come of running a program."""
from typing import NamedTuple


class Ran(NamedTuple):
    """The program ran: what it printed, and the message of the error that ended it, if any."""
    printed: str
    error: str | None = None

    def __str__(self):
        end = f'(ended with the error: {self.error})\n' if self.error else ''
        return f'ran and printed:\n{self.printed}{end}'


class Rejected(NamedTuple):
    """The compiler reported ordinary errors in the program."""
    errors: tuple = ()

    def __str__(self):
        return 'rejected: ' + '; '.join(self.errors)


class Valid(NamedTuple):
    """Wanted where the generator does not know the output: the program is accepted, prints
    `BEGIN` first and `END` last, or ends with one of `errors`. With `rejectable`, the program
    may also contain mistakes, so that an ordinary compile error is as good."""
    errors: tuple = ()
    rejectable: bool = False

    def __str__(self):
        ends = ''.join(f', or an end with the error {e}' for e in self.errors)
        return f'ran from {BEGIN!r} to {END!r}{ends}' + (', or rejected' if self.rejectable else '')


BEGIN, END = 'begin', 'end of the program'


class Broken(NamedTuple):
    """An internal error, an invalid module, a trap no program should cause, or no end."""
    text: str

    def __str__(self):
        return f'broken: {self.text}'


class Program(NamedTuple):
    """`files` maps names without `.tw` to texts, `entry` is the name of the one to run.

    `want` is `Ran(..)`, `Rejected()` or `Valid(..)`. With `None`, the program must do the same
    as the first one of the case, so the first one always needs a wanted outcome."""
    files: dict
    want: object = None
    entry: str = 'main'


def agrees(got, want):
    """Whether an outcome is the wanted one. The texts of compile errors may differ."""
    if isinstance(got, Broken) or isinstance(want, Broken):
        return False
    if isinstance(want, Rejected):
        return isinstance(got, Rejected)
    if isinstance(want, Valid):
        if isinstance(got, Rejected):
            return want.rejectable
        ended = got.error in want.errors if got.error else got.printed.endswith(f'{END}\n')
        return ended and got.printed.startswith(f'{BEGIN}\n')
    return got == want
