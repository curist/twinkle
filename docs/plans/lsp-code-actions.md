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

---

## Scope

In scope and left:

* A3: Add type annotations to function signature
* A4: Add type annotations to top-level function declarations
* A5: Remove redundant type annotations from closures
* Rewrites of `twk lint --fix` in the editor

Out of scope:

* Extract variable / extract function refactorings
* Advanced refactoring (move module, change signature)
* Code action resolve (lazy edit computation)

---

## Milestones

### A1 — Add Missing Case Arms (done)

`boot/lib/source/missing_arms.tw` has the arms, also for the help that the CLI prints. They follow the
other arms in the order of the declaration, qualified as those are, and laid out as `twk fmt` does it. A
`case` on one line is broken into lines, except inside of a `\\` string.

The patterns come from `boot/compiler/case_coverage.tw`, so they nest: `.Some(.Circle(value0))`, or
`(.None, _)` for a tuple.

Not offered: if more is missing than the checker lists, and for arms that give a value where the file has
its own `error`, as nothing else fits every type.

### A2 — Import for an Unknown Name (done)

`boot/compiler/query/import_fixes.tw` finds the modules, `import_edit.tw` makes the edit. Known are the
modules of the last check. The library, and a limited number of files of the project that no program
uses, are read on request, and parsed if they have the name.

* A bare name gives `use m.{name}`, `m.name` gives `use m`, `.Circle` gives `use m.{Shape}` and
  `Shape.Circle`, or only the latter if the file can name the type.
* An import of the same module is extended. Otherwise a line goes where the formatter keeps it.
* `use .sibling` or the full path: as the file does it, otherwise as most of the project does.
* The order: modules that the file imports, then by how many import them, then the same folder.

Not offered: functions of `extern` blocks, private names, names that the file has already, targets of an
assignment, and internal modules of the library.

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
