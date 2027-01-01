# Variants that are added later

**Proposal.** A convention for how to write a `case` on an enum, not a rule of the compiler.

A `case` without `_` is checked: when an enum gets another variant, the compiler lists every place that has to say what
happens to it. A `_` says it beforehand, for variants that nobody has thought of yet. Mostly that is what was meant, and
sometimes it is a mistake that nothing reports. In the compiler, a pass looked for calls and skipped all else with `_`. Then
there was a second instruction that calls, and the pass skipped that too.

So the question is not whether `_` is good style. It is: **if somebody adds a variant, would I want to be asked here?**

## A question about one variant: `_`

If the answer for everything else is "no", it is "no" for a new variant too.

```tw
type Instr = { Push(Int), Add, Call(String), Loop(Vector<Instr>), Branch(Vector<Instr>, Vector<Instr>) }

fn called(instr: Instr) String? {
  case instr {
    .Call(name) => .Some(name),
    _ => .None,
  }
}
```

Numbers and strings need a `_` in any case, as they cannot all be written out. In a tuple such as `(a, b)`, a `_` for all
pairs that do not fit is right as well, if they are an answer and not forgotten.

## An answer for each variant: write them out

If most arms do something of their own, the rest is a list of decisions and not "everything else". Write it as one:

```tw
type Stmt = { Let(String, Int), Return(Int), Break, Comment(String) }

fn leaves(stmt: Stmt) Bool {
  case stmt {
    .Return(_) | .Break => true,
    .Let(_, _) | .Comment(_) => false,
  }
}
```

Nobody has to type the list. In an editor, "write out the variants" on the `_` of an arm puts the variants there that it
stands for, and the program does the same as before. Without an editor, `twk fix FILE:LINE` does it.

A sign that `_` is wrong here: you can say what it stands for ("the ones without anything inside") and the type cannot. A
`_ => error("..")` is no way out. It only tells when a program runs into it.

## The same question in several places: one flat enum, sorted once

This is the normal way for an enum with many variants. It stays one flat list, as somebody always needs all of it: a parser, a printer,
a table. But most of the others ask the same few questions again and again: what is inside, is it a literal, can it stop the program. Let **one** function without `_` answer for all variants, with a small type that has the answers, and let all
others ask that one:

```tw
type Instr = { Push(Int), Add, Call(String), Loop(Vector<Instr>), Branch(Vector<Instr>, Vector<Instr>) }

/// The instructions inside of `instr`.
fn inside(instr: Instr) Vector<Instr> {
  case instr {
    .Push(_) | .Add | .Call(_) => [],
    .Loop(body) => body,
    .Branch(yes, no) => yes.concat(no),
  }
}

fn calls(instr: Instr) Vector<String> {
  case instr {
    .Call(name) => [name],
    _ => inside(instr).flat_map(calls),
  }
}
```

`calls` may use `_` now: it only asks about one variant, and nothing that is inside of a new one gets lost.

The answer can have parts too. `refs` in `boot/compiler/codegen/refs.tw` turns each instruction into one of a few `Refs`, such
as "calls this function" or "has these bodies". What goes over the instructions goes over `Refs` and writes those out, so a new
*kind* of answer is asked about everywhere, while a new instruction is asked about once.

Two things make it work:

- The sorting function has no `_`. With one, all others trust an answer that nobody has given.
- It stands next to the enum. Somebody who finds no such function writes the walk again.

### When a part of the program only handles some of them

Then the answer can be a smaller enum, so that the function for a group cannot even be given another variant, and its `case` needs
no `_`:

```tw
// The one flat list, for everybody.
type Action = { Quit, OpenConfig, NewWindow, ScrollLines(Int) }

// What a part of the program can do.
type AppAction = { Quit, OpenConfig }
type TerminalAction = { NewWindow, ScrollLines(Int) }
type Scoped = { App(AppAction), Terminal(TerminalAction) }

// The only place that sorts.
fn scoped(action: Action) Scoped {
  case action {
    .Quit => .App(.Quit),
    .OpenConfig => .App(.OpenConfig),
    .NewWindow => .Terminal(.NewWindow),
    .ScrollLines(n) => .Terminal(.ScrollLines(n)),
  }
}

fn perform_app(action: AppAction) String {
  case action {
    .Quit => "quit",
    .OpenConfig => "config",
  }
}

bound: Vector<Action> = [.Quit, .ScrollLines(3)]

for action in bound {
  case action.scoped() {
    .App(a) => println(perform_app(a)),
    .Terminal(_) => println("for the terminal"),
  }
}
```

A new variant of `Action` does not compile until `scoped` says where it belongs. If it gets a variant in `AppAction`, `perform_app` has to
handle it. The price is that its name is written in both types and in `scoped`.

The idea is from Ghostty, where the parser of the configuration needs all actions and the rest only its own:
[subsets of tagged unions](https://mitchellh.com/writing/zig-comptime-tagged-union-subset). There, Zig derives the smaller types at
compile time. In Twinkle they are written by hand.

## An enum in an enum: seldom

`type Action = { App(AppAction), Terminal(TerminalAction) }` needs no sorting function, and no name twice. It costs more than it seems:

- Every pattern and every construction gets longer, also for those who do not care about the groups: `.App(.Quit)`.
- A variant that moves to another group breaks all its users. In the flat way, only `scoped` and the code for the two groups change.
- An enum can be nested by one question only. Several sorting functions can ask several questions of the same flat list.

So it is worth it if there is only one division, it will stay, and nearly everybody who uses the type begins with it. If in doubt, stay
flat: a sorting function can be added at any time without changing a user.

## Finding the places

After you have added a variant, the compiler lists each `case` that lacks it. "Add missing arms" in an editor, or
`twk fix FILE:LINE`, writes an arm for it.

"Find references" in an editor, at the **declaration** of a variant, also lists the patterns that take the variant without its
name: `_`, or a variable. Before you add a variant, ask at the one that is most like it. At a use of a variant, the search lists only
where its name is.
