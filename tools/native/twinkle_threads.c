// See twinkle_threads.h.
#include "twinkle_marking.h"

#include <unistd.h>

struct tw_thread *tw_threads, *tw_stopper, *tw_asleep;
uint32_t tw_can_help;
#ifdef TW_CHECK_STOPS
uint64_t tw_slept_after_calls;
#endif
pthread_mutex_t tw_heap_lock = PTHREAD_MUTEX_INITIALIZER;

#define ME (TW_STATE->room.thread)

static bool somebody_runs(void) {
  for (const struct tw_thread *t = tw_threads; t; t = t->next) {
    if (__atomic_load_n(&t->doing, __ATOMIC_SEQ_CST) == TW_RUNS) return true;
  }
  return false;
}

#ifdef TW_CHECK_STOPS
static bool stops_all; // the others do not stand still yet
_Noreturn void tw_wrong(const char *what) {
  fprintf(stderr, "error: internal: %s\n", what);
  fflush(stderr);
  _exit(70);
}
static void now_stops_all(bool so) { stops_all = so; }
// With the lock. Who sleeps has done all that follows, and nobody comes after it.
static bool somebody_looks(void) {
  for (const struct tw_thread *t = tw_threads; t; t = t->next) {
    if (!t->sleeps && __atomic_load_n(&t->looks, __ATOMIC_SEQ_CST)) return true;
  }
  return false;
}
static void check_waits(void) {
  for (const struct tw_thread *t = tw_asleep; t; t = t->next_asleep) {
    if (!tw_stopper) tw_wrong("a thread stands still, and nobody told it that the others go on");
    if (t == tw_stopper && stops_all && !somebody_runs() && !somebody_looks()) tw_wrong("a thread waits until all stand still, and nobody told it that they do");
#ifdef TW_COLLECTOR
    const char *why = tw_forgotten_in_marking(t);
    if (why) tw_wrong(why);
#endif
  }
}
static void check_others_stand(void) {
  for (const struct tw_thread *t = tw_threads; t; t = t->next) {
    if (t != tw_stopper && !(__atomic_load_n(&t->stack->asked, __ATOMIC_RELAXED) & TW_STAND_STILL)) tw_wrong("a stop is over all threads, and nobody asked the stack that one of them uses");
    if (t != tw_stopper && __atomic_load_n(&t->doing, __ATOMIC_SEQ_CST) == TW_RUNS && !__atomic_load_n(&t->looks, __ATOMIC_SEQ_CST)) tw_wrong("a thread runs while another one has stopped all");
  }
}
void tw_check_asked(void) {
  if (tw_stopper && !(__atomic_load_n(&ME->stack->asked, __ATOMIC_RELAXED) & TW_STAND_STILL)) tw_wrong("a thread goes on, because nobody asked it to stand still");
}
void tw_check_stopped(void) {
  if (tw_stopper != ME) tw_wrong("objects move while other threads can run");
}
void tw_check_not_on_stack(const void *at) {
  if ((uintptr_t)at - ((uintptr_t)TW_STATE & -TW_SPAN) < TW_SPAN) tw_wrong("a task waits, and others need something that is on its stack");
}
int tw_threads_that_wait(void) {
  pthread_mutex_lock(&tw_heap_lock);
  int count = 0;
  for (const struct tw_thread *t = tw_asleep; t; t = t->next_asleep) count += t != tw_stopper;
  pthread_mutex_unlock(&tw_heap_lock);
  return count;
}
void tw_check_outside(void) {
  if (tw_ends_program(ME)) return;
  if (!tw_is_outside(ME)) tw_wrong("a thread waits for something, and has not said that it is outside");
}
#else
#define check_waits()
#define check_others_stand()
#define now_stops_all(so) ((void)0)
#endif

static void lock(void) { pthread_mutex_lock(&tw_heap_lock); }
static void unlock(void) {
  check_waits();
  pthread_mutex_unlock(&tw_heap_lock);
}
void tw_unlock_heap(void) { unlock(); }

