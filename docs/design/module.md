# Module System Design

This document describes the design of Twinkle's module system: how modules are
imported, resolved, named, and composed.

---

## Import Syntax

Modules are imported with `use` followed by either:

- an absolute dot-separated identifier path (`foo.bar`)
- a relative path with a leading dot (`.foo`, `.foo.bar`)

Examples:

```tw
use foo.bar
use .arg
```

Absolute paths map from project root: `foo.bar` → `<root>/foo/bar.tw`.
Single-segment absolute imports are valid: `use utils` → `<root>/utils.tw`.

The `use` keyword was chosen over `import` because it is shorter and because
`import` in other languages (Python, JS) often implies bringing names directly
into scope, which is not what Twinkle does — imported modules are always accessed
through qualified names (`bar.fn`).

---

## Relative Imports (Submodules)

Relative imports are for sibling/submodule access inside a namespace. A leading
dot means "resolve from the current module's parent namespace" (not from project
root).

Example with file `<root>/lib/argparse/app.tw` (module `lib.argparse.app`):

```tw
use .arg      // => lib.argparse.arg
use .command  // => lib.argparse.command
use .style    // => lib.argparse.style
```

Relative imports avoid repeating long namespace prefixes while keeping canonical
module identity rooted at project root.

Rules:

- `use foo` is always absolute (root-relative).
- `use .foo` is always relative to the importing module's parent namespace.
- Relative import paths are lexical; no fallback probing between relative and
  absolute resolution.
- `use @std.*` is unchanged and is never relative.

Nested module structure is still fully supported. Relative imports are intended
for local namespace access; absolute imports are used when jumping to a
different namespace.

Example project layout:

```text
<root>/
  lib/
    argparse/
      app.tw
      arg.tw
      command.tw
      style.tw
      parser/
        token.tw
        reader.tw
```

Example imports from `lib/argparse/app.tw`:

```tw
use .arg
use .command
use .parser.token
use lib.argparse.style  // explicit absolute import also valid
```

Example imports from `lib/argparse/parser/reader.tw`:

```tw
use .token              // => lib.argparse.parser.token
use lib.argparse.style  // cross-namespace jump stays absolute
```

MVP scope: only single leading-dot relative imports are supported (`.foo`,
`.foo.bar`). Parent traversal (`..foo`) is not part of MVP.

---

## Project Root Resolution

The project root is resolved by walking up from the entry file's directory until
a `twinkle.toml` file is found. If none is found, the entry file's directory is
treated as the root (for single-file scripts).

Walking up to a manifest is the established convention (Cargo, go.mod, package.json).
The no-manifest fallback keeps single-file programs friction-free.

`twinkle.toml` may initially be empty or contain only a project name — its presence
is what matters for root detection, not its contents.

---

## Standard Library Imports

Stdlib modules use a `@` sigil prefix:

```tw
use @std.fs
use @std.path
use @std.proc
```

The `@` sigil is visually distinct, unambiguous (no user module can start with `@`),
and familiar from Node.js scoped packages. It makes provenance immediately obvious
at the use site.

**Prelude scope:** Builtin types (`Int`, `Float`, `Bool`, `Byte`, `Void`,
`String`, `Vector<T>`, `Dict<K,V>`, `Set<K>`, `Option<T>`, `Result<T,E>`),
functions (`print`, `println`, `error`), and stdlib collections (`Vector`,
`Dict`, `Set`, `String`, `Range`) remain implicitly in scope. Only richer future stdlib modules require an explicit
`use @...`.

---

## Module Aliasing

Module aliasing is supported: `use foo.bar as baz` binds the module under `baz`
instead of the default last-segment name `bar`.

Without aliasing, any project that imports two modules with the same filename
(`use math.vector` and `use graphics.vector`) would be stuck. Aliasing is the
minimal fix.

Importing two modules that resolve to the same identifier without `as` is a
compile-time error:

```tw
use math.vector
use graphics.vector   // error: module identifier "vector" is already bound
                      // help: use an alias, e.g. `use graphics.vector as gvec`
```

---

## Destructuring Imports

`use math.vector.{translate, Vec2 as V2}` brings single names into scope, types and
values alike. It does not bind the module itself: to have both, write two `use` lines.
Qualified access (`vector.translate`) stays the default, since it shows where a name is
from. Wildcard imports (`use foo.bar.*`) will never be supported.

---

## Re-exports

There is no special re-export syntax. A module re-exports a name by binding it
at the top level with `pub`:

```tw
use math.vector
pub translate := vector.translate
```

A type is re-exported with an alias. It is the same type, and its methods come with it:

```tw
pub type Vec2 = vector.Vec2
```

