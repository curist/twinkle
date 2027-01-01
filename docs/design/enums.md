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
    .Return(_) => true,
    .Break => true,
    .Let(_, _) => false,
    .Comment(_) => false,
  }
}
```

A sign that `_` is wrong here: you can say what it stands for ("the ones without anything inside") and the type cannot. A
`_ => error("..")` is no way out. It only tells when a program runs into it.

## The same question in several places: sort once

Most enums with many variants are asked the same few questions again and again: what is inside, is it a literal, can it stop the
program. Let **one** function without `_` answer for all variants, with a small type that has the answers, and let all
others ask that one:

```tw
type Instr = { Push(Int), Add, Call(String), Loop(Vector<Instr>), Branch(Vector<Instr>, Vector<Instr>) }

/// The instructions inside of `instr`.
fn inside(instr: Instr) Vector<Instr> {
  case instr {
    .Push(_) => [],
    .Add => [],
    .Call(_) => [],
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

## Two groups from the start: an enum in an enum

If the groups belong to what is modelled, make them types. Then a function can take only the group that it knows, and has nothing to
leave out:

```tw
type WindowAction = { Close, Resize(Int, Int) }
type TextAction = { Insert(String), Delete }
type Action = { Window(WindowAction), Text(TextAction) }

fn in_text(text: String, action: TextAction) String {
  case action {
    .Insert(more) => text.concat(more),
    .Delete => "",
  }
}

fn after(text: String, action: Action) String {
  case action {
    .Window(_) => text,
    .Text(a) => in_text(text, a),
  }
}
```

An enum can only be split in one way, though, and each level is one more name in every pattern. So nest for a division that
most of the users of the type need, and sort with a function for the others. A variant that fits two groups is a sign for a
function.

This is the same idea as the
[subsets of tagged unions](https://mitchellh.com/writing/zig-comptime-tagged-union-subset) in Ghostty. Zig makes the smaller type at
compile time. In Twinkle it is written by hand, and an exhaustive `case` keeps the two together.

## Finding the places

"Find references" in an editor, at the **declaration** of a variant, also lists the patterns that take the variant without its
name: `_`, or a variable. Before you add a variant, ask at the one that is most like it. At a use of a variant, the search lists only
where its name is.
