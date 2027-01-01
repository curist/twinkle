// What the runtime has to know about each type of object. The file of a program that has all of its types includes this, after
// it has defined two things:
//
//   TW_TYPES_OF_PROGRAM   the types of the program, a list of the same form as TW_TYPES_OF_RUNTIME in twinkle.h
//   TW_IDS_OF_PROGRAM     how many ids these can have. Not all of them have a type
//
// Clang fills in sizes and places, so they cannot differ from what the program does.
//
// Then TW_TABLES is what `struct tw_program` gets of these, of `tw_globals` and of the tables for traces.
#pragma once

#include "twinkle.h"

#define TW_ALL_TYPES(RECORD, ARRAY) TW_TYPES_OF_RUNTIME(RECORD, ARRAY) TW_TYPES_OF_PROGRAM(RECORD, ARRAY)

#define TW_TABLES TW_TABLE_OF_NAMES TW_TABLES_OF_COLLECTOR TW_TABLES_OF_TRACES

#ifdef TW_RENDERER
// Its objects are never looked at.
#define TW_TABLE_OF_NAMES
#else
#define TW_NAME_OF_TYPE(id, T, ...) [id] = #T,
static const char *const tw_type_names[TW_FIRST_OF_PROGRAM + TW_IDS_OF_PROGRAM] = {
    [TW_NO_TYPE] = "nothing", TW_ALL_TYPES(TW_NAME_OF_TYPE, TW_NAME_OF_TYPE)};
#define TW_TABLE_OF_NAMES .type_names = tw_type_names, .type_count = TW_FIRST_OF_PROGRAM + TW_IDS_OF_PROGRAM,
#endif

#ifdef TW_COLLECTOR
// The table that boot/collector/object.tw describes. Behind it is a list for each record with references: where in an
// object they are.
#define TW_LIST_OF_RECORD(id, T, ...) uint32_t of_##T[sizeof((uint32_t[]){__VA_ARGS__}) / sizeof(uint32_t)];
#define TW_REFERENCES_OF_RECORD(id, T, ...) {__VA_ARGS__},
#define TW_NOTHING(...)
#define TW_ENTRY_OF_RECORD(id, T, ...)                                                           \
  [id] = {sizeof(struct T), 0, sizeof tw_type_table.references.of_##T / sizeof(uint32_t),        \
          offsetof(struct tw_type_table, references.of_##T)},
#define TW_ENTRY_OF_ARRAY(id, T)                                                                 \
  [id] = {sizeof(struct T), sizeof(((struct T *)0)->at[0]), _Generic(((struct T *)0)->at[0], tw_ref: 1, default: 0), 0},

static const struct tw_type_table {
  struct tw_type types[TW_FIRST_OF_PROGRAM + TW_IDS_OF_PROGRAM];
  struct {
    TW_ALL_TYPES(TW_LIST_OF_RECORD, TW_NOTHING)
  } references;
} tw_type_table = {
    {TW_ALL_TYPES(TW_ENTRY_OF_RECORD, TW_ENTRY_OF_ARRAY)},
    {TW_ALL_TYPES(TW_REFERENCES_OF_RECORD, TW_NOTHING)},
};
#define TW_TABLES_OF_COLLECTOR .types = tw_type_table.types, .globals = tw_globals, .global_count = tw_global_count,
#else
#define TW_TABLES_OF_COLLECTOR
#endif

#ifdef TW_TRACES
#define TW_TABLES_OF_TRACES .call_tables = tw_call_tables, .positions = tw_positions, .positions_size = tw_positions_size,
#else
#define TW_TABLES_OF_TRACES
#endif

#ifdef TW_TASK_CHECK
#ifdef TW_OWNERS_OF_PROGRAM
#include "twinkle_task_check.h"
#elif defined TW_OWNERS_NOT_FOLLOWED
#error "-DTW_TASK_CHECK needs C that was written with TWINKLE_TASK_CHECK=1 in the environment"
#else
// The program never starts a task.
void tw_check_shared(tw_ref value) {}
#endif
#endif