void tw_fall_asleep(struct tw_thread *me) {
  me->sleeps = true;
  me->next_asleep = tw_asleep;
  tw_asleep = me;
  // Who marks looks at this without the lock.
  if (tw_stands(me)) __atomic_store_n(&tw_can_help, tw_can_help + 1, __ATOMIC_RELAXED);
#ifdef TW_CHECK_STOPS
  tw_slept_after_calls += me->looks;
#endif
  check_waits();
  while (me->sleeps) pthread_cond_wait(&me->wakes_up, &tw_heap_lock);
}

void tw_wake_up(struct tw_thread *t) {
  if (!t->sleeps) return;
  t->sleeps = false;
  struct tw_thread **at = &tw_asleep;
  while (*at != t) at = &(*at)->next_asleep;
  *at = t->next_asleep;
  if (tw_stands(t)) __atomic_store_n(&tw_can_help, tw_can_help - 1, __ATOMIC_RELAXED);
  pthread_cond_signal(&t->wakes_up);
}

#ifdef TW_CHECK_STOPS
void tw_check_free(void) {
  struct tw_thread *me = ME;
  if (me && me->has_tasks) tw_wrong("a thread could stop here for a collection, and has the lock of the scheduler");
  if (__atomic_load_n(&tw_has_memory, __ATOMIC_RELAXED) == TW_STATE) tw_wrong("a thread could stop here for a collection, and has the lock of the memory for buffers");
}
#endif

// With the lock, for a thread that is not in a call. Others look without it, and what they see can be over a moment later.
static void now_does(struct tw_thread *t, int what) { __atomic_store_n(&t->doing, what, __ATOMIC_SEQ_CST); }

static void tell_if_nobody_runs(void) {
  if (tw_stopper && !somebody_runs()) tw_wake_up(tw_stopper);
}

// This thread does not run any more.
static void does(struct tw_thread *me, int what) {
  tw_check_free();
  now_does(me, what);
  tell_if_nobody_runs();
}

static void wait_until_others_go_on(struct tw_thread *me) {
  while (tw_stopper) {
#ifdef TW_COLLECTOR
    if (me->has_objects) {
      tw_help_to_mark(me);
      continue;
    }
#endif
    tw_fall_asleep(me);
  }
  now_does(me, TW_RUNS);
  // Whoever asks has the lock, and nobody does now.
  __atomic_fetch_and(&me->stack->asked, ~TW_STAND_STILL, __ATOMIC_RELAXED);
}

// ── Threads ───────────────────────────────────────────────────────────────────────────────

sigset_t tw_hold_back_signals(void) {
  static const int faults[] = {SIGSEGV, SIGBUS, SIGILL, SIGFPE, SIGTRAP, SIGABRT, SIGSYS};
  sigset_t held_back, before;
  sigfillset(&held_back);
  for (size_t i = 0; i < sizeof faults / sizeof *faults; i++) sigdelset(&held_back, faults[i]);
  pthread_sigmask(SIG_SETMASK, &held_back, &before);
  return before;
}

bool tw_threads_were_started;
bool tw_start_thread(void *(*f)(void *), void *data, bool signals) {
  __atomic_store_n(&tw_threads_were_started, true, __ATOMIC_RELAXED);
  sigset_t before;
  if (!signals) before = tw_hold_back_signals();
  pthread_attr_t small;
  pthread_attr_init(&small);
  pthread_attr_setstacksize(&small, (size_t)256 << 10);
  pthread_attr_setdetachstate(&small, PTHREAD_CREATE_DETACHED);
  pthread_t thread;
  bool started = !pthread_create(&thread, &small, f, data);
  pthread_attr_destroy(&small);
  if (!signals) pthread_sigmask(SIG_SETMASK, &before, 0);
  return started;
}

void tw_thread_begins(struct tw_thread *me) {
  struct tw_state *stack = TW_STATE;
  stack->room = (struct tw_room){.thread = me};
  me->stack = stack;
#ifdef TW_COLLECTOR
  if (!me->in_collector) me->in_collector = tw_collector_new_thread();
#endif
  pthread_cond_init(&me->wakes_up, 0);
  lock();
  wait_until_others_go_on(me);
  __atomic_store_n(&me->next, tw_threads, __ATOMIC_RELAXED);
  __atomic_store_n(&tw_threads, me, __ATOMIC_RELEASE);
  unlock();
}

