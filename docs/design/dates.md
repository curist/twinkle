# Dates and Times

> **First draft.** It is built as it is written here, and the author will refine it. Names and choices may change. The section
> [Open](#open) has the choices that are most worth a second look.

A program that asks for the date, stores it, or answers with it needs a few small things: a moment, a day, and a time of day. They are
different things, so they are different types, and going from one to another is a call that says how.

| Module | Type | What it is |
|---|---|---|
| `@std.time` | none | A stopwatch, and waiting. It says how long something took, and never which day it is |
| `@std.timestamp` | `Timestamp` | A moment. It is the same everywhere on earth |
| `@std.date` | `Date` | A day of the calendar, such as a birthday. It has no time and no zone |
| `@std.date.weekday` | `Weekday` | Monday to Sunday |
| `@std.time_of_day` | `TimeOfDay` | What a clock on the wall shows. It has no day |

```tw fragment
now := timestamp.now()
println(now)                                       // 2026-12-31T07:52:10.123Z
today := now.utc_date()
println("${today}, a ${today.weekday()}")          // 2026-12-31, a Thursday
println(today.add_months(2))                       // 2027-02-28
due := date.parse("2027-01-15")                    // Result<Date, String>
```

---

## Decisions

### One type for each thing

A `Timestamp` is a number of milliseconds since 1970, and a `Date` is a number of days since 1970. Both numbers are hidden, since a program that
sees a number adds to it, and then nobody knows of what. The numbers go in and out through functions with `unix` in their name.

`Date` keeps a count of days and not three numbers. So comparing, adding days and the distance of two days are plain arithmetic, and a day
that does not exist cannot be made. Year, month and day come from it with a formula, without a table and without a loop.

### Nothing takes a time zone in silence

There is no local time zone here. What goes from a moment to a day or back has UTC in its name: `utc_date`, `utc_time`, `from_utc`. A program that
wants the day somewhere else cannot get the wrong one by accident.

### The calendar

The Gregorian calendar, also for the days before somewhere used it (proleptic). This is what ISO 8601, and the libraries that we looked at, do. Months
count from 1, and a week begins on Monday.

**Years go from 1 to 9999.** These are the years that the standard formats can write with four digits, so every value has a text and every text comes back. A
`Timestamp` goes from the first to the last millisecond of these years.

### What is outside of the range

- What makes a value from outside data gives a `Result` with a message: `new`, `parse`, `from_unix_ms`, `from_unix_days`.
- Arithmetic that leaves the range stops the program with a message: `add_days`, `add_months`, `add_years`, `add_ms`. It never wraps. As with
  dividing by zero, that is a mistake in the program ([api-conventions.md](api-conventions.md)), and a `Result` for the year 10000 would be in the way
  of every sum. If the number to add comes from outside, `d.to_unix_days().checked_add(n)` gives an `Option`, and `date.from_unix_days`
  a `Result`.

### Adding months

31 January and one month is the last day of February. A step that lands on a day that the month does not have goes to its last day. So two steps of one month may
give another day than one step of two: take `start.add_months(n)` for a series, and not one after the other.

### Milliseconds

They are what the rest of the library has, and what a browser gives. `parse` takes more digits, as many servers write them, and leaves out what is below a
millisecond. So a text never comes out later than it was.

### No leap seconds

A day has 86400 seconds, as for every system that counts from 1970. The second `:60` is refused, with a message that says so. The next moment and the one
before would both be a guess.

### Text

`to_string` writes one form, and always three digits after the second, so that texts sort as their moments do. `parse` is strict: it takes what RFC 3339
describes, or what an `<input>` of a browser sends for a date or a time, and nothing else. It never traps, whatever the text is.

| Function | Takes |
|---|---|
| `date.parse` | `2026-01-31` |
| `time_of_day.parse` | `07:52`, `07:52:10`, `07:52:10.123` |
| `timestamp.parse` | `2026-12-31T07:52:10Z`, with or without a fraction, with `Z` or an offset such as `+02:00`. `t` and `z` too, as RFC 3339 says |
| `timestamp.parse_http` | `Thu, 31 Dec 2026 07:52:10 GMT`, only with the right day of the week |

An offset is used to find the moment, and is gone afterwards.

### The clock

`timestamp.now()` is the only function that asks for anything. All others only compute, so a function that takes a `Timestamp` as an argument can be tested with
any of them. The host function is `twinkle_runtime.unix_ms` ([host-abi.md](../internals/host-abi.md)).

---

## What we took, and from whom

| From | What |
|---|---|
| `java.time`, Joda-Time | A type for each thing. The last day of the month when there is no such day. Monday is 1 |
| Temporal of JavaScript | The same split again, and no function that takes the local zone without being asked |
| jiff for Rust | A range that is written down, and errors instead of wrapping |
| gleam_time | How little is enough: a moment, a calendar, and no database of time zones |
| Howard Hinnant, [chrono-Compatible Low-Level Date Algorithms](https://howardhinnant.github.io/date_algorithms.html) | `days_from_civil` and `civil_from_days`, with a year that begins in March |

And what we left there:

- **`Date` of JavaScript** has months from 0, the local zone unless one asks for UTC, and a parser that guesses.
- **`datetime` of Python** is one type with and without a zone, and comparing the two fails while the program runs.
- **`time` of Go** describes a format with an example that one has to know by heart.
- **`strftime`** and its letters: every program reads them up again.

---

## Left out for now

- **Time zones.** Offsets of a zone change with the laws of a country, so they need a database that is updated. Proposal: a module `@std.time_zone` of its own, that
  asks the host (`Intl` in JavaScript, the files in `/usr/share/zoneinfo` natively) for the offset of a zone at a moment. `Timestamp` and `Date` stay as they are.
- **A `Duration`.** The whole library takes milliseconds as `Int`, and a type only here would need a conversion at every `sleep` and every timeout. Proposal: decide
  it for all of the library at once.
- **Other formats.** A program can put any text together from `year()`, `month()` and `day()`. Proposal: wait for programs that need more, then a
  function for each format that has a name, and never a language of patterns.
- **Names of months and days in languages.** `Weekday` has the English name for messages and for HTTP. Proposal: leave it to `Intl` in a browser, and to a package.
- **Loose formats**, such as `31/1/26`. Nobody knows which number is the month. The two old formats of HTTP dates, which RFC 9110 wants servers to read, are left out
  too: one has a year of two digits, whose meaning depends on today. A server that cannot read such a header answers as if it was not there, so it only sends more than it had to.

---

## Open

- Whether arithmetic outside of the years 1 to 9999 should stop the program, as now, or give a `Result`.
- Whether `parse` should also take a space in place of the `T`, as databases write it.
- Whether `TimeOfDay` should have arithmetic. It would have to say what comes after midnight.
