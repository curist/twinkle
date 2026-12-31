// A part of twinkle.c in programs that are built with -DTW_CHECK_ENDS=N, which is for tests: N tasks end the program at the same time,
// on as many threads. None of them goes on before all are there, and then exactly one may end it. Otherwise it ends with a message.
#pragma once

#include <sched.h>

static uint32_t threads_at_end, threads_first, threads_too_late;

static uint32_t tw_count_one(uint32_t *of) { return __atomic_add_fetch(of, 1, __ATOMIC_ACQ_REL); }

// Everybody who wants to end the program, once.
static void tw_meet_at_end(void) {
  tw_count_one(&threads_at_end);
  while (__atomic_load_n(&threads_at_end, __ATOMIC_ACQUIRE) < TW_CHECK_ENDS) sched_yield();
}

// When it is known who ends the program. The one that does waits for what the others found.
static void tw_check_first(bool is_first) {
  if (!is_first) {
    tw_count_one(&threads_too_late);
    return;
  }
  if (tw_count_one(&threads_first) == 1) {
    while (__atomic_load_n(&threads_first, __ATOMIC_ACQUIRE) + __atomic_load_n(&threads_too_late, __ATOMIC_ACQUIRE) < TW_CHECK_ENDS) sched_yield();
    if (__atomic_load_n(&threads_first, __ATOMIC_ACQUIRE) == 1) return;
    fputs("internal: several threads end the program\n", stderr);
    _exit(70);
  }
  while (1) pause();
}
