# LSP Code Actions Plan

## Goal

Add practical quick-fix code actions to `twk lsp` that reduce manual editing
for common diagnostics and patterns.

---

## Current Baseline

Done:

* Remove an unused import, or all unused names of its `use`.
* A1: add the missing arms of a `case`.
* A2: import an unknown name.
* Write out the variants that a `_` stands for.
* Move a type to its own file.

How it works:

* The analysis attaches edits that need no search to the diagnostic, as `data.fixes`
  (`analyze.fixes_to_json`). Edits for imports need one, so they are made on request, from the kind of
  the diagnostic.
* The server keeps what it published last for each file, with the text it is about. An action comes from
  that, not from the `data` that the client sends back, which can be about an older text. While a check
  is pending there are no actions. Checks run shortly after an edit, and editors ask again when they get
  new diagnostics.
* The request's range and `context.only` count. A diagnostic that the client names in its context counts
  too, because some editors ask for a whole line with a range that is only the cursor.
* An action is `isPreferred` if its diagnostic has no other.
* An action that needs the whole program for its edit is listed without it. The client asks for the edit
  with `codeAction/resolve` once the user has chosen it. A client that cannot do so gets it at once.

---

## Scope

In scope and left:

* A3: Add type annotations to function signature
* A4: Add type annotations to top-level function declarations
* A5: Remove redundant type annotations from closures
* Rewrites of `twk lint --fix` in the editor

Out of scope:

* Extract variable / extract function refactorings
* Other refactorings across files (move or rename a module, change a signature)

---

## Milestones

### A1 — Add Missing Case Arms (done)

`boot/lib/source/missing_arms.tw` has the arms, also for the help that the CLI prints. They follow the
other arms in the order of the declaration, qualified as those are, and laid out as `twk fmt` does it. A
`case` on one line is broken into lines, except inside of a `\\` string.

The patterns come from `boot/compiler/case_coverage.tw`, so they nest: `.Some(.Circle(_))`, or
`(.None, _)` for a tuple. A payload that is a record gets a name from its type, as in `.Moved(position)`. It is `_`
for any other type, and if two payloads would get the same name.

Not offered: if more is missing than the checker lists, and for arms that give a value where the file has
its own `error`, as nothing else fits every type.

### Write Out the Variants (done)

On a `_` in an arm of a `case`, or on a variable there that nothing uses, "write out the variants" puts those in its place that
come to it: `.Push(_) | .Add | .Call(_)`. They are qualified as in the other arms. The kind is `refactor.rewrite`.
`boot/compiler/catch_alls.tw` knows what comes to a pattern, and `boot/compiler/query/write_out.tw` makes the edit: the file
as `twk fmt` writes it, and of that the lines that are not the same.

Not offered:

* for numbers, strings and `Bool`;
* for a `_` in a tuple, or beside other payloads: that would take an arm for each combination;
* for `.Some(_)` if no other arm looks into the payload, as nothing was chosen there;
* if nothing comes to the `_`.

### Without an Editor (done)

`twk fix FILE:LINE` makes the change that an editor offers on this line: the fixes of the diagnostics that start there, and the
variants of a `_`. If there are several it lists them, and `FILE:LINE:COLUMN` chooses. An import for an unknown name
and moving a type are not among them yet: the first is a choice most times, and the second has more than one file.

### `|` Between Conditions (done)

`a | b` with conditions is an error, and the fix writes `or`, and `and` for `&`. There is none for `^`, since `!=` groups in another way.

### A2 — Import for an Unknown Name (done)

`boot/compiler/query/import_fixes.tw` finds the modules, `import_edit.tw` makes the edit. Known are the
modules of the last check. The library, and a limited number of files of the project that no program
uses, are read on request, and parsed if they have the name.

* A bare name gives `use m.{name}`, `m.name` gives `use m`, `.Circle` gives `use m.{Shape}` and
  `Shape.Circle`, or only the latter if the file can name the type.
* An import of the same module is extended. Otherwise a line goes where the formatter keeps it.
* `use .sibling` or the full path: as the file does it, otherwise as most of the project does.
* The order: modules that the file imports, then the project before the library, then by how many import them, then the same
  folder.

