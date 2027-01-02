# Projects and tests

`fmt`, `lint`, `check`, `build`, `run`, and `test` also work without a file
argument. In that **project mode** they discover the nearest `twinkle.toml`
(walking up from the current directory) and operate on its configured entries:

```toml
# twinkle.toml
[project]
name = "demo"
entries = ["cmd/server.tw"]   # buildable/runnable program roots

[test]
entries = ["tests/main.tw"]   # executable test programs, and folders with test blocks
```

```bash
twk fmt          # format every project-local module reachable from the entries
twk lint         # lint the same set (twk lint --fix applies safe rewrites)
twk check        # type-check the project entries (--all also checks test entries)
twk build        # native CLI on Linux x86-64/arm64 and macOS arm64 writes target/native/<name>
twk build --wasm # build the entries to target/<name>.wasm
twk run          # run the single project entry
twk test         # run the test blocks of the project and its test entries
```

A directory inside a project can have a `twinkle.toml` of its own, so that imports
below it resolve from there. If that file lists no entries, the commands and the
language server use the entries that a `twinkle.toml` further up lists for files of
that inner project.

A target name is derived from each entry file stem (`cmd/server.tw` → `server`,
`cmd/server/main.tw` → `main`). With more than one project entry, `build` needs
`--all` or `--target <name>`, and `run` needs `--target <name>`:

```bash
twk build --all              # build every project entry
twk build --target server    # build one entry
twk run --target server      # run one entry
```

Passing explicit file paths always overrides project mode and operates only on
those files, exactly as before.

## Tests

`twk test` runs [test blocks](spec.md#83-test-blocks), which stand in any file next to the code, and
test programs, such as those in `[test].entries`:

```bash
twk test                      # all test blocks of the project, and its test entries
twk test src/parser           # those in a folder; a path has to exist
twk test src/parser/number.tw # one file: its blocks, or if it has none, the program that it is
twk test --file parser        # only files whose path in the project contains the text
twk test --filter span        # only tests whose name contains the text
```

All of these go together, and nothing that is left out is compiled. Hidden folders, `node_modules`, `target` and
folders with a `twinkle.toml` of their own are not searched. A folder in `[test].entries` stands for all files with test blocks in it,
by the same rule. It can be one with a `twinkle.toml` of its own, which is then searched like the rest: `entries = ["tests/main.tw", "plugin"]`.
For `fmt`, `lint`, `check --all` and the editor, these files are entries like others. An entry that does not exist is an error. Each test block runs in a new instance of
the program, so a crash, a full memory or `proc.exit` in one is only a failure of that one. Do not count on any order between them, nor on
values of modules that see what a test has written to a file: the native `twk` makes these values once, before the first test, and then runs as many tests at a time as there are processors. What a test block prints is
shown if it fails, and with `--verbose` always. It is an error if no test is chosen.

`--filter` and `--verbose` are the same as the environment variables `TWK_TEST_FILTER` and
`TWK_TEST_REPORT=verbose`. Tests have no input.

A test block that does not end is stopped and has failed: after 10 s of work of its process, or after 60 s by the clock if it mostly waits. The native `twk` then shows each of its tasks, what it waits
for and where it is, and does the same for the tests that are running when you press Ctrl-C. These limits cannot be changed, and programs with suites have none.

After the failures and before the last line stand the tests that took much of the time, if there are any:

```text
Took long:
  6.2 s  15%  parser::random programs
  4.0 s  10%  src/net.tw: test "reconnects" (worked 30 ms)
```

These are the tests that took at least 5 percent of the run and at least 100 ms, so there are mostly none and never more than 20 of them. It only informs. The whole is the sum over all tests of all blocks and programs, which is more than the clock shows when several run at the same
time. Starting a program and compiling are not in it. `worked` is there for a test block that took more than four times as long as its process used a processor: it waited, for
something outside, for a time to pass, or for other programs on a busy machine. The native `twk` counts the programs that a test starts and waits for as its
own work, and the one from npm does not. In a program with suites nobody knows this for each test. Such a program has a line for itself if
all of it waited, such as `tests/main.tw, all of it (worked 1.2 s)`. A suite runs one test after the other, so a test's time is its own, also if it starts tasks. Only what an
earlier test has left running can make it longer. `.without_times()` takes a suite out, for tests that only wait for work that goes on beside them.

In suites, `TWK_TEST_REPORT=costs` tells more: the suites and the tests that took longest, up to 30 of each, also if none stands out.

A test program that ends with `proc.exit(0)` counts as failed, also if all went well, and `twk test` shows where the
call is: such a call skips the tests that are left. When all tests are done, let the program run to its end instead, as
`testing.run_all` does. Other codes end it as a failure. This is only about the test program itself, not about programs that it starts.
