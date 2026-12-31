// What Twinkle cannot say about SQLite: SQLITE_TRANSIENT is a number that pretends to be the address of a function.
// It tells SQLite to copy the bytes before the call returns.
#pragma once
#include <sqlite3.h>

int bind_text(sqlite3_stmt *statement, int place, const void *bytes, sqlite3_uint64 length);
int bind_bytes(sqlite3_stmt *statement, int place, const void *bytes, sqlite3_uint64 length);

// sqlite3_exec without its callback, which is another address of a function.
int run_script(sqlite3 *db, const char *sql);
