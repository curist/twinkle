# Tooling

Design for formatter, linter, and LSP — all implemented as subcommands of the
`twk` binary initially, then rewritten in Twinkle as part of self-hosting.

---

## Prerequisites

Before any tool can be built properly, two parser-level capabilities are needed.

### Lossless Lexer (comment trivia)

Currently `skip_whitespace_and_comments` in `lexer.rs` discards comments entirely.
A formatter that strips all comments is unacceptable; an LSP that can't show doc
comments is incomplete.

Comments must become trivia tokens attached to adjacent AST nodes. Each token
carries a `Vec<Trivia>` prefix of comments/whitespace that appeared before it:

```rust
enum Trivia {
    LineComment(String),    // // text
    DocComment(String),     // /// text (future)
    Whitespace(String),
}

struct Token {
    kind: TokenKind,
    span: Span,
    leading_trivia: Vec<Trivia>,
    preceded_by_newline: bool,    // parser uses this for dot-postfix rule
}
```

`preceded_by_newline` can be derived from trivia at parse time but must remain
accessible. This change is isolated to `lexer.rs` and `tokens.rs`.

### Parser Error Recovery

The current parser fails hard on the first syntax error. Tools that work on
in-progress code need a partial AST.

The parser should recover at statement boundaries: on an unexpected token, emit
an error node and skip to the next newline or `}`, then continue parsing.
Return `(SourceFile, Vec<ParseError>)`. A minimal version (recover at top-level
item boundaries) is enough for an initial LSP.

---

## Formatter (`twk fmt`)

Format `.tw` source files to a canonical style. Single subcommand, no config —
one official style (like `gofmt` / `gleam format`).

```bash
twk fmt file.tw          # format in place
twk fmt --check file.tw  # exit 1 if not formatted (CI)
twk fmt -                # stdin → stdout
```

### Architecture

The formatter only needs the parse stage:

```
source → lex (with trivia) → parse → pretty-print → formatted source
```

No type checking needed.

### Style rules

- **Width**: 100 columns
- **Indentation**: 2 spaces
- **Comments**: preserve exactly, re-attach to the same AST node position
- **Trailing commas**: always in multi-line contexts, never in single-line
- **Blank lines**: preserve single blank lines between top-level items; collapse multiples

Tests should verify idempotency: `format(format(src)) == format(src)`.

---

## Linter (`twk lint`)

Report code quality issues in two tiers:

- **Syntactic rules** — only need the parse stage
- **Semantic rules** — need parse + resolve + typecheck

```bash
twk lint file.tw
twk lint --only=unused-vars file.tw
```

### Rules about values that are lost

- `unused-value`: a value is computed and dropped. This includes `xs.append(1)`, which does not
  change `xs`, and a call of a function of the same module that does nothing but compute.
- `lost-parameter-change`: a parameter gets a new value that nothing reads, as in
  `fn rename(u: User) { u.name = "b" }`. Only what is certain is reported: nothing after the
  change or in a loop around it mentions the parameter, and no closure or `defer` does.
- `void-name`: `x := println("hi")`. A name that `:=`, a pattern or a loop binds to a value of type
  `Void` tells nothing. What counts is the type of the name, not the expression. `_` is fine, and so
  are parameters and type parameters.

### A rule about the start of a program

- `uncalled-main`: a function `main` without parameters that is not `pub` and that nothing calls.
  It does not run, as a program runs the statements at its top level.
  `twk run` says the same of the entry, on stderr, before the program starts.

### A rule about closures

- `stale-capture`: a closure or a `defer` took the value of a variable, the
  variable gets a new one, and the closure can still run after that. It has
  the old value then. In a loop, the change can be in one round and the call in
  the next. What a closure is only given to, as `map`, calls it at once, so it
  counts only if its result can have the closure in it. Not seen: a closure
  that a function or a `Cell` keeps, one that another variable got from the
  first, and one in a pattern as `(get, set) := ...`.

### A rule about calls

- `unnamed-bool`: a bare `true` or `false` among several arguments, where the parameter is declared as a `Bool`. It is **off**
  until our own code follows it: `twk lint` and `--fix` leave it out, and only `--fix-unnamed-bool` uses it. The list `off` in
  `boot/compiler/lint_rules.tw` says so.

### Rules about cells

- `lost-update`: a cell is read and then set with a value that is made of the
  old one, directly or through a variable. `update` does both in one step.
- `changes-own-cell`: a function given to `update` changes the same cell, which
  is a runtime error. Only what stands in the function itself is reported.

`twk lint --explain` tells more about each rule that found something.

### Planned rules

**Syntactic** (parse only):
- Unreachable code after `return`, `break`, `continue`

**Semantic** (requires typecheck):
- Unused variable / function argument
- Rebinding of a local variable without use (for parameters there is `lost-parameter-change`)
- Dead pattern arm
- Function return type can be simplified to `Void`

### Architecture

Because each pipeline stage is independently invokable (see
[query-pipeline.md](query-pipeline.md)):

```rust
let ast = parse(&source)?;
run_syntactic_rules(&ast, &mut diagnostics);

let resolved = resolve(&ast, &deps)?;
let typed = typecheck(&ast, &resolved)?;
run_semantic_rules(&ast, &resolved, &typed, &mut diagnostics);
```