Not offered: functions of `extern` blocks, private names, names that the file has already, targets of an
assignment, and internal modules of the library.

### Move a Type to Its Own File (done)

"Move `Position` to its own file" makes `geo/position.tw` out of a part of `geo.tw`, as
[module.md](../design/module.md) has it. The kind is `refactor.move`. It is there with the cursor on the
name where a record or an enum is declared, and on a function whose name another type of the module has
for a method. There it is for both types. If one of them can move, the other is not shown as disabled. The
help of that error says the same.

* `boot/compiler/query/move_type/plan.tw` decides what moves, from the syntax of the file: the type, the
  functions with it as first parameter, and private functions, types and plain values that only these
  use. `names_used.tw` tells which names an item uses. The list of actions takes no more than this.
  A private type stays if it has a method with the name of a moved one. The new file imports it then, and
  it becomes `pub`. If the files cannot import each other, the reason says which type to move first.
* `move_type/texts.tw` writes both files as `twk fmt` does. The old file keeps a public type as an alias,
  and its public methods as values (`pub whole_line := position.whole_line`), so other files need no
  change.
* `move_type.tw` checks the program with both files in place, as a rename does (`edit_check.tw`). With a
  new error in any file there is no edit. The check also tells which private methods other code calls with
  a dot. These become `pub`.
* `boot/lib/lsp/move_type.tw` has the requests. The client must allow `documentChanges` that create a
  file. If it can show why an action is not possible, it gets the reason.

Not offered:

* if the file exists, or its name would be a keyword;
* if code that stays uses a private item that the moved code uses too;
* if a public method is generic, because `geo.tw` could not export it as a value;
* if the new file needs something of the old one, and the old one has top-level values. Such modules cannot
  import each other. The exported methods are values too, so this is the most frequent reason;
* if the new file needs an import from the root of the project and there is no `twinkle.toml`;
* if it uses functions of an `extern` block of the old file;
* for aliases and `extern` types.

Exporting only the methods that some file calls as `geo.whole_line(p)` would allow many more moves. A file
that no known program imports could then break without notice.

### Lint rewrites in the editor

The server does not run the lint rules, so there is no diagnostic to attach their edits to. It would
take:

* a decision whether to show findings as hints in every file, and how to turn that off;
* `lint_mode` for the open files and not only for the entry. The result of the type check would have to
  depend on it in the cache, because the checker collects a part of the findings;
* a measurement of what the rules add to a check after an edit.

### A3 — Add Type Annotations to Function Signature

Priority: medium. Function signatures are API contracts and documentation.
Gleam's LSP has a similar action that's well-loved. More valuable than
let-binding annotations because functions are read far more often than written.

**Trigger:** Cursor on a function whose parameters or return type lack explicit
annotations. This is a non-diagnostic code action (source action, not
quick-fix).

**Implementation:**
* In `handle_code_action()`, check if the request range overlaps a function
  declaration in the parsed AST.
* Look up the function's inferred signature from the resolved env
  (`env.lookup_function(decl.name)` -> `FunctionSig`).
* For each unannotated parameter, generate a TextEdit inserting `: Type` after
  the parameter name.
* For a missing return type, generate a TextEdit inserting ` ReturnType` after
  the closing `)` of the parameter list.
* Title: `Add type annotations to function`.
* Kind: `"source"` (not `"quickfix"` — this is a refactoring, not a fix).

**Challenges:**
* Requires parsed AST + resolved env at code action time (same snapshot as
  completion).
* Type rendering: use `ty_to_string_env()` (already available).
* Must detect which params already have annotations vs which are inferred.
* Param spans: need the name-end position of each param to know where to
  insert `: Type`. The AST `Param` node should carry this.
* Return type position: need the `)` position of the param list.

### A4 — Add Type Annotations to Top-Level Function Declarations

Priority: medium. Top-level functions are API boundaries — explicit types
serve as documentation and catch unintended signature changes. Unlike A3
(cursor-triggered source action), this is a diagnostic-driven suggestion that
flags top-level functions with incomplete annotations.

