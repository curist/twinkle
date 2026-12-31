// What the runtime asks of a program, as variables. twinkle.h has the same names as constants, which each program in C defines for itself.
// So this file does not include it. program.c fills them in before the runtime starts.
#include <stddef.h>
#include <stdint.h>

#define MOST_TYPES (1 << 20)
#define MOST_GLOBALS (1 << 20)
#define MOST_CALL_TABLES (1 << 16)
#define MOST_POSITIONS (1 << 26)

const void *tw_types;
uint32_t tw_type_count;
const char *tw_type_names[MOST_TYPES];
void *tw_globals[MOST_GLOBALS];
uint32_t tw_global_count;
const void *tw_call_tables[MOST_CALL_TABLES];
char tw_positions[MOST_POSITIONS];
size_t tw_positions_size;

const uint32_t most_types = MOST_TYPES, most_globals = MOST_GLOBALS, most_call_tables = MOST_CALL_TABLES - 1, most_positions = MOST_POSITIONS;
