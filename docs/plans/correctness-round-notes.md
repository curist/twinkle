# Notes from the correctness round of December 2026

What the work in [live-bugs-and-awfy-patterns.md](live-bugs-and-awfy-patterns.md) changed for people who
write Twinkle, what was decided on the way, and what is left. Raw material for the next release notes.

## Programs that are errors now

Most of these were wrong or lost silently in 0.20.0.

- `Dict` keys and `Set` elements must be `Int`, `String` or `Byte`. `Bool` is excluded, as the spec says.
- Rebinding or updating an outer variable inside a function, closure or `defer`. The write was lost.
- Binding a `pub` value twice, also when the first binding is not `pub`.
- Importing a name that a module does not export, and `use b.{D}` where `b` only uses `D`.
- Calling a function without `pub` as a method from another module. Contract functions that the compiler
  calls itself (`eq`, `to_string`, ...) do not need `pub`.
- Two modules that give one type the same method, an own type named like an imported one, one name taken
  from two modules, and a value named like an imported module.
- Reading a top-level value before its binding.
- An empty top-level value such as `s := []` that a statement reads before anything tells its type.
- `return` and `break` end at the line break, so a value on the next line is not returned.
- A function declared `Never` that can finish.

## Results that changed

- A type's own `eq` decides `==` everywhere, also inside other values and in generic code. A container
  compared with itself is equal without visiting its parts. The order of comparing parts is not specified.
- `Int` wraps on overflow for `+`, `-`, `*` and unary `-`. `/` stops for zero and for the smallest `Int` by
  -1. Unary minus on a `Byte` gives an `Int`. `Float % Float` works, like `fmod`.
- An integer literal is a `Byte` if another part of the same expression is one, in any order. A later
  statement does not change it.
- An assignment evaluates its index once, and arguments are read before later arguments rebind them.
- Closures and `defer` at the top level capture values, not variables. `defer` runs at the end of its block.
- A string or vector that grows in the `else` of `if done { break }` has its new value in the rest of the
  round, also in a `return` there. It had the one from before the loop.
- `null` and `undefined` from the host are `.None` for `C?`. For a plain extern type they stop the call.
- A task keeps its turn until it waits. Loops that poll must call `Task.yield()`.
- Generated modules need the JS runtime of the same version.

## Changed after 0.22.0

- An export of a library can call host functions without `sync: true` in engines with JSPI. It ended in
  "trying to suspend without WebAssembly.promising". If such a function returns a Promise, the error names it.
- Tasks that an export of a library starts run after it has returned. They never ran. An export that would
  have to wait itself, as for a task that has not ended, gets an error that says so.
- Two modules may declare one host function with different types, and each converts values by its own.
  Both used the types of the last one, which ended in a `TypeError`.
- Tasks without a result that have ended, and closed channels, no longer take memory, and starting a task
  no longer gets slower with the number of ended ones.
- `time.sleep` works in the top-level code and the tasks of a library.
- `npm run build` works in a project from `twk build --web`. It failed on a top-level `await`. The built page
  works under any path, and there is `npm run preview`. Build again to get the new `main.mjs`.
- The editor offers quick fixes: add the missing arms of a `case`, and import an unknown function, value,
  type, variant or module from the project or the standard library. They fit the current text, or are not
  offered.
- Removing an unused name from `use @std.path.{..}`, in the editor or with `twk lint --fix`, wrote
  `use @std.std.path.{..}`. Removing a whole import no longer leaves an empty line.
- A `case` must take every value of nested patterns too. `case s { .None => 1, .Some(.Unit) => 2 }` on a
  `Shape?` was accepted and trapped, and so was a `case` on an `Int`, `String` or `Byte` without `_`.
  The error names what is missing, such as `.Some(.Circle(_))`, and the quick fix adds it.
- A `case` on a tuple needs no `_` arm if the others take all values, and a variant with a payload of
  type `Never` needs no arm.
- A `Float` literal inside of a pattern, as in `.Some(0.5)`, matched every number. It is an error now, as
  a `case` on a `Float` was already.
- "Remove unused import" in the editor removes only the name it says. If a `use` has several unused
  names, a second action removes all of them.
- Type errors name the types within others: `Shape?`, where they had `Named(21)?`.
- The editor can move a record or an enum with its methods to its own file, `geo/position.tw` for a
  `Position` in `geo.tw`. It does so only if the program has no new error then. If two types of a module
  want the same method name, the error says that this is the way.
