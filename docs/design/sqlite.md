# SQLite

**Status: built, as [examples/sqlite](../../examples/sqlite).** It is the first real use of [calling C](calling-c.md), and follows the style of [web.md](web.md). The guide for modules like this one is
[Using a C library](../calling-c.md).

It does not belong in `@std`, which has no bindings to one product (see [stdlib.md](stdlib.md)). It is an example, a module that a project can copy. It works in
native programs only.

## What it looks like

```tw fragment
use sqlite
use sqlite.{Database, SqlError}

type Note = .{ id: Int, title: String }

fn add(db: Database, title: String) Int!SqlError {
  done := try db.run("insert into notes (title) values (?)", [.Text(title)])
  .Ok(done.last_id)
}

fn notes_after(db: Database, id: Int) Vector<Note>!SqlError {
  db.query("select id, title from notes where id > ?", [.Integer(id)], fn(row) {
    Note.{ id: row.int("id"), title: row.text("title") }
  })
}

fn add_both(db: Database, a: String, b: String) Void!SqlError {
  db.transaction(fn(tx) {
    _ := try add(tx, a)
    _ := try add(tx, b)
    .Ok
  })
}
```

## The interface

```tw fragment
pub type Value = { Null, Integer(Int), Real(Float), Text(String), Blob(Vector<Byte>) }
pub type SqlError = { Busy, Constraint(String), Cancelled(String), Other(String) }   // has `to_string`
pub type Changes = .{ rows: Int, last_id: Int }
pub opaque type Database
pub opaque type Row

pub fn open(path: String) Database!SqlError        // ":memory:" for one without a file
pub fn close(db: Database) Void
pub fn run(db: Database, sql: String, args: Vector<Value>) Changes!SqlError
pub fn script(db: Database, sql: String) Void!SqlError            // several statements, no arguments
pub fn query<T>(db: Database, sql: String, args: Vector<Value>, make: fn(Row) T) Vector<T>!SqlError
pub fn transaction<T>(db: Database, work: fn(Database) T!SqlError) T!SqlError

pub fn int(r: Row, name: String) Int               // also `float`, `text`, `bytes`
pub fn get(r: Row, name: String) Value             // for what may be null
```

- **Everything but `open` is a method,** as [stdlib.md](stdlib.md) wants it: `db.query(...)`, `row.int("id")`. `Database` and `Row` share no name of a function, so one module is enough.
- **Rows are values.** A query is read completely before `make` sees the first row. Nothing stays open, and nothing changes while the caller looks at it. A result that is too large for that
  is read in parts, with `limit`.
- **Values are always apart from the SQL text,** so nobody builds SQL out of input by accident. Every call has the list, also when it is empty.
- **`last_id` comes with the change that made it.** Asked for later, it could be the one of another task.
- **Statements stay inside.** They are prepared once and kept for the next use of the same text, and `close` ends them. A program that puts values into its SQL would get more and more of
  them, so all are ended when there are a hundred.
- **`float` also takes a whole number,** because SQLite stores 3.0 as 3 in a column declared `numeric` or `decimal`. Otherwise the value would decide whether a program works.
- **`run` and `query` take one statement.** SQLite would leave out the others without a word, so more than one is an `Err`.
- **`Err` is what the data or the world can cause,** an error is a mistake in the program: a wrong name of a column, `int` for a column with text or null, or a closed database.
  SQL that is wrong is an `Err` with the message of SQLite, since it may come from outside.

## Transactions

- `work` gets a `Database`, so functions like `add` work inside a transaction and outside.
- `.Ok` commits, `.Err` rolls back. To give up without an error of SQLite, return `.Err(.Cancelled("why"))`.
- An error in `work` rolls back, and goes on as an error afterwards. For that `work` runs in a task of its own, because `defer` does not run after an error.
- It begins with `begin immediate`. With a plain `begin`, a transaction that reads first and then writes can get `Busy` at once if another program writes, without the 5 seconds. The price is that
  a database that may only be read has no transactions.
- `begin` in the SQL of a program is an error, unless the same script ends the transaction. The changes of other tasks would become part of it.
- SQLite can roll back everything by itself, for instance when the disk is full. After that, everything in `work` is an `Err`, and so is the whole transaction.
- A transaction inside another one is a savepoint: if it fails, the outer one can go on.

**Tasks take turns.** All of them share one connection, and `work` may wait in the middle, for instance for a call to another server. Without turns, the changes of other tasks would become
part of the transaction. So each operation waits until no transaction runs, with a channel for one value. A long transaction holds up everybody: keep slow things out of it.

**`db` inside of `work` would wait for itself.** Only `tx` may be used there. The module cannot tell this from another task that waits its turn. A program in which nothing else runs ends with
an error, but a server would wait forever. If this turns out to happen, a limit for waiting is the way out.

`make` and everything else that belongs to the caller runs after the turn is given back, so an error there cannot leave the database locked.

## What it needs from C

Pointers, `out`, strings, `Buffer` for blobs and for text with a length, and a small C file for `SQLITE_TRANSIENT`, a cast that has no counterpart in Twinkle. A call that waits for the disk or
for another program (`Busy` after 5 seconds) holds up only its own thread, as long as others are left.

`[c]` names `sqlite3` of the system, or the one C file that SQLite is published as, for programs that shall run anywhere. That file is not kept in our repository, and
the example was not tried with it yet. On Linux, the SQLite of the system needs `CC=clang`: with zig, a program has a C library of its own.

## Tests

`tools/native/sqlite_check.py` runs them, and puts mistakes into the module, which they have to notice. With `:memory:` and with a file: all kinds of values there and back, null, text with a zero byte, constraint errors, a rollback after `.Err` and after an error, nested transactions, and
two tasks whose transactions wait in the middle. For the part of an app that uses it, a record of functions like `Users` in [web.md](web.md) can be replaced in tests.
