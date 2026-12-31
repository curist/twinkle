# Waiting for several channels at once

**Status: first draft.** Nothing here is decided or built. The author likes the direction, a function and not syntax. The exact design, so names, types and rules, is to be worked out in more rounds. The examples show an idea, not an interface to rely on.

## The form

`Channel.select` waits until one of several things can happen, does exactly this one, and gives what its function returns.

```tw fragment
type Event = { Work(Job?), Stop, TimedOut }

for true {
  case Channel.select([
    jobs.on_recv(fn(job) { Event.Work(job) }),
    stop.on_recv(fn(_) { Event.Stop }),
    time.after(5000, fn() { Event.TimedOut }),
  ]) {
    .Work(.Some(job)) => run(job),
    .Work(.None) => break,
    .Stop => break,
    .TimedOut => return .Err("no job for 5 seconds"),
  }
}
```

`select` says what happened, and `case` what to do about it. So `break` and `return` need no rules of their own, and the compiler checks that every event is handled.

## Channels of different types

Each channel keeps its own type. Its function turns what came into the type that all arms share:

```tw fragment
fn on_recv<A, T>(ch: Channel<A>, f: fn(A?) T) Arm<T>
fn on_send<A, T>(ch: Channel<A>, value: A, f: fn(Result<Void, SendError>) T) Arm<T>
fn after<T>(ms: Int, f: fn() T) Arm<T>          // in @std.time
fn select<T>(arms: Vector<Arm<T>>) T
fn select_now<T>(arms: Vector<Arm<T>>) T?       // .None if nothing is ready
```

`A` is not in `Arm<T>`, so arms of a `Channel<Job>` and a `Channel<String>` fit into one list. Nothing is cast, and no arm can get a value of another one.

Channels of one type often need no enum. With a list of any length:

```tw fragment
(i, n) := Channel.select(collect ch, i in workers { ch.on_recv(fn(n) { (i, n) }) })
```

## Rules

- **An arm does the same as the call it is named after.** `on_recv` gives what `recv` gives, so `.None` for a channel that is closed and empty. `on_send` gives what `send` gives, so `.Err(.Closed)`. A closed channel is therefore always ready. That makes
  closing a channel a signal to everyone who waits for it, as in Go.
- **Exactly one arm happens.** The others take no value, send none, and leave nothing behind.
- **The function runs after the choice**, in the task that called `select`. It may wait or fail like any other code.
- **Values to send** are computed when the list is made, like all arguments.
- **If several arms are ready, one is chosen at random**, so that a busy channel cannot keep the others from their turn. Builds for tests, and Wasm, use a fixed start for the random numbers, so a run can be repeated.
- **The same channel may be in several arms.** One value goes to one of them. A `select` never receives what it sends itself.
- **An empty list is an error**, because it would wait for ever.
- **A `select` that nothing can wake** is a deadlock and is reported like one. One with `after` is not.

## How it waits

The task puts one entry into the queue of each channel, all with the same mark "already chosen". Whoever comes to a channel first sets the mark and takes the entry. Entries with a mark that is set are passed over, and the task removes its own when it goes on. Looking for a
ready arm and putting in the entries happen under the lock of the scheduler, so nothing can come in between, also if both sides are in a `select`. On Wasm there is one thread, and the same steps need no lock.

## Why not syntax

- `break` in a `select` would have to leave either the `select` or the loop. In Go it leaves the `select`, which surprises many.
- A list whose length is known only at run time does not fit into it.
- It would be a word more in the language and in all tools. It can still be added later, on top of this.

**What the function costs:** the enum has to be named in the arms (`Event.Stop`), and each call makes a few objects. The tests count them.

## To decide

Everything above is open. These points matter most:

1. Whether `on_recv` gets `A?`, as above, or only `A`. With `A`, a closed channel would need a rule of its own: never ready, which hides that a source has ended, or an error. Proposal: `A?`.
2. The names `on_recv`, `on_send`, `select_now` and `Arm`.

## Order

First the design is agreed on with the author. Building starts after that, and after the scheduler for several threads is merged: the rules as tests with whole programs on both backends, then Wasm, then native, with deliberate mistakes: two arms happen, a losing arm keeps its value, an entry stays behind.