Dedicated re-export forms (`pub use ...`) were rejected because they create
invisible name aliases that are hard to trace. Explicit `pub` rebinding is
consistent with the rest of the language.

---

## A File for Each Type with Methods

A module is a file, and a module has one function of each name. So two types that both
want a `to_string`, `compare` or `iter` cannot share a file. Give each its own, in a
folder named after the module that they belong to:

```text
geo.tw
geo/
  position.tw
  text_range.tw
```

```tw
// geo/position.tw
pub type Position = .{ line: Int, character: Int }

pub fn new(line: Int, character: Int) Position { .{ line, character } }
pub fn to_string(p: Position) String { "${p.line}:${p.character}" }
```

```tw
// geo/text_range.tw
use .position.{Position}

pub type TextRange = .{ start: Position, end: Position }

pub fn to_string(r: TextRange) String { "${r.start} to ${r.end}" }
```

The parent can present them as one module. Methods come along with their type, so only
types and the functions without a receiver need a line:

```tw
// geo.tw
use .geo.position
use .geo.text_range

pub type Position = position.Position
pub type TextRange = text_range.TextRange
pub new_position := position.new
```

A user of `geo` then writes `use geo.{Position, TextRange}`, and `p.to_string()` and
`"${r}"` work.

**When to split.** Split when a second type wants a method name that is taken, or when
functions start to carry the name of their type, as in `position_to_string` and
`range_to_string`. Not before: a type with few methods and no such clash, such as the
state of a walk or a result record, is best kept next to the code that uses it.

The editor does this with the code action "Move `Position` to its own file", on the name of the type.

**Types that need each other** can be in separate files, since import cycles through types
and functions are allowed (see below).

**What a file hides.** Functions without `pub` are private to it. The fields of a record are
not, unless its type is opaque: `pub opaque type` hides the fields of a record, or the variants
of an enum, from every other module. All of them are hidden or none.

**One opaque type, and plain records next to it.** A file that guards something has one opaque
type. The records that its functions take or return are in the same file and not opaque:

```tw
// server.tw
pub type Options = .{ port: Int, host: String }
pub type Stats = .{ open: Int, total: Int }

pub opaque type Server = .{ options: Options, open: Int, total: Int }

pub fn new(options: Options) Server { .{ options, open: 0, total: 0 } }
pub fn stats(s: Server) Stats { .{ open: s.open, total: s.total } }
```

A record like `Stats` gives the readable part in one call, so there is no need for a function for
each field. Only the opaque type can promise something about its values: everyone can make an
`Options`, so `new` is the place to check it. This is a convention and not a rule. A file that
holds data for others to read, such as a syntax tree, has no opaque type.

**Why no other syntax.** Two forms were considered and left out. `fn Position.to_string(...)`
allows two such methods in one file, but repeats the type in every method. A `module` block
inside a file would mean what a file means already, and need `pub` and `use` between parts of
one file.

---

## What an Importer Gets

How the compiler does it, in `boot/compiler/resolver.tw`.

A function has an identity: its module and its name there (`FunctionId`). A type has a number. What a module offers is one table (`ModuleExports`): its public types and functions, the types and
methods that these lead to, and the paths of the modules that declare the other types in them (`rests_on`). It has nothing that another module declares, and all importers share it.

The environment of a module (`ResolvedEnv`) has three parts:

- `functions` and `own_types`: what the module declares. Only this changes while it is checked.
- `function_bindings`, `type_bindings`, `value_bindings`: what a name in the source stands for. Only the prelude, a `use` and a declaration make names.
- `known`: the tables of the imported modules and of all that they rest on. The checker finds the definition and the methods of a type there, also if the module has no name for the type.

So a name in the source never leads to something that is not imported, and a value always has its methods. A name stands for what the module declares, then for what it imports, then for what the prelude has. Each of these is
bound after the one that it hides. The functions of the prelude are methods only. The few that have a name of their own are in `free_functions` of `base_env.tw`.

`known` often has more than any value of the module can lead to, since a module comes as a whole. `types_in_reach` are those that a value can have, for the lists of an editor. They are ordered by their names, and those of one name by their modules, so that a list follows from the source alone.

A module is checked again if the fingerprint of an import changes. That covers what the import offers, and the types and methods of all that it rests on, but not their other functions: nobody sees those through the import.

## Circular Imports

Circular imports are allowed when the cycle is through type and function
interfaces only. The compiler breaks these cycles with preliminary module
interfaces, then checks each module body once its dependencies are available.

Cycles involving top-level value initialization remain compile-time errors:
top-level statements execute, and Twinkle does not define an initialization order
inside an import cycle. The diagnostic points at the import edge that would make
that value-initialization cycle unavoidable.
