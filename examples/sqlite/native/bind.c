#include "bind.h"

int bind_text(sqlite3_stmt *statement, int place, const void *bytes, sqlite3_uint64 length) {
  return sqlite3_bind_text64(statement, place, bytes, length, SQLITE_TRANSIENT, SQLITE_UTF8);
}

int bind_bytes(sqlite3_stmt *statement, int place, const void *bytes, sqlite3_uint64 length) {
  return sqlite3_bind_blob64(statement, place, bytes, length, SQLITE_TRANSIENT);
}

int run_script(sqlite3 *db, const char *sql) { return sqlite3_exec(db, sql, 0, 0, 0); }
