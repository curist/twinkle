## Project Overview

Twinkle is a statically typed programming language targeting WebAssembly GC and native programs for macOS and Linux. It features a rank-1 polymorphic (Damas–Milner) type system with bidirectional type checking (similar to Gleam/Elm), unboxed primitives, GC-managed references, and **no general trait system**—reusable behavior is passed explicitly as records of functions (capabilities), with only a small closed set of compiler-recognized contracts backing syntax hooks like interpolation, equality, ordering, and indexing (see `docs/spec.md`).

**Primary documentation:**
- `docs/spec.md` — canonical language specification
- `docs/projects.md` — `twinkle.toml`, project-mode commands, and `twk test`
- `docs/API.md` — built-in and standard-library API reference
- `docs/library-style.md` — names of parameters in a library
- `docs/contracts.md` — builtin contract reference (value contracts `Stringify`/`Eq`/`Ord`/`Concat` and access contracts `IndexRead`/`IndexWrite`/`IntoIterator`/`Sliceable`)
- `docs/design/contracts.md` — contract-system design rationale and non-goals
- `docs/design/test-blocks.md` — how test blocks and `twk test` work
- `docs/design/compiler-architecture.md` — compiler pipeline, bootstrap/seed model, and repository layout

**Key Design Principles:**
- Concise, low-ceremony syntax with `.tw` file extension
- Inherent methods only via module functions
- Small runtime relying on WebAssembly GC's `struct`, `array`, and reference types

## Development Commands

### Primary compiler workflow
The compiler is written in Twinkle in `src/` (entry `src/main.tw`); `target/twk` is the standalone
native CLI built from it. `target/twk` runs programs natively, so an `extern` for JavaScript and
`proc.run_wasm` are errors there. `tools/build/twk_on_node.sh` runs the same compiler from
`target/boot.wasm` on Node, for builds and tests where a program has to run as Wasm.

For routine compiler changes, run `make iterate`. It needs an existing `target/twk`; if there is
none, run `make build` first. `make iterate` builds a candidate with that compiler, lints
`src/main.tw` with the candidate, runs the fast test set with it, and promotes the candidate to
`target/twk` only when all pass. If a step fails, `target/twk` stays as it was, and the script
points to `make build` for a rebuild from the seed.
```bash
make iterate

target/twk build src/main.tw -o /tmp/boot.wasm
target/twk ir src/main.tw --opt
target/twk run src/tests/main.tw
target/twk test src/lib            # test blocks of a folder or file
```

### Debugging with WAT output
To emit human-readable WAT instead of binary Wasm, use a `.wat` output path:
```bash
target/twk build src/main.tw -o /tmp/debug.wat   # full program WAT
target/twk build some/file.tw -o /tmp/debug.wat    # any entry file
```
This is useful for inspecting generated code, tracing Wasm function indices
from runtime stack traces, and verifying codegen correctness.

To inspect one function without grepping a multi-thousand-line dump, use
`twk wat`. A function is called `user__$<module>::<name>` there, with the types of a copy in
`<...>` (see `src/compiler/symbol_names.tw`), and `--func` matches any part of that:
```bash
target/twk wat some/file.tw --func sort_by          # full WAT of matching functions
target/twk wat some/file.tw --func sort_by --list   # just the matching header lines (find the full name)
target/twk wat some/file.tw --func sort_by --calls  # just the call targets inside them (which ops it uses)
```
Prefix with `TWINKLE_VERIFY_LEVEL=basic` to dump codegen even when the backend
verifier rejects the module.

