# Names of parameters in a library

A call can name its arguments (`docs/spec.md`, §7.1), so the name of a parameter is part of what a library offers. To change it later breaks programs. How functions are named is in
[api-conventions.md](design/api-conventions.md).

1. **The same thing has the same name everywhere.** This counts more than the other rules. An index is `index`, what goes into a collection is `value`, and a question is `pred`.
2. **A short name stays if it is a convention in several other languages and there is nothing to confuse:**

   | Name | For |
   | --- | --- |
   | `f` | A function: `map(f)` |
   | `pred` | A function that answers with a `Bool`: `filter(pred)` |
   | `n` | A number, and how many, where the function tells of what: `take(n)`, `add_days(n)` |
   | `a`, `b` | Two of the same kind: `min(a, b)` |
   | `x`, `y` | Numbers in mathematics: `atan2(y, x)` |
   | `s`, `xs` | A text, a vector |
   | `sep`, `init`, `err` | What stands between, the start of a fold, the value of `.Err` |

   A receiver can be shorter still, as `d` for a `Dict`, since a call with a dot does not name it.

   `xs` and `x` are for code that does not know what is inside, like `map` and `join`. Where that is known, its name is better: `names`, `tokens`, `lines`.
3. **A word where arguments can be confused at the call, or where it tells a unit:** `old` and `new`, `start` and `end`, `min` and `max`, `key` and `value`, `timeout_ms`, `max_bytes`.
4. **No short form of your own.** Write `decoder` and not `da`, `replacement` and not `repl`.

A `Bool` among other parameters always needs a good name: `references_to(snap, target, include_declaration: true)`. Options belong into a record whose fields have defaults (§4).

The names in the tables of [API.md](API.md) have to be those of the library. `make test TEST=docs` compares them, and `python3 tools/checks/api_names.py --fix` writes them.

Which languages were read for this is in [named-arguments.md](design/named-arguments.md#names-in-the-library).
