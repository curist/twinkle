# Library check

Calls every function that `docs/API.md` lists, with extreme and random arguments, and compares
the results with a second implementation in Python: its own integers, strings, `hashlib`, `re`
and so on. The models are written from `docs/API.md` and `docs/spec.md`, not from the library,
so that a mistake is not made twice.

```bash
make library-check                                          # about half a minute, new seed each time
make library-check LIBRARY_CHECK_FLAGS="--cases 100"        # more cases for each function
python3 tools/library_check/run.py --only String.slice --seed 7
python3 tools/library_check/run.py --help
```

It uses the `target/twk` that exists, and is not part of `make test`. The seed is printed first;
the same seed gives the same cases.

The run fails when a result differs, and also when a function of `docs/API.md` has no model or
the other way round, so a new function cannot be forgotten.

| File | Contents |
|---|---|
| `models.py` | one entry for each function: a Twinkle expression, the types of its arguments, the model |
| `regexps.py` | random patterns, compared with `re` |
| `web.py` | `@std.json`, `@std.html` and `@std.http`, with a second parser of HTTP that has all bytes at once |
| `dates.py` | `@std.date`, `@std.time_of_day` and `@std.timestamp`, with `datetime`. As a program of its own it compares every day of the years 1 to 9999 |
| `outside.py` | files, standard streams, arguments and time, for which Python prepares a folder and looks at it afterwards |
| `values.py` | the types: random values, how to write one in Twinkle, how both sides print one |
| `run.py` | reads `docs/API.md`, writes the programs, runs them and compares |

Each case runs in a task, so a trap is a result like any other. A model says that the program
must stop with `need(condition)`.

What cannot be compared exactly: `Float` functions such as `sin` come from the host, and may
differ from Python in the last digits; `math.random` is only checked for its range; the stopwatch
only for going forward, and `timestamp.now()` for lying between two readings of the clock by Python; the `is_terminal` functions only without a terminal.

## Adding a function

Add an entry to `models.py`:

```python
F('String.repeat', 'a.repeat(b)', [Text, Count], Text, lambda s, n: s * n)
```

When a difference is a mistake in the model, correct the model from the documentation. When the
documentation does not say, it is the documentation that has to change.
