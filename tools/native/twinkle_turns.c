// See twinkle_turns.h.
#include "twinkle_turns.h"
#include "twinkle_processors.h"
#include "twinkle_scheduler.h"
#include "twinkle_wait.h"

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

uint32_t tw_most_threads(void) { return 1; }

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
void tw_somebody_runs(void) {}

#else

// For `rests`, which is behind the lock of the scheduler, as is all that the thread here reads.
static pthread_cond_t somebody_runs = PTHREAD_COND_INITIALIZER;
static bool rests;

// Nobody asks the system for those who wait for it, because all threads have something to do.
static bool forgets_outside(void) { return tw_outside && tw_outside->needs_somebody(); }

// The function around a call that holds up a task, once that was seen.
static const char *held_up_in;

// There is no other word for a program that seems to do nothing because of this.
static void say_too_many(uint32_t threads) {
  static bool said;
  if (said) return;
  said = true;
  fprintf(stderr,
          "note: tasks are ready, but the program has %u threads, all of them are busy or in calls that take long, and there can be no more.\n"
          "  The tasks wait until one of these calls ends.\n",
          threads);
}
// Nobody can tell a call that takes long from one that waits for the task that waits for it, and nothing helps in the second case. But whoever looks at a
// program that does nothing should not have to guess.
static void say_held_up(const char *function, uint32_t ranges) {
  static bool said;
  if (said) return;
  said = true;
  fprintf(stderr,
          "note: a task is ready, but it has waited for about 10 s for another one, which has been in the same call since then, in `%s`.\n"
          "  Two tasks can be tied like this when more than %u have started and not ended. The call may only be slow. But if it waits for\n"
          "  something that the other task does, neither will ever go on. Then let fewer tasks run at once, or use a call with a time limit.\n",
          function, ranges);
}

static bool somebody_is_ready(void) { return tw_tasks.ready.first || forgets_outside(); }

// Whether it is worth looking at calls again soon: a task could run, and has no place because of calls.
static bool calls_hold_places(void) {
  if (tw_tasks.busy < tw_most_threads() || !somebody_is_ready()) return false;
  for (const struct tw_thread *t = tw_tasks.workers; t; t = t->next_worker) {
    if (__atomic_load_n(&t->has_turn, __ATOMIC_RELAXED) && tw_is_outside(t)) return true;
  }
  return false;
}

// Takes the place of each thread that is in the same call as at the last look, if a task is ready. Whether there was one.
static bool look_at_calls(void) {
  bool ready = somebody_is_ready(), takes = false;
  for (struct tw_thread *t = tw_tasks.workers; t; t = t->next_worker) {
    // Each call writes this. So if nothing is there, it is the one that was seen the last time.
    const char *call = __atomic_exchange_n(&t->calls_from, (const char *)0, __ATOMIC_RELAXED);
    if (call) {
      t->long_call = call;
    } else if (ready && __atomic_load_n(&t->has_turn, __ATOMIC_ACQUIRE) && tw_take_place(t)) {
      tw_tasks.busy--;
      tw_tasks.away++;
      takes = true;
    }
  }
  return takes;
}

static void end_long_turns(void) {
  static uint64_t looks_seen;
  bool forgets = forgets_outside(), others_wait = tw_tasks.ready.first || tw_tasks.in_lines || forgets;
  for (struct tw_thread *t = tw_tasks.workers; t; t = t->next_worker) {
    uint64_t now = __atomic_load_n(&t->turns, __ATOMIC_RELAXED);
    struct tw_state *stack = __atomic_load_n(&t->has_turn, __ATOMIC_ACQUIRE);
    // If another turn has begun in between, that one is asked in vain and ends a little early, or the word is written
    // where nobody looks before the next turn clears it.
    bool same_turn = stack && now == t->turns_seen;
    if (same_turn && others_wait) __atomic_fetch_or(&stack->asked, TW_END_TURN, __ATOMIC_RELAXED);
    if (tw_holds_up(t, same_turn)) held_up_in = t->long_call;
    t->turns_seen = now;
  }
  // Tasks that always wake each other have short turns, and would keep the others from time and input.
  if (forgets && tw_outside->looks() == looks_seen) tw_outside_first = TW_ALL_DUE_FIRST;
  if (tw_outside) looks_seen = tw_outside->looks();
}

