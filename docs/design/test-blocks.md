# Test blocks

**Status: agreed. The syntax and `twk test` on Wasm are built.** See "Steps".

## Why

`twk test` compiles all tests, also if `--filter` leaves out most of them. The names of tests only exist when the test
program runs, since it makes its suites itself. For our own tests, that means the whole compiler and every suite for a
change in one small module. The list of suites is also kept by hand, and nothing says so when one is missing.

## What it looks like

```tw fragment
fn digits(n: Int) Int { ... }

test "zero has one digit" {
  try assert.equal(digits(0), 1)
}
```

A block stands at the top level of a file, next to the code or in a file of its own. It sees all that the
file sees, also what is not `pub`.

## Settled

**No `.Ok` at the end.** A test block is no function, and has no result. It passes when its end is reached, or
with `return`. A `try` that meets an error ends it, and it has failed with that error. The value of the last expression
is dropped, as in a function that is declared `Void`. A `Result` cannot be dropped, there and anywhere else, so a
forgotten `try` in front of a check is a compile error.

**Each test runs on its own, and nothing is shared between two of them,** also not in one file. A test
starts as a new run of the program would: the values of all modules are made for it, so a `Cell` of a module is as new as if no other test had run.
Natively that is a process for each test, on Wasm an instance of the module.

**The code is compiled once.** All chosen tests and what they import become one program, and each test is a run of it. Nothing is
compiled again for a test. A test should not pay for a cold start either, see "Starting a test".

**In which order tests run is not said,** nor whether some run at the same time. A test may rely on neither. Natively `twk test` runs them on
all processors. On Wasm it can run one after the other.

The rest follows from that:

* **A crash ends only its own test,** with its message and stack trace. That is so for every way to end: a trap, a stack or memory that is
  full, and `proc.exit`. A test that ends the program before its own end has failed.
* **The report has the order of the source,** whichever test ends first.
* **What a test prints is known to be its own.**

**`test` stays a name.** Only `test` with a string and a block behind it, at the top level, starts a test. Functions and variables
can still be called that.

## How to write a good test

This belongs into the guide for users as well. No test can see the values of another one. What is outside of the program is still the
same for all: files, ports, other programs.

* **It has its own files,** in a folder from `fs.make_temp_dir()`, and never a fixed path.
* **It lets the system choose a port,** and asks which one it got.
* **It does not wait for time to pass,** and has no opinion on how fast the machine is. It waits for what has to happen.

## How it works

**Which tests run.** Words after `twk test` are paths of files or folders. Choosing by a part of a name needs a flag, `--file` for files and
`--filter` for tests:

```
twk test                             all tests of the project
twk test boot/lib/parser.tw          only those in this file
twk test boot/lib                    only those in this folder
twk test --file parser               only files whose path contains the text
twk test --file parser --filter span only the tests in them whose name contains the text
```

All of it is known before anything is compiled. Files that are not chosen or imported are not even checked, and tests that are
left out are not compiled. All files of the project are searched, whether another one imports them or not. The last
line always says how many tests ran and how many were left out. No test at all is an error, and so is a path that is not there.

A path to a file without blocks runs that file as a test program, as before. A file cannot be both, see "Files that are programs".

**Starting a test.** A program makes the values of its modules when it starts. With all suites of the compiler that takes about 20 ms
natively, and a program with one line starts in 4 ms. So the test program makes them once, and then splits (`fork`) for each
test. The new process sees all that is there without making or copying it, and what it changes is only its own. This has to happen before the program has
other threads. A split takes about 0.4 ms on macOS, however much memory is in use. On Wasm there is no such thing: each test is a new
instance of the compiled module and makes the values again, one test after the other. To be measured: how much memory is copied when a collection marks objects.

**Temporary files.** `twk test` makes a folder for its run, tells the tests with `TMPDIR` that temporary files go there, and
removes it at the end. So nothing stays behind, also if a test crashes and its `defer` does not run. This is not built yet: it needs the
functions for temporary files in `@std.fs`, which come from another branch.

**Imports and helpers for tests.** No syntax of its own. An import that only test blocks use is not loaded in a
build without tests, and does not count as unused. The same goes for private functions, types and values, and for what only these
use in turn. Otherwise a helper that parses a program would load the parser into every program with that module. One place decides
it for all commands, `used_only_by` in `boot/compiler/test_blocks.tw`. Two others have copies that keep more in doubt, because they run where there is no
compiler: stage0 (`src/syntax/test_blocks.rs`) and the script that makes the first files of a build (`tools/without_tests.py`).