**Trigger:** A top-level `fn` declaration (not nested, not a closure) where
any parameter lacks an explicit type annotation or the return type is omitted.
This is a diagnostic code action (quick-fix), not a cursor-based source action.

**Diagnostic data attachment** (`analyze.tw`):
* Emit a hint-level diagnostic on the function name when annotations are
  incomplete:
  `{ kind: "missing_fn_annotations", name: "foo", span: <fn_name_span> }`
* Severity: `Hint` with `unnecessary` tag — non-intrusive, shows up as a
  suggestion rather than a warning.

**Code action builder** (`code_action.tw`):
* Reuse the same type-rendering logic as A3 (`ty_to_string_env()`).
* For each unannotated parameter, generate a TextEdit inserting `: Type` after
  the parameter name.
* For a missing return type, generate a TextEdit inserting ` ReturnType` after
  the closing `)` of the parameter list.
* Title: `Add type annotations to "foo"`.
* Kind: `"quickfix"`.

**Differences from A3:**
* A3 is a cursor-triggered source action on any function (including local
  `fn`). A4 is a diagnostic-based hint specifically for top-level declarations.
* A4 only fires for functions that are incomplete (at least one param or the
  return type is unannotated). A3 fires whenever the cursor is on a function.

**Challenges:**
* Distinguishing top-level from nested: the analyzer needs to know scope depth
  or check that the function is a direct child of the module.
* Partial annotations: a function might have some params annotated and others
  not — edits should only fill in the missing ones.

### A5 — Remove Redundant Type Annotations from Closures

Priority: low. When a closure is passed to a function whose parameter type is
known (e.g. `xs.map(fn(x: Int) Int { x + 1 })` where `map` expects
`fn(A) B`), the explicit annotations on the closure are redundant — the types
are fully determined by the call context. Removing them reduces noise.

**Trigger:** A closure expression (anonymous `fn`) with explicit type
annotations where all annotated types match the expected type from the calling
context. This is a diagnostic code action (hint-level suggestion).

**Diagnostic data attachment** (`analyze.tw`):
* During type checking, when a closure literal has explicit annotations that
  exactly match the expected function type from context, emit a hint:
  `{ kind: "redundant_closure_annotations", span: <closure_span> }`
* Only fire when **all** annotations are redundant (every param type and the
  return type match the expected type). If the closure has partial annotations
  or the context type is ambiguous, do not suggest removal.

**Code action builder** (`code_action.tw`):
* For each annotated parameter, generate a TextEdit removing the `: Type`
  suffix (keeping just the parameter name).
* For the return type, generate a TextEdit removing the type after `)`.
* Title: `Remove redundant type annotations from closure`.
* Kind: `"quickfix"`.

**Example:**
```tw
// Before (redundant — map's signature determines the types):
xs.map(fn(x: Int) Int { x + 1 })

// After:
xs.map(fn(x) { x + 1 })
```

**Challenges:**
* Context dependency: the expected type must be fully resolved at the closure
  site. If the outer function is generic and the concrete type depends on other
  arguments, the closure's context type might not be known until full
  inference completes.
* Partial redundancy: if only some annotations are redundant, the action
  should not fire — removing some but not all annotations would be confusing.
* Return type omission: need to verify that removing the return type doesn't
  change the inferred type (e.g. when the closure body has multiple return
  paths).

---

## Test Plan

Tests go through the protocol, see `boot/tests/suites/lsp_quick_fix_suite.tw` and its helper
`boot/tests/helpers/quick_fixes.tw`: the edits are applied, and the result must type check.

* A3: unannotated function -> action at the function position inserts param and return type annotations
* A4: top-level function missing type annotations -> hint diagnostic, and a quick fix for it
* A5: closure whose annotations match the expected type -> hint diagnostic, and a quick fix for it

---

## Exit Criteria

* A3 (type annotations) inserts correct inferred types for function params
  and return type
* A4 (top-level annotation hints) emits diagnostics for incompletely
  annotated top-level functions and generates correct quick-fix edits
* A5 (closure annotation removal) detects fully redundant closure annotations
  and generates edits that remove them without changing semantics
* Code actions are validated by protocol-level tests
