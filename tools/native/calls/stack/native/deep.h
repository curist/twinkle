// Functions that do on their stack what goes wrong there. For call_stack_check.py.
#pragma once
#include <stdbool.h>
#include <stdint.h>

// Never returns: each call has some more of the stack.
int64_t too_deep(int64_t n);
// Uses so many kilobytes of the stack.
int64_t deep(int kilobytes);
// Writes to an address where nothing is.
int touch_nothing(void);
// As the runtime ends the program when something is wrong in the middle of a call.
int end_program(void);
// Texts that it gets, and new ones, of which one is long.
bool take_apart(const char *text, int64_t at, const char **before, const char **after, const char **repeated);
