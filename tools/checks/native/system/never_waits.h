// In each file of a program (`-include`), for programs that have nobody to wait for. A thread that waits for a lock which it has itself
// waits for ever, and uses no processor time, so a limit for that does not notice it. Here it says so and ends with the code 73. With
// -DTW_IS_ALONE any wait is such a mistake: then the program has one thread, and waits for nothing outside.
//
// This does not depend on a clock, and so not on what else is running.
#pragma once

// As in twinkle.h, which comes behind this file.
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#ifndef __ASSEMBLER__
#include <errno.h>
#include <pthread.h>
#include <unistd.h>

#define WAITS_FOR_ITSELF(what) ((void)!write(2, "error: " what "\n", sizeof "error: " what), _exit(73))

#ifdef TW_IS_ALONE
__attribute__((unused, noinline)) static int noted_only_lock(pthread_mutex_t *lock) {
  int error = pthread_mutex_trylock(lock);
  if (error == EBUSY) WAITS_FOR_ITSELF("the only thread waits for a lock that it has itself");
  return error;
}
#define pthread_mutex_lock(lock) noted_only_lock(lock)
#define pthread_cond_wait(condition, lock) (WAITS_FOR_ITSELF("the only thread waits until another one does something"), 0)
#else
// The locks that this thread has. One of each for all files. `noinline`, since a task can go on in another thread, and clang may keep the
// address of a variable of this one.
#define MOST_LOCKS 16
__attribute__((weak)) _Thread_local pthread_mutex_t *locks_of_thread[MOST_LOCKS];
__attribute__((unused, noinline)) static void note_lock(pthread_mutex_t *before, pthread_mutex_t *after) {
  for (int i = 0; i < MOST_LOCKS; i++) {
    if (locks_of_thread[i] != before) continue;
    locks_of_thread[i] = after;
    return;
  }
  WAITS_FOR_ITSELF("never_waits.h loses count of the locks");
}
__attribute__((unused, noinline)) static int noted_lock(pthread_mutex_t *lock) {
  for (int i = 0; i < MOST_LOCKS; i++) {
    if (locks_of_thread[i] == lock) WAITS_FOR_ITSELF("a thread waits for a lock that it has itself");
  }
  int error = pthread_mutex_lock(lock);
  if (!error) note_lock(0, lock);
  return error;
}
__attribute__((unused, noinline)) static int noted_trylock(pthread_mutex_t *lock) {
  int error = pthread_mutex_trylock(lock);
  if (!error) note_lock(0, lock);
  return error;
}
__attribute__((unused, noinline)) static int noted_unlock(pthread_mutex_t *lock) {
  note_lock(lock, 0);
  return pthread_mutex_unlock(lock);
}
#define pthread_mutex_lock(lock) noted_lock(lock)
#define pthread_mutex_trylock(lock) noted_trylock(lock)
#define pthread_mutex_unlock(lock) noted_unlock(lock)
#endif
#endif
