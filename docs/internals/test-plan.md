# Test Plan

Testing methodology for the Twinkle compiler, covering the language, the compiler
pipeline, the runtimes and the release tooling.

---

## Philosophy

1. **Test across the full stack.** Syntax, checking, IR, code generation and
   execution; no single-layer tests are sufficient.
2. **Tests are written in Twinkle.** New tests are `test` blocks, or suites where
   they need a runner of their own. Python is only for what a Twinkle program
   cannot do from inside.
3. **The boot compiler is the compiler.** Its checks and the fixed point of
   every seed build are the way the compiler is verified.
4. **Tests must be hermetic** — no randomness, no time, no nondeterministic
   ordering, no external state beyond a temporary folder that is removed.

---

## Where Tests Live

```text
src/tests/
  main.tw                    # runs the suites
  every_suite.tw             # checks that main.tw lists every suite
  suites/                    # suites that need a runner of their own
  fixtures/language/         # programs whose output is in expected_output.txt
  fixtures/updates/          # whether a value is shared or updated in place
  fixtures/parser_errors/    # parse errors and their messages
  fixtures/accepted_and_refused.txt
  fixtures/expected_output.txt
  fixtures/first_mistakes.txt
  programs/                  # compiler and language tests
  helpers/                   # shared test utilities
  compiler/, library/, collector/, ...
```

Test blocks live next to the code or in files under `src/tests`; `twk test`
finds them by itself. Language programs that print something are compared with
`fixtures/expected_output.txt`. Programs that check the compiler's actions use
the helpers in `src/tests/helpers`.

---

## Running Tests

```bash
make test TEST=list                # show the parts
make test TEST=boot                # the boot compiler tests
make test TEST=without-boot        # the remaining default checks
make test TEST="lint docs"         # lint and documentation examples
make test TEST=seed                # how builds start, with stand-ins
make test TEST=npm                 # JavaScript runtime, CLI and package
make test TEST=native              # native programs through C, compared with Wasm
```

CI runs `boot` and `without-boot` alongside each other. For the native program
comparisons, core CI uses `--core-programs` to build the reference with
`target/twk` and execute it on V8. This avoids starting the Wasm compiler for
each fixture. Full runs and Nightly also use V8 for compilation. Both paths
compare output, error messages and exit status.

The linked list in `concat_and_text.tw` and the directory tree in
`temporary_files.tw` make repeated heap walks expensive. Their
`// core collect every N` lines space out forced collections in core CI.
Both still run with heap checks and with moving objects. Full runs use the
original collection intervals.

To reproduce the optimized program comparisons on either processor, run

```bash
make test TEST=native NATIVE_TEST_FLAGS="programs --core-programs --program-builds O2"
```

For a change, run the targeted `target/twk test` path or filter first:

```bash
target/twk test src/lib/text
target/twk test --filter span
TWK_TEST_FILTER="module loader" target/twk run src/tests/main.tw
```

`make iterate` builds a candidate compiler, lints `src/main.tw` and runs the
fast test set with it before promoting the candidate to `target/twk`.

---

## Adding New Tests

New behavior gets tests in the layer where it can fail: parsing and checking in
compiler tests, language behavior in fixtures or `test` blocks, and runtime
behavior in the JavaScript and native checks where that is what is being tested.
A new diagnostic message belongs in `src/tests/fixtures/first_mistakes.txt`, and
a new parser error in `src/tests/fixtures/parser_errors/`.

Every seed build verifies that the compiler reproduces itself as Wasm and as a
native program, so self-hosting compatibility is checked on every build. The
seed tests cover how a build starts, how the package is kept and how a damaged
or unknown seed is reported.
