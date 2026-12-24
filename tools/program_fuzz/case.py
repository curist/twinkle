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


class Broken(NamedTuple):
    """An internal error, an invalid module, a trap no program should cause, or no end."""
    text: str

    def __str__(self):
        return f'broken: {self.text}'


class Program(NamedTuple):
    """`files` maps names without `.tw` to texts, `entry` is the name of the one to run.

    `want` is `Ran(..)` or `Rejected()`. With `None`, the program must do the same as the
    first one of the case."""
    files: dict
    want: object = None
    entry: str = 'main'


def agrees(got, want):
    """Whether an outcome is the wanted one. The texts of compile errors may differ."""
    if isinstance(got, Broken) or isinstance(want, Broken):
        return False
    if isinstance(want, Rejected):
        return isinstance(got, Rejected)
    return got == want
