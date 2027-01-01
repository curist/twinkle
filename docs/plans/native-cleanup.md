# Cleaning up the native backend

From a review of the whole C backend on 2026-12-30, at `27843f2a`. The design held: no fallback and no second path in
the core. The weak spot is agreements between two files that nothing checks. Several of them matter as soon as
there are several threads.

## The rule

What two sides have to agree on is written in one place, and the other side gets it from there. A check that compares two
numbers is only for what cannot be derived.

In Twinkle, the type checker should be what notices a mistake, before any test does:

- **Who may change a field** is a variant in `FieldDef`, and the same for globals. Whoever defines one has to choose, and
  a `case` without `_` makes each backend answer all of them. No list of names as text.
- **What an instruction contains** comes from one `case` without `_` (`refs.tw`). A new instruction then does not compile until
  somebody has said it.
- **What a value is in C** is a variant and not a letter such as `"r"`.

C cannot do that. So it gets what it shares with the compiler from one list, and as little as possible is written in C.

## Before several threads

| | What | Why | Fix | Before step |
|---|---|---|---|---|
| [x] | The size of the collector's state is compared with itself: `rest[37]` and the assert in `twinkle_heap.c`, while the real number is `state_size()` in `boot/collector/heap.tw` | One more word in `heap.tw`, and the collector writes over other data without a message | `create` in `heap.tw` reserves the memory itself and gives the address. No number in C, and none in the compiler | 6 |
| [x] | The type ids of the runtime are counted by hand: `TW_TASK` in `twinkle.h`, `first_of_program` in `type_ids.tw`, `offsets_of_tasks` in `collector.tw` | A type added in one place gets the id of another type | One list in `twinkle.h` with a line for each type, from which its id, name and layout come. The compiler counts the types of a program from 0, and C puts them behind those of the runtime. Clang finds the places of the references. No number in the compiler | any |
| [x] | `TW_RUNTIME_VERSION` goes up by hand, and nobody notices when it does not | C from an older `twk` passes the check and then fails in a strange way, or has wrong type ids | Hashes of the code that are made when the library is embedded, so there is nothing to forget. `--c-files` writes that of the compiler beside the C, and `twk` refuses another one. The version of the tables of calls is made the same way | any |
| [x] | Each pass over instructions is a walk of its own that ends in `_ =>` | A new instruction is skipped in silence: a lost tail call, or a function that is missing | `refs` in `boot/compiler/codegen/refs.tw` says for every instruction which instructions are inside, and which functions, types, globals and data it names. The passes go through `fold_refs`, and the linker stops at an instruction with names that it does not change | 4 |
| [x] | What threads share is a list of names (`shared_fields.tw`, `versions.tw`) | A new field or global that changes is a race, and no test fails | `writes` of `FieldDef` and `GlobalDef` in `wasm_ir.tw` says when it is written, in place of whether. Without an answer the compiler does not compile | 5 |
| [x] | Scheduler, collector and running thread are not separate in C | Nothing says which lock a variable belongs to, or whose stacks a collection has to search | `twinkle_tasks.c` is split. `tw_tasks` in `twinkle_scheduler.h` is what the scheduler's lock will protect, `tw_thread` in `twinkle_threads.h` what a thread owns | 6, 7 |

Done with it: the handler of faults only reads the state of a stack if it runs for one of our threads. It knows them by the stack that each gives to the handler.

## Any time

| | What | Fix |
|---|---|---|
| [x] | Errors when a program writes output are ignored: with a full disk it loses output and ends with 0. On V8 they are reported | One behaviour, checked in one place, with tests for a closed pipe and a full disk |
| [ ] | `boot/lib/native/build.tw` searches the text of a C file to find out whether it has positions | A field in `CFile`, and a word in `files.txt` |
| [ ] | `eq_record` is worked out from the instructions of its Wasm version | The runtime module gives a list of types and comparisons, and both backends write their form of it |
| [ ] | Choices that nobody uses: `TW_DEBUG_ABORT`, the `#ifndef` around `TW_LEAST_ALLOWANCE`. Hidden ones: `TWINKLE_C_MISSING_HOSTS_TRAP`, `TW_TOUCH_MB` | Remove the first two, list or remove the others |
| [ ] | Written twice: decoding of UTF-8 in `twinkle_host.h`, names of registers in `twinkle_stacks.c` and `twinkle_trace.c`, sizes of blocks and type ids as bare numbers, the rule for the emulator in two tests, `copy_of_runtime` in `system_check.py` | One place each |
| [ ] | `docs/design/native-backend.md` begins with "Nothing here is built" | Say what is |
| [ ] | A native test program that calls `proc.exit(0)` ends before its other tests, and this looks like success. On Wasm `twk test` notices it | It comes with a native `twk test`, for example with an `exit` of its own in the build for tests, as the host has on Wasm. The program and `@std.proc` know nothing of it |
| [x] | With clang's thread sanitizer, a signal can come while the sanitizer changes or destroys its own fiber (`give_turns`, `run_task`). Then it fails a check of its own and waits for itself forever | Signals wait during these calls in such builds. Whoever runs such a build by hand gives it a limit of processor time, as `check.limited` does |