- The help for a `case` without all arms no longer suggests `error(..)` where the file has another `error`.
- `for x in c`, `c[i]` and `c[i] = v` work on values of your own types, with the same methods that they need
  in a generic function: `len` and `at`, `iter`, `set_at`. They worked on a type parameter only. The error
  for another type names the methods that are missing. `c[i] = v` does not need the `append` of
  `IndexWrite`, so it works on a grid of fixed size.
- `c[a..b]` on a type whose `slice` has other parameters is a normal error, not an internal one.
- `c[i][j] = v` is an error if the `at` and the `set_at` of `c` have different types of elements.

## Changed after 0.21.1

- A very long function no longer turns off the optimizer for the whole program.
- Compile time no longer explodes with the number of loops in a function: 250 of them add about a second,
  where they took almost a minute.
- Passing a value of a recursive type to a function with a bound, as in `same(Tree.Node(Box.{ v: 1 }, []))`,
  ended in "compiler stack exhausted" if `Box<T>` had its own `eq` and the literal had no other type.
- A `to_string` or `compare` whose bounds lead back to the same type satisfies its contract, as `eq` did.
- `twk fmt` writes LF everywhere, also for a file with CRLF, where comments kept their `\r`. `twk lint --fix`
  keeps the line ends of the file.
- `twk fmt` takes the comment above an `extern` declaration along into the block that it merges it into.
- `twk fmt` needed two runs for an empty line before the only value of a closure or `case` arm.
- `xs =` with `.append(x)` on the next line is the same as on one line. It was an error, but `twk fmt` joined it.
- A `"..."` string cannot go on in the next line. After a `\` at the end of the line it silently did.
- The language server shows type errors a moment after an edit, and not only after a save. Colors, inlay
  hints, the outline and folding follow edits too. While the text cannot be checked, the server answers with
  the error `ContentModified`, so that an editor keeps what it shows.
- Completion after a dot knows code that was never saved or checked.
- Repairing an error in a module no longer checks the modules that import it again, unless it now looks
  different to them.
- Diagnostics could get lost until the next edit, because the timer for them ended a little early.
- An edit ends a check that is running, and the next check goes on with what that one has found. A request
  that the client cancels while it waits is not worked on.
- `(a, b) = expr` rebinds existing variables from a tuple, so also `(a, b) = (b, a)`.

## Changed after 0.21.0

- Prefix operators bind tighter than infix ones, as the spec says: `~a * b` is `(~a) * b`, and `try o * 2`
  is `(try o) * 2`. Both used to take in the `*`, `/` or `%` that follows. `twk fmt` wrote the
  parentheses of the old reading, so formatted code keeps its meaning.
- A function whose last step is a call to itself needs no stack for it, with or without `return`.
- The compiler needs far less stack, so typical programs compile in a browser worker, also in Safari.
- A generic function or type that leads back to itself with an ever larger type, as `f<T>` that calls
  `f<Vector<T>>`, is an error. The compiler never ended on it. A type is rejected where it is declared, a
  function only if the program uses it.
- Checking a file with many operators on types that are not known no longer takes twice as long with each
  one more, which could hang the editor.
- The tree-sitter grammar ends statements at the same line breaks as the compiler.

## Tools

- `twk check` finds every error without compiling the program. Warnings no longer stop a command.
- `twk fmt` keeps comments, escapes and `;`, and leaves a file alone if it cannot print it.
- `twk lint --fix` makes no change that alters a program. An import whose module does something when it
  is loaded is reported but not removed.
- One mistake gives fewer follow-on errors, and a misspelled member is named together with its module or type.
- `make fuzz` runs random programs with known results, `tools/edit_fuzz` random edits in the editor.

## Known limits

- Comparing two `Dict<Int, Vector<...>>` takes up to 1.7 times as long as in 0.20.0.
- Types from other modules appear as `Named(25)` or `ExternRef(25)` in some messages.
- Errors about a key type can point at the use inside a generic function instead of the call.
- A recursive function without a result annotation that is used at two types may need one.
- Stage0 still decides `Byte` literals by order: `if b == 65 { 66 } else { b }` is a type error in it, never
  a wrong value. Boot source does not need it, and the rule would need most of the boot checker's inference
  of open types in stage0.
- Stage0 does not accept a top-level name that is bound again with another type.

## Left to look into

- The JS runtime keeps the result of every ended task, and every channel that is not closed, because the
  program holds them only as numbers. If the compiler passed the `Task` struct itself to `task_create`, and
  `__task_run` stored the result in it, nothing would have to be kept for a task that has ended.
- The held tasks and "Noted for later" in the plan.
