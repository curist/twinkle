#pragma once
#include <sqlite3.h>

// Same C parameter shapes, different lifetime agreements.
static inline int bind_copy(sqlite3_stmt *stmt, const void *data, int len) {
    return sqlite3_bind_blob(stmt, 1, data, len, SQLITE_TRANSIENT);
}

static inline int bind_retained(sqlite3_stmt *stmt, const void *data, int len) {
    return sqlite3_bind_blob(stmt, 1, data, len, SQLITE_STATIC);
}