**When the lint rule `inherent-calls` leaves calls within a module alone** (branch `std-http`): write these as plain calls again where they are called, as no
value stands out in them. The rule rewrote them at the time.

- [ ] `mono_eq`, `vec_phys_eq`, `merge_name_refs`, `merge_ident_spans`, `newest_first`
- [ ] Look at the others with two or more parameters of one type, and judge each by how it reads: `both_parts`, `location_after`, `shares_diagnostic`,
  `add_pass_timing`, `emit_wasm_buf`, `if_break`, `take_checks`, `take_over_checks`, `both`, `chooses`, `plus`, `common`, `union`. Calls from another module stay methods, as the rule says

**When `named-arguments`, `inlining` and `int-overflow` are merged**: walks that still say themselves what is inside, and end in `_`. See
[enums.md](../design/enums.md). They were left alone because these branches change the files.

- [ ] `checker.tw`: `subst_vars` and `contains_meta` are copies of those in `mono_type.tw`. `contains_type_var` is `contains_var` in `type_util.tw`. `occurs` is `any_part`
  with a case for a variable. `type_as_written` is `map_parts` with a case for a function that never returns. `zonk_with_meta` also gives back whether something is open; it runs for every type,
  so count its instructions.
- [ ] `resolver.tw`: `reach_type` can use `type_parts` once that is in `mono_type.tw`, next to the type. Today it would make `resolver.tw` and `type_util.tw` need each other. The
  move changes an import in `checker.tw`.
- [ ] `codegen/emit.tw`: `op_ends_in_self_call` and `match_else_if_frame` list the operations with bodies.
- [ ] `codegen/linker.tw` and `codegen/share_locals.tw` go over instructions without `refs.tw`.

These stay as they are:

- **They run for every operation in every round of the optimizer**: `const_fold.tw`, `copy_prop.tw`, `dead_let.tw`, `has_defer` in `defer_elim.tw`, the walks in `anf_analysis.tw`, and `push_op_children`
  in `emit/helper_collectors.tw`. With `bodies`, or a function that gets a closure for each body, the phase `optimize` needed 5 to 8 % more instructions: a vector for each branch, and a call
  through a closure where a direct one returned two values without an allocation. They name every operation instead, so the compiler reports a new one.
- **They need more than the bodies**: `local_monos.tw`, `slot_assign.tw` and `bound_locals` also bind the variables of each arm, `branch_simp.tw` and `elim_op` in `defer_elim.tw` treat
  a loop in another way than a branch, and `runtime_ownership.tw` goes through the program backwards.

Some of the second kind end in `_`, so nothing reports a new operation with bodies there. Find the references of `ALoop` to see where.

After `std-net` and `calling-c`: host functions are in a header that each C file compiles again, because the runtime does
not know what a string is. With fixed ids for strings, byte arrays, arrays and variants they become ordinary C files,
one for each area.

With `TW_GC_CHECK`, `fill_dead` in `boot/collector/check.tw` writes over all dead memory at every collection, also what it has written over before. In a program with a few MB of dead memory that is most of the time of a
run that collects often. It should only write over what has died since, which the collector has to know for that. Until then, tests in this mode keep their values small.

## Not worth it

- Records instead of numbered words in `heap.tw`: the collector may not make objects.
- An unwinder instead of tables of calls: it brings back differences between systems.
- Thread-local variables instead of `TW_STATE`: clang may keep their address while a task moves to another thread.
- Generating the lists of registers or host functions: clang already reports a name that is missing.
