#pragma once
#include <sqlite3.h>
static inline int task_sqlite_exec(sqlite3 *db, const char *sql) {
    return sqlite3_exec(db, sql, 0, 0, 0);
}
