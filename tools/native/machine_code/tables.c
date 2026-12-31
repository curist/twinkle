// What the runtime asks of a program, as variables. twinkle.h has the same names as constants, which each program in C defines for itself.
// So this file does not include it. program.c fills them in before the runtime starts.
#include <stdint.h>

#define MOST_TYPES (1 << 20)
#define MOST_GLOBALS (1 << 20)

const void *tw_types;
uint32_t tw_type_count;
const char *tw_type_names[MOST_TYPES];
void *tw_globals[MOST_GLOBALS];
uint32_t tw_global_count;

const uint32_t most_types = MOST_TYPES, most_globals = MOST_GLOBALS;
