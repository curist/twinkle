// For stop_in_collector_check.py, in each file of a program (`-include`): `stop_in_test` ends the program as the collector does when something is
// wrong, if TEST_STOP names the place and the way, as in "collect reason".
#pragma once
#include "never_waits.h"
#ifndef __ASSEMBLER__
#include <inttypes.h>
#include <stdlib.h>
#include <string.h>

_Noreturn void twinkle_raw__stop(int64_t reason);
_Noreturn void tw_collector_sub_does_not_fit(int64_t result, int64_t b);
_Noreturn __attribute__((cold, noinline)) void tw_trap(const char *message);

__attribute__((unused, noinline)) static void stop_in_test(const char *place) {
  const char *wanted = getenv("TEST_STOP");
  size_t length = strlen(place);
  if (!wanted || strncmp(wanted, place, length) || wanted[length] != ' ') return;
  const char *how = wanted + length + 1;
  if (!strcmp(how, "reason")) twinkle_raw__stop(7);
  if (!strcmp(how, "object")) twinkle_raw__stop(2);
  if (!strcmp(how, "number")) tw_collector_sub_does_not_fit(INT64_MAX, 1);
  if (!strcmp(how, "trap")) tw_trap("unreachable");
  _exit(74);
}
#endif