void tw_look_at_turns(void) {
  end_long_turns();
  look_at_calls();
}

// How long until the next look. After a call that took long there are often more of the same kind. After looks that find none it takes longer each time, so a
// program with many short calls costs little.
uint64_t tw_next_pause(uint64_t pause, bool took_place) {
  if (took_place) return TW_SHORTEST_PAUSE;
  if (pause == TW_TURN) return calls_hold_places() ? TW_SHORTEST_PAUSE : TW_TURN;
  return pause * 2 < TW_TURN ? pause * 2 : TW_TURN;
}

static void *watch(void *unused) {
  uint64_t pause = TW_TURN, looked = 0;
  pthread_mutex_lock(&tw_tasks.lock);
  for (;;) {
    // All threads are idle, in calls that somebody has seen already, or wait for the system.
    if (!tw_tasks.in_lines && !tw_tasks.too_many && (!tw_tasks.busy || (tw_tasks.busy == 1 && tw_outside && tw_outside->is_asked()))) {
      rests = true;
      pause = TW_TURN;
      while (rests) pthread_cond_wait(&somebody_runs, &tw_tasks.lock);
    }
    pthread_mutex_unlock(&tw_tasks.lock);
    nanosleep(&(struct timespec){.tv_nsec = pause}, 0);
    uint64_t now = tw_nanoseconds();
    pthread_mutex_lock(&tw_tasks.lock);
    if (pause == TW_TURN || now - looked >= TW_TURN) {
      end_long_turns();
      looked = now;
    }
    pause = tw_next_pause(pause, look_at_calls());
    uint32_t ranges = tw_tasks.range_count, threads = tw_tasks.worker_count;
    tw_unlock_without_state();
    // Not with the lock, since this can wait for the reader. Only this thread changes the first one.
    if (held_up_in) say_held_up(held_up_in, ranges);
    held_up_in = 0;
    pthread_mutex_lock(&tw_tasks.lock);
    if (tw_tasks.too_many) {
      pthread_mutex_unlock(&tw_tasks.lock);
      say_too_many(threads);
      pthread_mutex_lock(&tw_tasks.lock);
      tw_tasks.too_many = false;
    }
  }
  return 0;
}

uint32_t tw_most_threads(void) {
#ifdef TW_THREADS
  return TW_THREADS;
#else
  // Any thread can ask first. The limit of a group can change while the program runs, and this does not.
  static uint32_t most;
  uint32_t found = __atomic_load_n(&most, __ATOMIC_RELAXED);
  if (found) return found;
  uint32_t usable = tw_usable_processors("");
  return __atomic_compare_exchange_n(&most, &found, usable, false, __ATOMIC_RELAXED, __ATOMIC_RELAXED) ? usable : found;
#endif
}

void tw_prepare_turns(void) {}
uint32_t tw_any_of(uint32_t n) { return 0; }

void tw_turn_begins(struct tw_state *stack) {
  // It was not asked to end before (twinkle_ranges.c), and may be by now.
  struct tw_thread *me = TW_STATE->room.thread;
  __atomic_store_n(&me->has_turn, stack, __ATOMIC_RELEASE);
  __atomic_store_n(&me->turns, me->turns + 1, __ATOMIC_RELAXED);
}
void tw_turn_ends(void) { __atomic_store_n(&TW_STATE->room.thread->has_turn, (struct tw_state *)0, __ATOMIC_RELAXED); }

void tw_somebody_runs(void) {
  if (!rests) return;
  rests = false;
  pthread_cond_signal(&somebody_runs);
}

void tw_watch_turns(void) {
  static bool watches;
  if (__atomic_load_n(&watches, __ATOMIC_RELAXED) || __atomic_exchange_n(&watches, true, __ATOMIC_RELAXED)) return;
  if (!tw_start_thread(watch, 0, false)) tw_die("the system gives no thread that looks after the turns of tasks");
}

#endif

int64_t rt_task__parallelism(void) { return tw_most_threads(); }
