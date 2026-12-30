// See twinkle_turns.h.
#include "twinkle_threads.h"
#include "twinkle_turns.h"

#include <signal.h>
#include <time.h>
#undef errno
#pragma GCC poison errno // tw_errno is the way to it

static void forget_end(struct tw_state *stack) { __atomic_fetch_and(&stack->asked, ~TW_END_TURN, __ATOMIC_RELAXED); }

void tw_stop_here(void) {
  tw_need_room();
  uint32_t asked = __atomic_load_n(&TW_STATE->asked, __ATOMIC_RELAXED);
  if (asked & TW_STAND_STILL) tw_stand_still();
  if (asked & TW_END_TURN) {
    forget_end(TW_STATE);
    tw_let_others_go();
  }
}

#ifdef TW_TASK_SEED

static bool random_turns;
static uint64_t last_random;

// Steele, Lea and Flood, "Fast splittable pseudorandom number generators".
static uint64_t next_random(void) {
  uint64_t x = last_random += 0x9E3779B97F4A7C15;
  x = (x ^ x >> 30) * 0xBF58476D1CE4E5B9;
  x = (x ^ x >> 27) * 0x94D049BB133111EB;
  return x ^ x >> 31;
}

void tw_prepare_turns(void) {
  const char *seed = getenv("TW_TASK_SEED");
  if (!seed) return;
  char *end;
  last_random = strtoull(seed, &end, 10);
  if (end == seed || *end) tw_die("TW_TASK_SEED is not a number");
  random_turns = true;
}

uint32_t tw_any_of(uint32_t n) { return random_turns ? (uint32_t)(next_random() % n) : 0; }

void tw_turn_begins(struct tw_state *stack) {
  // Short turns find other mistakes than long ones, so there are as many of up to 1, 2, 4 and so on checks.
  // Without a seed the number never becomes 0.
  stack->checks_left = 0;
  if (random_turns) stack->checks_left = 1 + next_random() % ((uint64_t)TW_LONGEST_TURN >> next_random() % __builtin_ffsll(TW_LONGEST_TURN));
  forget_end(stack);
}

void tw_turn_ends(void) {}
void tw_watch_turns(void) {}
void tw_forget_state(void) {}
void tw_nobody_runs(bool so) {}

#else

#define TURN 10000000 // nanoseconds

// The state of the task that has the turn, or null, and how many turns there were.
static struct tw_state *running;
static uint64_t turns;
// For `rests`. Whoever holds it can also be sure that `running` stays mapped.
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t somebody_runs = PTHREAD_COND_INITIALIZER;
static bool watches, rests;

static void *watch(void *unused) {
  uint64_t seen = 0;
  pthread_mutex_lock(&lock);
  for (;;) {
    while (rests) pthread_cond_wait(&somebody_runs, &lock);
    pthread_mutex_unlock(&lock);
    nanosleep(&(struct timespec){.tv_nsec = TURN}, 0);
    pthread_mutex_lock(&lock);
    uint64_t now = __atomic_load_n(&turns, __ATOMIC_RELAXED);
    struct tw_state *stack = __atomic_load_n(&running, __ATOMIC_RELAXED);
    // If another turn has begun in between, that one is asked in vain and ends a little early, or the word is written
    // where nobody looks before the next turn clears it.
    if (stack && now == seen) __atomic_fetch_or(&stack->asked, TW_END_TURN, __ATOMIC_RELAXED);
    seen = now;
  }
  return 0;
}

void tw_prepare_turns(void) {}
uint32_t tw_any_of(uint32_t n) { return 0; }

void tw_turn_begins(struct tw_state *stack) {
  forget_end(stack);
  __atomic_store_n(&running, stack, __ATOMIC_RELAXED);
  __atomic_store_n(&turns, turns + 1, __ATOMIC_RELAXED);
}
void tw_turn_ends(void) { __atomic_store_n(&running, (struct tw_state *)0, __ATOMIC_RELAXED); }

void tw_watch_turns(void) {
  if (watches) return;
  watches = true;
  // Signals are for the thread that runs the program.
  sigset_t all, before;
  sigfillset(&all);
  pthread_sigmask(SIG_SETMASK, &all, &before);
  pthread_attr_t small;
  pthread_attr_init(&small);
  pthread_attr_setstacksize(&small, (size_t)256 << 10);
  pthread_attr_setdetachstate(&small, PTHREAD_CREATE_DETACHED);
  pthread_t thread;
  if (pthread_create(&thread, &small, watch, 0)) tw_die("the system gives no thread that looks after the turns of tasks");
  pthread_attr_destroy(&small);
  pthread_sigmask(SIG_SETMASK, &before, 0);
}

void tw_forget_state(void) {
  // `running` leads to another one by now. Who looked before that has the lock.
  if (!watches) return;
  pthread_mutex_lock(&lock);
  pthread_mutex_unlock(&lock);
}

void tw_nobody_runs(bool so) {
  if (!watches) return;
  pthread_mutex_lock(&lock);
  rests = so;
  if (!so) pthread_cond_signal(&somebody_runs);
  pthread_mutex_unlock(&lock);
}

#endif
