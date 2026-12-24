# Random programs

Generators of small Twinkle programs whose outcome is known without the compiler: what they
print, how they end, or that they must be rejected. `run.py` compiles and runs them and
compares. Nothing looks at generated code, so the checks stay valid when the compiler does the
same thing in another way.

```bash
make fuzz                                              # a minute, new seeds each time
make fuzz FUZZ_FLAGS="--seconds 600"                   # longer
python3 tools/program_fuzz/run.py values order --seconds 120
python3 tools/program_fuzz/run.py --help
```

`make fuzz` uses the `target/twk` that exists. It is not part of `make test`.

| Generator | Covers | What the outcome is compared with |
|---|---|---|
| `values` | updates of vectors, records and dicts that share parts under several names, through helpers, loops and branches | a model with values that cannot change |
| `closures` | captured variables, variables of the top level read by functions, `defer` | the same |
| `order` | operands, arguments and update targets that change the variables beside them, or wait while another task does | the same |
| `exits` | `return`, `break`, `continue` and `error` in the place of a value, code that nothing reaches | the same |
| `inference` | operators on values whose type is told later; functions without a result annotation, used at several types | the program with annotations; a known output |
| `modules` | functions without annotations spread over an import cycle; names that several modules or the prelude have, variables named like a module | the same functions in one module; the name rules of the specification |
| `equality` | `==`, `!=` and `eq` on nested types with an own `eq`, NaN, cells and shared parts | a model of the types |
| `tasks` | tasks, channels, failures and deadlocks | a model of the scheduler |

## A failure

The runner prints the generator, the seed and the first difference, and keeps the program in
`target/program_fuzz/GENERATOR/SEED/N/`, with the whole outcome in `failure.txt`. `N` counts
the forms of one program. The exit code is 1 if anything failed.

A seed always gives the same programs, until a generator is changed:

```bash
python3 tools/program_fuzz/run.py closures --seed 1234 --count 1
python3 tools/program_fuzz/run.py closures --seed 1234 --write        # only write the program
python3 tools/program_fuzz/run.py closures --seed 1234 --count 1 --compiler /path/to/an/older/twk
```

To reduce a program, delete statements as long as the difference stays. When the bug is fixed,
add the small program to the test suite.

An internal error, an invalid module, a trap that the program does not ask for and a program
that does not end in `--limit` seconds are failures whatever is expected. A program that is
rejected fails too, unless the generator expects that. So a generator must stay away from
programs that the specification allows the compiler to reject.

## Adding a generator

A generator is a module with a function `generate(seed)` that returns a list of `Program`
(`case.py`): the files, and the wanted `Ran(printed, error)` or `Rejected()`. A program without
a wanted outcome must do the same as the first one of the list. Add its name to `GENERATORS`
in `run.py`. All randomness must come from `random.Random(seed)`, and nothing may depend on the
order of a `set`.

`language.py` generates statements and expressions together with their meaning. `values`,
`closures`, `order` and `exits` only choose how often each form occurs and add a few. A new form
is a method that returns the text and a Python function that does the same.

A generator is worth keeping if it finds a bug that is known. Run it with a compiler from
before the fix, or take the fix out.
