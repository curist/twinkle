# Test blocks

**Status: first draft.** Only what is under "Settled" is decided. The rest is a proposal to go on from, and nothing is built.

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
is dropped, as in a function that is declared `Void`.

## Proposal

**Which tests run.** The words after `twk test` choose files, and `--filter` chooses tests by name:

```
twk test                       all tests
twk test parser                only files whose path matches, and what they import
twk test parser --filter span  only the tests in them whose name matches
```

Both are known before anything is compiled. Files that are not chosen or imported are not even checked, and tests that are
left out are not compiled. All files of the project are searched, whether another one imports them or not. The last
line always says how many tests ran and how many were left out. No test at all is an error.

**Imports for tests.** No syntax of its own. An import that only test blocks use is not loaded in a
build without tests, and does not count as unused.

**Files that are programs.** A test block is an error in a file that runs statements of its own, such as `println(...)`,
because testing it would run the program. Values of the module, `limit := 10`, are fine. What is worth a test goes into another file,
which the program imports.

**Without tests.** `twk build` and `twk run` leave the blocks out. `twk check`, the linter and the editor look at them, so a broken
test is noticed at once.

**Many cases.** A loop in a test. The message of `assert` has to say which case it was. `@std.testing` stays for tests that are
made while the program runs, for example one for each file in a folder.

**What there is now.** Suites go on working, and `[test].entries` too. They can be moved bit by bit.

## Open

* Is `test` a word that can still be a name elsewhere, like `opaque`?
* The error of a `try` in a test: only a `String`, as in `@std.testing`, or all that can become one?
* An import can bring in a module that does something when it is loaded. Is it a surprise that this does not happen without
  tests?
* Does a trap end only its test, so that the others still run? With tasks it could.
* Can tests run at the same time? They may share a `Cell` of the module, files or ports.
* May two tests in a file have the same name?
* Can a test be an example in the documentation of a function, as in Zig, D and MoonBit?
* How do blocks and suites appear together in one report?
* Stage0 only has to skip the blocks. Which files of the compiler can have some before that?

## Others

| | How tests are written | Worth knowing |
|---|---|---|
| [Zig](https://ziglang.org/documentation/0.16.0/) | `test "name" { }`, with a fixed type: nothing or an error | The filter works before the build. By [reports](https://ziggit.dev/t/proper-way-of-running-tests-in-all-files-in-a-project-using-refalldecls-this/8527), tests in files that nothing refers to are left out without a word |
| [MoonBit](https://docs.moonbitlang.com/en/latest/language/tests.html) | `test "name" { }`, the same | Imports for tests are a list of their own in the package. Files `_test.mbt` see only what is public |
| [Rust](https://doc.rust-lang.org/book/ch11-03-test-organization.html) | `#[test]` functions in a module for tests, which has the imports as well | The filter works when the tests run. The book advises to keep `main` small and the logic elsewhere |
| [D](https://dlang.org/spec/unittest.html) | `unittest { }` | Without tests, a compiler need not even check the blocks |
| [Roc](https://www.roc-lang.org/tutorial) | `expect` with a condition, at the top level | A tested file needs no `main` |
| [Deno](https://docs.deno.com/runtime/fundamentals/testing/) | Calls of `Deno.test` | `test.each` makes one test for each case of a table |