### Build from the seed
`make build` is the full seed bootstrap and remains the fallback when iteration cannot produce
`target/twk`. It rebuilds the compiler as a native program (`target/twk`) and as Wasm
(`target/boot.wasm`), plus `target/renderer.wasm` for the compiler on Node. It needs Python, Node
with JSPI (26), and a C compiler: on macOS the clang from `xcode-select --install`, elsewhere
clang 21 or later, or zig 0.17 (which `tools/checks/native/install_zig.sh` installs).
```bash
make build             # full seed bootstrap: target/twk, target/boot.wasm, and target/renderer.wasm
make bootstrap         # seed bootstrap of target/twk and target/boot.wasm, without target/renderer.wasm
make pin-seed VERSION=...  # let builds start from this release on npm
make test TEST=seed         # check how builds start, with stand-ins for the compilers
```
Builds start from the **seed**: a released version of `@twinkle-lang/twinkle` on npm, named by its
version and package checksum in `tools/build/seed.pin`, and kept in `~/.cache/twinkle/seeds` for all
worktrees. The build fetches it once; after that no network is needed. When the source in `src/`
starts to use a language feature or an `@std` module that the seed does not know, the build says so.
A new version of the package is released and pinned with `make pin-seed VERSION=...`; use the feature
in `src/` only after that release is the seed. See
[docs/design/compiler-architecture.md](docs/design/compiler-architecture.md#where-a-build-starts).

The Rust stage0 compiler has been removed; builds start only from the released npm package. Current
paths are `src/` and `tools/`; [docs/plans/tidy-tools.md](docs/plans/tidy-tools.md) describes
planned tool and path moves (including `src/` becoming `src/`) that have not happened yet.

### Update the tree-sitter grammar
After editing `tree-sitter-twinkle/grammar.js`, regenerate and rebuild:
```bash
cd tree-sitter-twinkle
npx tree-sitter generate   # regenerates src/parser.c, src/grammar.json, src/node-types.json
npx tree-sitter build --wasm  # requires Docker; rebuilds tree-sitter-twinkle.wasm
```
Commit `grammar.js`, the regenerated `src/` files, and `tree-sitter-twinkle.wasm` together.
The wasm is tracked in git so CI doesn't need Docker.

**Important:** Never run `tree-sitter test` from the agent. When tree-sitter work is done, ask the human to run the tests manually. On GitHub, the workflow `Grammar` runs them when something in `tree-sitter-twinkle/` changes, and compares `src/` with the grammar. It does not check the Wasm file. When the CLI gets another version, change it there too.

### Test
New tests are written in Twinkle as `test` blocks (`test "name" { ... }`), next to the code or in
files under `src/tests/`; `twk test` finds and runs them. Python is only for what a Twinkle program
cannot do from inside. Older suites remain in `src/tests/suites` and run through `src/tests/main.tw`.
```bash
target/twk test src/tests/language   # test blocks of a folder
target/twk test --file parser         # only tests in files whose path contains the text
target/twk test --filter span         # only tests whose name contains the text
target/twk test src/tests/main.tw    # the suites
make iterate                          # build candidate, lint, run the fast set, promote
make test TEST=boot                        # all boot tests (on Node, for tests that need Wasm)
make test TEST=native                      # native checks (tools/checks/native/run_all.py)
make test TEST=seed                        # how builds start, with stand-ins for the compilers
```
For a change, run the targeted `target/twk test` path or filter for the code you touched, then
`make iterate` before finishing. Use wider suites when the change warrants them. `make test` runs the
broad suite, including the boot compiler and JS tests.

The fast set in `make iterate` is `src/tests/library`, `src/compiler`, `src/lib`,
`src/tests/language`, `src/tests/compiler`, and `src/tests/programs/open_results.tw`.

Linux is verified in GitHub Actions, not here. `make ci` pushes the current branch to
`origin` and polls the `CI` workflow for that commit; it refuses a dirty tree. The default
runs the focused native set on `ubuntu-26.04` and `ubuntu-26.04-arm`. Use `make ci
CI_NATIVE=macos` to add the standalone check on Apple silicon or `make ci CI_NATIVE=full`
for all native groups and macOS. Nightly runs the full Linux groups. A branch
named `ci/*` or a pull request runs the workflow automatically on push. There is no local
container or emulated Linux run, and none should be added. Only the macOS arm64
machine-code checks need this machine.

### Implementation focus
- The boot compiler in `src/` is the implementation; put new compiler features, optimizations, and CLI behavior there.
- `target/twk` is the normal compiler for day-to-day work; `tools/build/twk_on_node.sh` runs the same compiler as Wasm when a test or build needs it.

### Format Twinkle source
After editing a `.tw` file, run the formatter to ensure canonical style:
```bash
target/twk fmt path/to/file.tw
```
The formatter is idempotent — running it twice produces no further changes.

After editing a `.tw` file, also run the linter to catch house-rule violations:
```bash
target/twk lint src/main.tw   # or the relevant entry file
```
The linter is report-only by default; `--explain` prints the rationale for each
rule that fired.

### Run Twinkle Programs
- No `main` function — top-level statements execute directly.
- Project roots are discovered by walking up to `twinkle.toml`.

## Issue Tracking

GitHub issues on `curist/twinkle` are the single place open work is recorded
(`gh issue list --state open`). `docs/plans/README.md` says which of it comes
first, and what each document explains.

- A bug, a missing feature, a single task, an open decision, or an idea that has
  no document yet is an issue. One issue is one finishable change, titled so that
  "done" can be checked.
- **Where something belongs has one test:** closing the item must need no edit to
  a document. If it would, the item is in the wrong place — the list of open work
  goes in the issue, the reasoning in the document. So a document never carries a
  to-do list, and "what is not built yet" is one issue per item, not a section.
- Documents in `docs/design/` and `docs/plans/` hold what stays true after the
  issue closes: designs, measurements, rejected approaches, the rules of a
  finished change. A decision is recorded in its issue; a document takes it only
  once it is a lasting rule.
- A body says what to do or decide, the one-line reason it matters, what done
  looks like, and the document section that explains it. Repo files are linked as
  `blob/main` URLs.
- Labels are for filtering (`gh issue list --label optimization --label runtime`).
  One kind: `bug`, `feature`, `optimization`, `cleanup`, `testing`, `docs`,
  `task`. An area or two when it helps: `language`, `compiler`, `runtime`,
  `native`, `lsp`, `stdlib`, `tooling`. Two labels say what an issue waits for,
  beside its kind: `question` when it is open to be answered, measured or found
  out before anything is decided; `decision` when it waits for the author's
  answer. `blocked` when it waits on another. Open or closed is the state; there
  are no status labels and no milestones.
- When one item waits on another, set `blocked-by` on the issue rather than
  writing the order in prose; a part of a larger job is a sub-issue.
- A `question` is settled by its comments or by the measurement it asks for, and
  then closed or turned into issues.
- An issue labelled `decision` states the proposal or the open questions in its
  body and says what the author has to settle. The author answers with a
  reaction on the issue: 👍 for the proposal as written, 👎 against it. A
  session reads the reaction
  (`gh api repos/curist/twinkle/issues/N/reactions`, and only the author's), and
  records the answer as a one-line comment `Decided: ...`. A 👎 is closed as not
  planned. An issue that was only a decision then becomes the work it
  describes, if there is work: retitle it, drop `decision`, and say what done
  looks like; an issue that was work all along just drops `decision`.
- The commit that finishes an item carries its number (`Fixes #12`). That is how
  the change, its issue and the document behind it are found again
  (`git log --grep "#12"`). A finished document is deleted, not archived:
  history is in git, and a stale copy nobody reads is worse than a lookup.
- A session starts with `gh issue list --state open` beside
  `docs/plans/README.md`, files an issue for a target it finds, and closes the one
  it finished, as part of ordinary work. `docs/plans/README.md` carries the order
  only; the issues carry everything else.
- An issue is public on GitHub the moment it exists: ordinary tracking, not a
  release.

## Communication Guidelines

**Focus on substance, not metrics:**
- ❌ Don't count: line numbers, test counts, assertion counts, file sizes, etc.
- ✅ Do explain: what changed, why it matters, how it works
- In documentation and commit messages, focus on **what/why/how**, not quantitative details
- Example: Instead of "Added 7 tests with 16 assertions", write "Added tests covering nested scopes, closures, and variable shadowing"

**Commit message style:**
- Match the style of recent repository commits.
- Use a short imperative subject line.
- Include a body for non-trivial changes explaining what changed and why.
- Only add `Co-Authored-By` trailers when they are actually correct for the current session/tooling.

## Language Architecture

### Value Model
- **Primitives (unboxed):** `Int` (i64), `Float` (f64), `Bool` (i32), `Void`
- **References (GC):** `String`, `Vector<T>`, `Dict<K,V>`, records, closures

### Immutability and Rebinding
All values are immutable. Assignment syntax (`=`) is **rebinding**, not mutation.
Record field updates, array index updates, and dict updates are sugar for
"build a new value and rebind the name":

```tw
// These are equivalent:
p.x = 1                    // sugar: rebinds p to a new record
p = RecordUpdate(p, x, 1)  // desugared form

arr[i] = v                 // sugar: rebinds arr
arr = Vector.set(arr, i, v)

m[k] = v                   // sugar: rebinds m
m = Dict.set(m, k, v)
```

The "rebind the field/index path directly, don't write `with_*` copy helpers"
guidance is enforced by `twk lint` (rules `direct-rebinding` and
`record-copy-helper`). Run `twk lint <entry>` after editing; use
`twk lint --explain` for the worked Avoid/Prefer examples.

### Type System
- Rank-1 polymorphic (Damas–Milner) type system with bidirectional type checking
- Parametric polymorphism: `fn map<A, B>(xs: array<A>, f: fn(A) B) array<B>`
- No higher-kinded types in MVP
- Type aliases don't create distinct nominal types

### Records (Nominal, Not Structural)
Records are **nominal types** mapping to WebAssembly GC `struct` types.

**Declaration:**
```tw
type Point = .{ x: Int, y: Int }
```

**Construction (two equivalent forms):**
```tw
// Contextual anonymous literal (requires expected type)
p: Point = .{ x: 1, y: 2 }

// Named constructor form (always produces Point)
p := Point.{ x: 1, y: 2 }
```

**Important:** Anonymous `.{ ... }` literals are ONLY allowed where an expected record type is known (annotated bindings, function parameters, return expressions, record fields). They do NOT create structural types.

### Modules & Imports
- Last path segment (without extension) is the module identifier
- Aliasing: `use foo.bar as baz`
- Destructuring: `use foo.bar.{fn1, fn2, MyType}`
- Relative imports: `use .sibling` resolves from the importing file's parent namespace
- Stdlib: `use @std.fs` (prelude modules auto-imported, no `use` needed)
- Exports accessed as `module.function`, `module.Type`
- Separate namespaces for values and types
- Project root: walks up from entry file to find `twinkle.toml`

**Two import lines for a stdlib module that owns a generic type** (e.g. `@std.view`'s `View<C>`): the plain and destructuring forms bind *different* things, so you often want both:
```tw
use @std.view          // binds the module alias `view` → call constructors as `view.from(xs)`
use @std.view.{View}   // binds the type `View` into scope → annotate as `View<Vector<Int>>`
```
The plain form does **not** bring the type name into scope unqualified (you'd write `view.View<...>`), and the destructuring form does **not** bind the module alias (so `view.from(...)` is undefined). This is intended. Inherent methods (`v.at(i)`, `v.drop_first()`) resolve via the type regardless of import form, so only the constructor calls and type annotations need this. (Builtins like `Set`/`Dict` are compiler-registered and need neither.)

### Inherent Methods (Dot Sugar)
Dot syntax supports:
1. Record fields
2. Inherent/module methods

**Example:**
```tw
// point.tw
pub type Point = .{ x: Int, y: Int }
pub fn translate(p: Point, dx: Int, dy: Int) Point { ... }
```

**Desugaring:**
```tw
p.translate(1,2)  →  Point.translate(p,1,2)
```

**Resolution order:** Check record fields first, then module inherent methods. Field vs inherent name collision is illegal.

**When to design a function as an inherent method:** Put a type as the first parameter when:
1. The type is defined in the same module (required — inherent methods only resolve for types defined in the defining module)
2. The function returns the same type (builder/transform pattern), e.g. `env.with_types(...) ResolvedEnv`
3. Multiple functions share the same receiver type, forming a cohesive API surface, e.g. `env.lookup_type(name)`, `env.has_type(name)`, `env.add_function(sig)`

### Threaded Context Records

When the same invariants ride **unchanged** through a recursive walk, bundle
them into a record passed as the **first** argument, so calls read as
inherent-method steps (`ctx.lower_op(node, acc)`). Keep mutating accumulators
(the folded/returned value) and per-node data as explicit parameters, and never
fold mutable state (output buffers, diagnostics, an evolving env) into the
record — that only moves the threading or forces you to thread the record back
out. Justified by how many call sites thread the bundle, not by field count.

### Capabilities (Explicit Records)
Twinkle does not have traits. Capabilities are passed explicitly as records of functions:

```tw
type Show<T> = .{ to_string: fn(T) String }
fn log<T>(x: T, show: Show<T>) { println(show.to_string(x)) }
```

### Naming Conventions (parser-enforced)

The parser uses the **first character** of an identifier to determine its syntactic role. These are hard rules, not style suggestions:

| Thing | Convention | Example |
|---|---|---|
| Types, variants | `PascalCase` (uppercase first) | `Point`, `Ok`, `SomeName` |
| Functions, variables, fields, modules | `snake_case` (lowercase first) | `parse_int`, `my_var`, `pt` |

Names of public parameters are part of a library's interface, since calls can use them; they follow `docs/library-style.md`.

**Postfix rule:** `expr.name` after an expression on the **same line**:
- `.lowercase` → field access or method call ✓
- `.Uppercase` (terminal, same line) → **parse error** — use `.lowercase` or put it on a new line
- `.Uppercase.` (intermediate qualifier, same line) → allowed (e.g. `pt.Point.{ x: 1 }`)
- `.Uppercase` on a **new line** → new statement (variant literal or constructor path) ✓

### Enums & Pattern Matching
```tw
type Option<T> = { None, Some(T) }
type Shape = { Circle(Float), Rect(Float, Float), UnitSquare }
```

Variant names must be `PascalCase`. Pattern matching must be exhaustive unless using `_ => ...`.

### Error Handling
- No exceptions
- Unrecoverable errors trap: OOB access, division by zero, explicit `error("msg")`
- Recoverable via `Result<T,E>` with `try` sugar
- `try` works with both `Result` and `Option`: early-returns `.Err(e)` or `.None` respectively
- `opt.ok_or(err)` converts `Option<T>` to `Result<T, E>` for use with `try` in Result-returning functions

```tw
// try with Option — early-returns .None
fn find(items: Vector<Item>, id: Int) Item? {
  index := try items.position(id)   // returns .None if position returns .None
  .Some(items[index])
}

// try with Result — early-returns .Err
fn parse(input: String) Result<Ast, String> {
  token := try tokenize(input)       // returns .Err(e) if tokenize fails
  .Ok(build_ast(token))
}

// .ok_or bridges Option into Result
fn lookup(reg: Registry, id: Int) Result<Entry, String> {
  entry := try reg.find(id).ok_or("not found")
  .Ok(entry)
}
```

### Control Flow
- `if` expressions: `if x > 0 { a } else { b }`
- `case` pattern matching (exhaustive)
- `cond` multi-way conditional: `cond { x < 0 => "neg", x == 0 => "zero", _ => "pos" }`
- `for` loops (all forms return `void`):
  - `for condition { body }`
  - `for x in coll { body }`
  - `for x,i in coll { body }`
- `collect` comprehension: `collect x in range(10) { x * x }` produces `Vector<T>`