**Files that are programs.** A test block is an error in a file that runs statements of its own, such as `println(...)`,
because testing it would run the program. Values of the module, `limit := 10`, are fine. What is worth a test goes into another file,
which the program imports.

**Without tests.** `twk build` and `twk run` leave the blocks out. `twk check`, the linter and the editor look at them, so a broken
test is noticed at once.

**Many cases.** A loop in a test. The message of `assert` has to say which case it was. `@std.testing` stays for tests that are
made while the program runs, for example one for each file in a folder.

**What there is now.** Suites go on working, and `[test].entries` too. They can be moved bit by bit.

**Projects inside of a project.** A folder with a `twinkle.toml` of its own is another project, and `twk test` of the outer one does not look
into it. It does if `[test].entries` names the folder: an entry can be a file, which is a test program, or a folder, which stands for all
files with test blocks in it. It is searched like a folder after `twk test`. Whatever is reached twice runs once, `--file` and
`--filter` choose from it, and an entry that does not exist is an error. The other commands that take the entries of a project, `fmt`, `lint`, `check --all` and
the editor, take the files with test blocks in place of the folder. `build` and `run` do not look at `[test]`.

**Errors of `try`.** Any error that can be written in a string as `"${e}"`, and each `try` in a test can have another type. Nobody handles this error, it is
only shown, so its type does not matter. An error that has no text is reported by the compiler, with the advice to give it a
`to_string`. A `try` that meets `.None` fails as well. The report shows the place of the `try`.
In the top-level statements of a program `try` works in the same way, except that `.None` is a compile error there: who reads the report of a test has
the source and sees at the line what was missing, and who runs a program does not.

**Output.** What a test prints is shown if it fails, below its name. `--verbose` shows it for all.

**Names.** Two tests in one file cannot have the same name, which is an error of the compiler. In different files they can, since the report names the file.

**Tests that do not end.** There is no time limit. If all tasks of a test wait for each other, it fails with the message that says so. If
somebody interrupts `twk test`, it names the tests that were running.

**One report.** Blocks are listed by file and suites by their name, with one last line for both.

**Imports with an effect.** An import that only tests use is not loaded without them, also if its module runs statements. The linter
reports that case, because a program could rely on such a statement.

**Stage0** reads over the blocks, and drops imports that only they use. Then every file of the compiler can have some.

**Not now:** tests as examples in the documentation of a function, and tests on several cores on Wasm.

## Steps

1. **Done.** The syntax, in the parser, formatter, checker, linter, editor and both grammars. Stage0 reads over it. Builds leave the blocks and their imports out
2. **Done, but for the folder for temporary files.** `twk test` finds the files, chooses before compiling, and runs each test in an instance of its own on Wasm.
   The instances are in a process beside `twk`, see [the host interface](../internals/host-abi.md#tests)
3. Native `twk test`, with a split for each test and as many at the same time as there are processors. Needs the scheduler
4. A chapter in the guide on how to write a good test. Move the suites of the compiler whose tests belong to one file

## Others

| | How tests are written | Worth knowing |
|---|---|---|
| [Zig](https://ziglang.org/documentation/0.16.0/) | `test "name" { }`, with a fixed type: nothing or an error | The filter works before the build. By [reports](https://ziggit.dev/t/proper-way-of-running-tests-in-all-files-in-a-project-using-refalldecls-this/8527), tests in files that nothing refers to are left out without a word |
| [MoonBit](https://docs.moonbitlang.com/en/latest/language/tests.html) | `test "name" { }`, the same | Imports for tests are a list of their own in the package. Files `_test.mbt` see only what is public |
| [Rust](https://doc.rust-lang.org/book/ch11-03-test-organization.html) | `#[test]` functions in a module for tests, which has the imports as well | The filter works when the tests run. The book advises to keep `main` small and the logic elsewhere |
| [D](https://dlang.org/spec/unittest.html) | `unittest { }` | Without tests, a compiler need not even check the blocks |
| [Roc](https://www.roc-lang.org/tutorial) | `expect` with a condition, at the top level | A tested file needs no `main` |
| [Deno](https://docs.deno.com/runtime/fundamentals/testing/) | Calls of `Deno.test` | `test.each` makes one test for each case of a table |
