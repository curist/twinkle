# Hover answers from the last check while a file has errors

**Status: done.** Built as planned, except:

- `Checked` also has the comments on all modules and their types from the time when the check was last
  found to be right (`docs`). Without them, a removed `use` lost the comment on its module as soon as no
  program had that module any more, and a type could show an old definition with a new comment.
- A diagnostics run that a new edit ended early does not drop last checks: it may not have come to all
  programs, and the last check of a file with errors would not come back.
- `keep_modules` goes over `docs.keys()` and `checked.keys()`.
- The token under the cursor is found by binary search, since the fallback needs two of them.
- The other requests are compared in the suite with a server that has no last checks.

Known limits: in a block of changed lines without an unchanged line between them, only the start of the
first and the end of the last line can answer. Right after an edit that breaks the syntax of an import,
an importer that was not edited still has a current check, so that check answers.

Hover gives nothing in a whole file while that file has a parse or resolve error, and in the importers
of a module with a type error. It should show the last known types instead. This is for hover only:
diagnostics, completion, definition, references, rename and tokens must not change.

## Rules

- Expression ids differ between parses. Never read an old `CheckResult` with a newer tree or a newer env.
- If the current text has a check result, today's path answers, also when it finds nothing.
- An answer needs the hovered token and the resulting range to lie completely in one unchanged stretch.
  `foo` made into `foob` gives nothing; `good` in a freshly typed `good(` answers.
- Old answers are not marked. A file that was never checked without such errors gives nothing.
- A check that found type errors counts as a good state, as today.

## Store

In `boot/compiler/query/cache.tw`:

- `ParsedModule` gets `source`, so that a tree cannot be paired with the wrong text.
- `pub type Checked = .{ parsed: ParsedModule, typed: checker.CheckResult }`, and `Store.checked: Dict<String, Checked>`.
- Written in `put_typed`, which takes the `ParsedModule`. If `typed[m]` exists, `checked[m].typed` is that value.
- `Hidden` carries its `Checked`, and `get_published` restores it. `hide` must not take the tree from
  `store.parsed`: the file may have been edited while its import was broken.
- Kept by `hide`, `clear_resolved/typed/lowered...`, `note_source_hash` and `invalidate_changed_module`.
- Dropped by `clear_module` only. `keep_modules` must also go over `checked.keys()`, because
  `note_source_hash` may have removed the `parsed` entry already.

## Query

`hover()` splits into the fallback and `hover_in`, which is today's path. The fallback takes the token at
the cursor from the new text, maps it to the old text, replaces both `snap.parsed` and `snap.typed` with
the kept pair, passes the old source, and maps the resulting span back. `imported_module_doc` reads
`snap.parsed`, so replacing only `typed` would mix two trees.

## Text mapping

`boot/lib/text/text_diff.tw`: `same_text_around(old, new, start, end)` gives the unchanged stretch around
a token. First the common prefix and suffix in bytes; otherwise a line diff between them (Myers, at most
200 changed lines), with prefix and suffix again inside a changed block. Over the limit it gives nothing.
One region from first to last difference is not enough: an unresolved `use` at the top and an edit at the
bottom would silence the file.

## Tests

A new suite `last_hover_suite.tw`, through `server_core`, checking content and range before and after the
next check:

1. Mixed ids: `a := 1`, `b := "s"`, `c := [a]`, then `z := 2.5` on top and `y := good(` below. `a` is
   `Int`, `b` is `String`, `c` is `Vector<Int>`, `z` gives nothing.
2. Each kind of error: parse error, missing annotation, undefined type in a signature, unresolved `use`.
3. Two distant edits; a name between them answers.
4. Changed tokens and a line commented out give nothing; the name before a fresh `(` or `.` answers.
5. An import with a type error, with a parse error, and removed; the importer also edited meanwhile.
6. The import repaired with another type: the new type shows.
7. A type changed in the import while the importer has an error: the old definition shows.
8. Text outside ASCII before the position, and an edit between characters that share leading bytes.
9. Docs come from the old text.
10. Hide and restore: check A, break the import, change A to B, repair the import with a type error in B,
    go back to A, break A. The answers come from A.
11. An import cycle with a type error in one member.
12. A file that is broken when first opened gives nothing.
13. Only a type error: the same answers as before.
14. The other requests give the same answers as before in 2 and 5.
15. After a check that stopped midway.

`boot/tests/replay_edits.tw` skips files without a current check result, so the edit fuzzer would not see
the fallback. It has to remember the server and text of the last good state of each file and compare the
shifted answer for places outside the difference. Prove the comparison with planted mistakes. Do not
loosen what it checks now.

Measure hover in `checker.tw` before and after, and memory with `boot/main.tw` open.
