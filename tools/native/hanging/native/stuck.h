// Ends of a test that only a mistake in the runtime or in a library could bring. The locks are those of twinkle_threads.h and twinkle_scheduler.h, which starts with its own.
#pragma once

#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <unistd.h>

#ifdef __APPLE__
#include <malloc/malloc.h>
#endif

extern pthread_mutex_t tw_heap_lock;
extern struct tw_tasks tw_tasks;

static inline void spin_for_ever(void) {
  for (volatile int i = 0;; i++) {}
}
static inline void take_heap(void) { pthread_mutex_lock(&tw_heap_lock); }
static inline void with_heap(void) { take_heap(), spin_for_ever(); }
static inline void with_tasks(void) { pthread_mutex_lock((pthread_mutex_t *)&tw_tasks), spin_for_ever(); }
static inline void with_output(void) { flockfile(stdout), spin_for_ever(); }
static inline void with_memory(void) {
#ifdef __APPLE__
  // The functions that the system calls around `fork`.
  malloc_zone_t *zone = malloc_default_zone();
  zone->introspect->force_lock(zone);
#endif
  spin_for_ever();
}
static inline void stand_still(void) { raise(SIGSTOP); }