void tw_thread_ends(void) {
  struct tw_thread *me = ME, **at = &tw_threads;
  lock();
  tw_close_room(me);
  while (*at != me) at = &(*at)->next;
  __atomic_store_n(at, me->next, __ATOMIC_RELEASE);
  does(me, TW_IS_OUTSIDE);
  pthread_cond_destroy(&me->wakes_up);
  unlock();
}

// ── Stops ─────────────────────────────────────────────────────────────────────────────────

uint64_t tw_stop_from(uint64_t *registers, char *place) {
  struct tw_thread *me = ME;
  me->place = place;
  tw_check_free();
  lock();
  tw_check_asked();
  if (tw_stopper) {
    does(me, TW_STANDS);
    wait_until_others_go_on(me);
    unlock();
    return false;
  }
  __atomic_store_n(&tw_stopper, me, __ATOMIC_SEQ_CST);
  now_does(me, TW_STANDS);
  for (struct tw_thread *t = tw_threads; t; t = t->next) {
    if (t != me) __atomic_fetch_or(&__atomic_load_n(&t->stack, __ATOMIC_SEQ_CST)->asked, TW_STAND_STILL, __ATOMIC_RELAXED);
  }
  now_stops_all(true);
  while (somebody_runs()) tw_fall_asleep(me);
  now_stops_all(false);
  check_others_stand();
  return true;
}

void tw_go_on(void) {
  check_others_stand();
  now_does(tw_stopper, TW_RUNS);
  __atomic_store_n(&tw_stopper, (struct tw_thread *)0, __ATOMIC_SEQ_CST);
  while (tw_asleep) tw_wake_up(tw_asleep);
  unlock();
}

// With the lock, before and after.
static void stand_until_others_go_on(struct tw_thread *me) {
  if (tw_stopper) does(me, TW_STANDS);
  wait_until_others_go_on(me);
}

uint64_t tw_stand_from(uint64_t *registers, char *place) {
  struct tw_thread *me = ME;
  me->place = place;
  lock();
  tw_check_asked();
  stand_until_others_go_on(me);
  unlock();
  return 0;
}

// Whoever stops the others may have asked it on the stack that it used before the call. It sees for itself.
void tw_stand_after_call(struct tw_thread *me) {
  lock();
  stand_until_others_go_on(me);
  unlock();
}

void tw_tell_stopper(void) {
  lock();
  tw_check_asked();
  tell_if_nobody_runs();
  // That was all, so `unlock` can see whether somebody is forgotten. This thread may be the last one that looks.
  tw_now_looks(ME, false);
  unlock();
}

uint64_t tw_outside_from(uint64_t *registers, char *place) {
  struct tw_thread *me = ME;
  // It may have the lock already, and there is no collection any more that it could hold up.
  if (tw_ends_program(me)) return 0;
  tw_check_free();
  me->place = place;
  tw_goes_outside(me);
  return 0;
}

void tw_outside_end(void) {
  struct tw_thread *me = ME;
  if (tw_ends_program(me)) return;
  // It has no task that somebody could want to go on, so nobody takes its place.
  tw_is_back(me);
}

void tw_is_back_without_place(struct tw_thread *me) {
  // Whoever took the place has the lock of the scheduler until all that belongs to the call is with its new owners. Before that, this thread
  // must not go on: it would change `call`, and a stop would ask a stack that is not the one in use a moment later.
  tw_now_awaits_taker(me);
  tw_lock_tasks(), tw_unlock_tasks();
  lock();
  wait_until_others_go_on(me);
  unlock();
  tw_now_looks(me, false);
  me->reads = 0;
  me->lost_place = true;
}

bool tw_take_place(struct tw_thread *t) {
  enum tw_doing outside = TW_IS_OUTSIDE;
  return __atomic_compare_exchange_n(&t->doing, &outside, TW_HAS_LOST_PLACE, false, __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST);
}