No lowering or linking needed.

---

## LSP Server (`twk lsp`)

Language server implementing LSP for IDE integration.

```bash
twk lsp      # start, communicate via stdin/stdout
```

### Initial feature set (priority order)

1. Diagnostics (type errors, lint warnings) on file save
2. Hover (show type of expression under cursor)
3. Go-to-definition
4. Completion (field names, function names in scope)

Quick fixes (`textDocument/codeAction`) add the missing arms of a `case`, import an unknown name and
remove an unused import. They are only offered for the text that was last checked, see
[lsp-code-actions.md](../plans/lsp-code-actions.md).

The words of an error are written once, in `to_report` of `boot/compiler/query/diag_render.tw`: a title,
a label at each place, and help lines. The command line draws this report at the source. An editor gets it
as text: the title, the label at the main place and the help lines. Labels at other places are
`relatedInformation`, for an editor that can show it.

#### Files that change outside of the editor

`git checkout`, a formatter or a generator of code can change files that no editor tab shows. If the client can
watch files (`workspace.didChangeWatchedFiles.dynamicRegistration`), the server asks it to do so for `**/*.tw` and
`**/twinkle.toml`. After `workspace/didChangeWatchedFiles` it waits a moment for more such messages, and then checks the
open files once. Each check looks at the files again (`boot/lib/source/disk.tw`), so the message only says that it
is time for one, and the server does not remember which files changed. A file that is open counts as it is in the
editor. Edits and requests come first, as with any other check.

A program may write files without a pause. Each message puts the check off, but only for two seconds after the first one. From then
on, the check that is due or running is brought to its end, and another one follows for what changed meanwhile.

With a client that cannot watch files, the errors change with the next edit. Find references and rename look at the disk
themselves, with any client, since an edit at an old place would destroy a file.

#### Inside of expressions

What an editor asks for at a place or for a whole file (hints, folding, signature help, definitions, completion) goes over the syntax
tree. Only `fold_parts` and `fold_stmt` in `boot/compiler/ast.tw` say what is inside of an expression or a statement. A search for the first
answer goes through `boot/compiler/query/find_inside.tw`, which uses them. A query adds only what is special to it, and a new kind of expression
works everywhere at once. `boot/tests/programs/inside_expressions.tw` asks each question inside of each kind, so add a new one there.

#### References of a variant

At the declaration of a variant, find references also lists the patterns that take it without its name: `_`, or a variable, where
no earlier arm takes all values of the variant (`boot/compiler/catch_alls.tw`). That is where a variant that is added next to it would end up
too, see [enums.md](../design/enums.md). The protocol has no way to say that a place is of another kind: a `Location` is a file
and a range. So an editor shows the line with the `_` like any other, and for large enums there are more of these than names.
That is why a search from a use does not list them.

They are no occurrences. Rename, highlights and semantic tokens do not know them.

#### Errors in files that are not open

A module is not checked while one that it needs has an error. So the editor shows two things, like the command line, which shows
the error wherever it is:

* **The error at its own address**, also if that file is not open. The protocol allows it, and the editor lists it
  with the other problems. This goes for all programs of the project, and for errors only: a warning stops nothing. The server takes
  it back once a check does not find it any more, and when the last open file is closed, since nothing is checked then.
* **A warning at the import** of an open file that could not be checked because of it: "this file is not checked: `mid` needs
  `lib.tw`, which has an error". A file with an error of its own does not get it. Which files these are comes from
  the analysis itself (`not_checked` in `boot/compiler/query/analyze.tw`).

### Architecture requirements

1. **Query-friendly pipeline** — re-run only affected stages on change
2. **Lossless lexer** — hover over comments, doc comment display
3. **Parser error recovery** — diagnostics even when code is syntactically broken

### Implementation path

1. `twk lsp` stub that speaks LSP JSON-RPC
2. On `didOpen`/`didChange`: parse + typecheck, send diagnostics
3. On hover: find ExprId at cursor (via spans), look up in TypeMap
4. Go-to-definition: extend `ResolvedModule` with declaration spans
5. Completion: suggest names from current scope's `ValueEnv` / `TypeEnv`

### Position encoding boundary

Twinkle strings remain UTF-8 and the general string API stays byte-oriented.
LSP is the exception because the protocol uses UTF-16 positions by default
(with optional encoding negotiation in newer protocol versions). The boot
compiler should keep this conversion logic in tooling-private helpers such as
`boot/tooling/lsp/position.tw`, instead of adding UTF-16 methods to `String`
or folding protocol-specific behavior into `boot/lib/source`.

### Hosting

Initially: Rust host using `tower-lsp` or similar. After self-hosting: rewrite
in Twinkle, distribute as `.wasm` with a tiny Node.js/Deno wrapper for JSON-RPC
transport.

---

## Dependency Map

```
Formatter    requires: lossless lexer
Linter       requires: query-friendly pipeline
LSP          requires: query-friendly pipeline + lossless lexer + error recovery
```

Implementation order:
1. Query-friendly pipeline refactor
2. Lossless lexer
3. `twk fmt`
4. `twk lint` (syntactic rules)
5. Parser error recovery
6. `twk lint` (semantic rules)
7. `twk lsp` (diagnostics + hover)
