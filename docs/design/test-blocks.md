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

**All cases of a table in one run** (author, December 31, 2026). An `assert` that fails ends the test, so a loop over a table shows the first wrong
case and hides the others. In Go, `t.Errorf` notes a mistake and goes on, and `t.Run` makes a named test of each case while the tests run.
In Rust and MoonBit a wrong assertion ends the test, like here. For Rust, the library `rstest` makes a numbered test of each case when
the code is compiled. Noting mistakes and going on needs a state that every `assert` writes to, and named tests that appear while the tests run break our rule that
all names are known before anything is compiled. So the small way is one more function in `@std.testing.assert`, and nothing new in the language:

```tw fragment
test "the length of a string" {
  try assert.cases([("", 0), ("a", 1), ("bcd", 3)], String.len)
}

test "accesses in straight code" {
  try assert.each(cases, fn(c) {
    found := try accesses(c.source)
    assert.equal(found, c.expected)
  })
}
```

- `cases<A: Stringify, B: Eq + Stringify>(rows: Vector<(A, B)>, f: fn(A) B)` calls `f` with each input and compares. `B` can be an `Option` or a `Result`, so errors stand in the same table. Several arguments go in as a tuple.
- `each<T: Stringify>(cases: Vector<T>, check: fn(T) Result<Void, String>)` is for all other checks. `try` in `check` only leaves that case.

If some cases fail, the error names each of them with what was wrong, for example `2 of 14 cases failed`, and then `swap: expected 4, got 3`. The name of a case is its text, so a
record says its name with a `to_string`. What they do not do: `--filter` chooses the whole test and not a case, a crash ends the test with all its cases, and the report has the line of
`cases` or `each` and not that of the case. Cases that need one of these are tests of their own.

**`assert.fail` where a value is expected** (author, December 31, 2026). A test has no result, so `return .Err("...")` is not possible in it, and
`assert.fail` gave a `Result<Void, String>`. In `buf := case r { .Ok(b) => b, .Err(e) => try assert.fail(e) }` that was a type mismatch, and only `error(...)` was
left, which ends the test with a crash. With `pub fn fail<T>(msg: String) Result<T, String>` it fits everywhere, and what was written before stays right.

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

## Tests as a unit of their own

**Status: a design, nothing of it is built.**

The tests of `parser.tw` may import a helper that imports `parser.tw`. A build does not see this, but `twk test`, `twk check` and the
editor find an import cycle, and a cycle in which a module has values like `limit := 10` is an error. So the tests would change what the code next to them may do.
Therefore the front end checks a file with tests in two parts:

* **The code** is what a build sees of the file, just as `with_tests` leaves it.
* **The tests** are the blocks, and the declarations and imports that only they use.

Each part is a unit. That of the tests comes after the code of its file and after what it imports. Nothing can import it, so it is never in a cycle, and its
values are made after those of the code. A cycle in the code is found and reported as today. One that goes through the tests is none.

**What the tests see.** All that the code of the file sees, under the same names: its declarations, private ones too, and its imports. Then their own
imports and declarations. They have the rights of the module: they can look into its opaque types, and a helper with
such a type in front can be called with a dot. What the file must not have twice, neither can the two parts together: a name, or a method of a type.
The code cannot use anything of the tests, since what it uses belongs to the code by definition.
For that the check of the code hands out a second list beside its interface: all types, functions and values of the file, also those that nothing public leads
to, and the names that its imports have in it. Only the unit of its tests may ask for it, and it takes this list before the interfaces of its imports. Otherwise a helper that
imports `parser.tw` would bring the public list of the same module, and hide the private names.

What the tests add to a type of the code, such as a `to_string`, is not known to helpers in other modules. Nobody imports the unit, and it hands out nothing.

**Its name.** In the compiler it is the path of the file with `#tests` behind it, which no import can write. No message shows that. Both parts have the same file, so
places, stack traces and the report of `twk test` say `parser.tw`, and a type `Case` is called `Case`. Today the path of a module says two things: whose
a function is, and what may be used there. For the tests these are two paths, `parser.tw#tests` and `parser.tw`.

**What is kept between two checks.** The result of each part on its own.

| What changed | Code | Tests | Modules that import the file |
|---|---|---|---|
| a block or a helper for tests | see below | again | kept |
| the body of a function | again | kept if signatures and needs are the same | kept |
| the signature of a private function | again | again | kept |
| the signature of a `pub` function | again | again | again |
| what the tests import | kept | again | kept |

The key of the tests is made of their own text with its places, the fingerprint of the second list, and those of the interfaces that they import. The key of the code is made of
its own text with its places. So it stays the same while one types in a block that stands below the code, but not if code stands behind the block and moves. A
kept result belongs to the syntax tree that it was made with, since types are looked up by the ids in that tree. So the tree of the code has to be kept with it, instead of the one that the new text gives. As a first step the code
can be checked again with every edit of the file, as now. What imports the file is kept either way.

**The editor.** A question about a place goes to the part that has it. For the whole file (symbols, colors, references, renaming) both answers are put
together. While one types in a block, the code stays checked and only the block has errors. While the code has an error, its tests are not checked, like any other module that
imports it. Then their errors are not shown until the code is right, and hover and completion in a block use the last check, as in other files today. **This is a change:**
today the errors of both appear at once. The other way would be to check the tests as soon as all names and signatures of the code are
right. It shows more, but such a check could not know the needs of functions with errors in them, and no other importer works that way. I propose the first.

**Order of errors.** That of the units, as today: first the code, then what its tests import, then the tests. So an error in a helper module stands before those in the tests that use it.
What is unused is decided in each part, and what only tests use is not unused.

**Commands.** `twk check`, the linter and the editor have both parts. Builds never make the second one. `twk test` makes it for the files with chosen tests, and its entry imports these
parts instead of the files. The compiler links it like any other module.

**What changes:**

| | |
|---|---|
| `test_blocks.tw` | `with_tests` gives two parts instead of one module |
| `query/files.tw` | A file is read once and gives one or two `ModuleInput`, with a plan of imports and a hash for each |
| `query/analyze.tw` | Units for the tests, after the code. Their diagnostics belong to the file. The search for a second owner of a method (`other_method_owner`) takes both parts as one module |
| `query/unit.tw`, `query/unit_check.tw` | The unit of the tests starts from the second list. The key as above. Nothing twice in both parts |
| `query/interface.tw`, `query/fingerprint.tw` | The second list with a fingerprint of its own |
| `resolver.tw` | The path that rights come from, beside that of the module: opaque types, private declarations, and which functions are methods of a type (`detect_inherent_methods`) |
| `query/cache.tw`, `query/check_again.tw` | Both results under one file. `last_checked`, `docs` and `uses` put them together |
| `query/occurrence_build.tw` and what asks for a place | Both parts of a file |
| `module_compiler.tw`, `test_program.tw` | The entry of `twk test` imports the parts with tests. Private functions of the code can be linked from there |

Stage0 needs nothing, as it drops the tests before anything else. A seed does (`tools/seed.pin`): one from before the rule for helpers sees the cycle through
them, so a new one comes before the first such file.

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
