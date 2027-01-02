# Boot Compiler Tests

Two kinds of tests exist while the older one is ported to the newer:

- **Test blocks**, `test "name" { ... }`, next to the code or in files of their own below `src/tests`. `twk test` finds
  them by itself. New tests are written this way (`docs/API.md`, `docs/design/test-blocks.md`).
- **Suites** in `src/tests/suites`, which `main.tw` lists. `every_suite.tw` fails if one is missing there.
  The suites in `in_any_order.tw` stay suites: `tools/checks/native/shared_check.py` builds them with options of its own.

## Running Tests

```bash
make test TEST=boot                          # both kinds
target/twk test src/tests/main.tw      # only the suites
target/twk test src/lib/text           # the test blocks of a folder or file
```

The default reporter is compact: passing tests print `.`, failing tests print `x`,
and failures are listed at the end, with the tests that took much of the time. Set `TWK_TEST_REPORT=verbose` to restore the
per-suite, per-test output, or `TWK_TEST_REPORT=costs` to see 30 suites and tests that took longest. The times are
those of the clock, so compare them only within one run, and with nothing else going on.

## Filtering

`twk test --filter TEXT` chooses test blocks by name. For suites, `TWK_TEST_FILTER` is matched with the names of
suites and tests:

```bash
target/twk test --filter "smaller argument"
TWK_TEST_FILTER="module loader" target/twk run src/tests/main.tw
```

## Structure

The harness itself lives in the standard library: `@std.testing` (Suite, Test,
`run_all`) and `@std.testing.assert` (assertion helpers). The boot suites import
them aliased as `runner`/`assert`.

A test that needs files uses `fs.make_temp_dir()` and removes the folder with a `defer`, or takes a path from
`helpers/own_folder.tw`, a folder that all tests of a run share. A program with tests of the second kind
starts them with `own_folder.run_all`, which removes that folder at the end.

```
src/tests/
  main.tw              # runs all suites
  every_suite.tw       # checks that main.tw does
  helpers/             # shared test utilities
  suites/              # one file per test suite
    parser_suite.tw
    checker_suite.tw
    module_loader_suite.tw
    ...
```
