# When should Twinkle infer who cleans up?

An independent case for the [permissive trial](resource-experiment.md).
This is a comparison of research designs. Today the programmer frees a
[manual buffer](buffer.md).

## The strongest argument for inference

Suppose `pick` returns its input, `visit` reads it and both are ordinary
imported functions.

```tw
source := acquire(2)
alias := helpers.pick(source)
helpers.visit(alias)
source.inspect()
```

Tracking the origin through calls lets the compiler accept a consuming
`visit` when the caller has no further use for the resource. A maintainer
can move a finalizing step into a helper without migrating those callers.
It also works through a generic identity and a record projection in the
tested subset. The compiler must know which acquisition to detach even
when it cannot see any later read. A validity check could protect a read
but could never tell cleanup which duty to cancel.

A better case than a final read is an accumulator that usually reuses its
storage and occasionally replaces it. Here is the form exercised by
[`fallible_encode`](../../experiments/resources/boot/fixture.tw).

```tw
w.buf = try helpers.resize_policy(w.buf, w.len + 1, fail and w.len == 2)
w.buf.put(w.len)
w.len = .inc()
```

In place of explicit handoff on every iteration, an exit still closes
the current backing at the original registration position. Old aliases
keep pointing at their original allocation. A preserving error means the
old allocation is available for retry. A consuming error must cancel
cleanup even on a failed `try`. The existing tag selects the arm, provided
each tag has a single known policy. A success without growth still requires
a conservative analysis of old aliases. The pass checks the loop again
after possible invalidation. Its [stored result restriction](resource-experiment.md#limit-of-this-result)
illustrates the price. A delayed second match must never refresh the
position from an outdated payload.

This idiom also fits a streaming decoder that expands a scratch arena on
demand and a library that replaces a native session during renegotiation.
These are proposed applications. Neither requires a general facility if a
provider can hide storage, offer independent outputs and document what
happens on failure. A stable writer changes the meaning of saved copies
when both copies follow the same mutable backing. It cannot expose a raw
permanent window into replaceable storage.

## A harder case for a strict design

Consider choosing an authenticated connection, then opening a second
independently chosen connection before copying. This sketch assumes a
factory can deliver a selected local on success.

```tw
fn connect(hosts: Vector<String>) Result<Connection, Fault> {
  for host in hosts {
    case open(host) {
      .Err(_) => continue,
      .Ok(c) => {
        if authenticated(c) {
          return .Ok(c)
        }
      },
    }
  }
  .Err(.Unavailable)
}

src := try connect(readers)
dst := try connect(writers)
try copy(src, dst)
```

Failed attempts must release **before** trying the next host. A selected
connection must survive the arm, iteration and function. The first winner
must close if the second search fails. Returning only direct calls to
`open` cannot express validation after acquisition. One outer group for
all attempts can exhaust descriptors. An inner group per attempt closes
the winner too. A callback taking the rest of the program works, at
the cost of nesting both searches and distinguishing a failed copy from
a reason to retry the search.

The permissive trial does **not** implement this whole program. It already
knows how to select one of several local origins for a direct return,
and separately how to discriminate certain fallible replacements. More
useful than inferring consumption would be a visible fresh-result boundary
that can verify one local origin on each success exit, keep it live during
remaining defers, and deliver its cleanup to the caller. No input can win.
Try the provider alternative first, with an operation that validates and
publishes only a winner. Test the case where the validation predicate is
chosen by the application and may reenter the provider.

## Change only the imported module

Run from the repository root.

```sh
python3 experiments/resources/compiler/run.py evolution
python3 experiments/resources/compiler/run.py main
```

The [evolution probe](../../experiments/resources/compiler/evolution.tw) adds
the caller above to the compile-only `borrowed` fixture in memory. Each
edit starts from the original query store and uses the unchanged trial
pass on specialized ANF. The last-use control removes the final read
as well. The probe checks acceptance and reasons, without running these
guests. The original driver checks growth and failure edits including
executed traces. In all cases the ordinary Twinkle signatures still
type-check.

| Imported edit | Measured permissive outcome | Proposed ordinary borrowing rule | Provider or manual alternative |
| --- | --- | --- | --- |
| Read through `identity(r)` | Accepted before and after | Allowed, no API change or caller review | Same |
| Replace read with `r.dispose()` | `borrowed: stale alias` on reuse. Accepted without that read | Reject at release in the helper, even at last use. All callers retain the lifetime promise | End a lexical block. A manual consuming API needs separate review of every alias |
| Change `pick` from `r` to `provider.acquire(2)` | `borrowed: unknown call` | A live fresh return needs a visible factory API. Reject a direct dying local at its return | A group can supply fresh storage with its own lifetime. Expose the group if the caller must choose that lifetime |
| Save a reading closure in a module cell | `borrowed: unknown call` | Allow checked retention in one task. Original remains usable. A later callback may encounter expiry | Forbid retained raw access without a manual release and completion protocol |
| Prefix becomes growth behind forwarding helper | Original read goes from accepted to stale. Checked caller still runs and observes expiry | Reject replacement in the helper. Separate borrowing from making a new allocation | A provider can replace private backing if no published access is invalidated |
| Resize starts consuming on error | The original error-arm read becomes stale. Failed `try` trace changes from `+1 exit -1` to `+1 -1 exit` | Both versions already replace on success. Reject both at their implementation. A borrowing preparation must preserve on **every** outcome | Keep consuming errors behind a distinct manual API or preserve the public identity inside the provider |

An unknown call reports a limitation of the analysis. In particular
[`summaries.tw`](../../experiments/resources/compiler/summaries.tw) begins
with an input origin for `pick(r)` and requires an empty state for an
acquisition. It cannot represent both the live input and an independent
fresh result. It also lacks a protocol for closure storage. Neither
diagnostic establishes that the edited program would be unsafe.

Under permissive inference, callers and wrappers must be rechecked when
the inferred summary changes. A linked pass can recompute it. Separately
compiled modules would need a versioned public summary or conservative
rejection. Publishing and freezing that summary buys local reasoning
again, but now every API needs a vocabulary for origin, projection,
replacement and failure. An ordinary function type would also need to
distinguish effects for indirect calls. Twinkle's [capability records](traits.md)
make that a particularly broad cost.

## Recommendation

Keep the origin analysis where the program **asks to transfer**. For
ordinary calls forbid invalidation, including through indirect calls,
and let checked aliases escape. A checked handle result alone promises
no particular remaining lifetime. Changing an alias return to a value
read from an expired cache can still affect callers even though **their
input remains live**. If a public result must remain live with a specific
input, require a verified provider guarantee or a separate explicit
dependency. Detecting a direct dying local does not prove such a promise.

A registered factory must retain its status across exports. Under
[functions as values](../spec.md#78-functions-as-values), passing a
factory as an ordinary function, including a bound method, would erase
the caller's registration rule. Reject that conversion until there is
a demonstrated need for a first-class factory. A closure that calls the
factory internally still owns its own lexical cleanup.
