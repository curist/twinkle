// What machine code calls of the runtime, by name. loader.py writes agreed.h, which has the list of it.
#include "twinkle.h"

#include "agreed.h"

// Each check of a program for tests, see boot/tests/make_whole_program.tw.
static void check_counted(void) { tw_check(); }

// What was left out of a function because it is known has to give the value that is used in its place, see boot/tests/helpers/left_out.tw.
static void wrong_value(uint64_t now, uint64_t known) {
  fprintf(stderr, "a value is %" PRIx64 ", and %" PRIx64 " was remembered\n", now, known);
  abort();
}
static void check_known_int64(int64_t now, int64_t known) { if (now != known) wrong_value((uint64_t)now, (uint64_t)known); }
static void check_known_int32(int32_t now, int32_t known) { if (now != known) wrong_value((uint32_t)now, (uint32_t)known); }
static void check_known_reference(tw_ref now, tw_ref known) { if (now != known) wrong_value((uintptr_t)now, (uintptr_t)known); }
static void check_known_float64(double now, double known) {
  uint64_t a, b;
  memcpy(&a, &now, 8), memcpy(&b, &known, 8);
  if (a != b) wrong_value(a, b);
}

#include "twinkle_machine_code.h"

#define FUNCTION(name, ...) {#name, (void *)name},
#define VARIABLE(name) {#name, &name},
static const struct {
  const char *name;
  void *at;
} functions[] = {TW_AGREED(FUNCTION, VARIABLE) TW_FOR_TESTS(FUNCTION, VARIABLE)};

void *function_of_runtime(const char *name) {
  for (size_t i = 0; i < sizeof functions / sizeof *functions; i++) {
    if (!strcmp(functions[i].name, name)) return functions[i].at;
  }
  return 0;
}
