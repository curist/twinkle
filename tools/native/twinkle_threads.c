// See twinkle_threads.h.
#include "twinkle_threads.h"

#include <unistd.h>

struct tw_thread *tw_threads, *tw_stopper;
pthread_mutex_t tw_heap_lock = PTHREAD_MUTEX_INITIALIZER;

#define ME (TW_STATE->room.thread)

// Something that threads wait for, with the lock.
struct moment {
  pthread_cond_t came;
  int untold; // those that wait and were not woken since
};
static struct moment all_stand = {PTHREAD_COND_INITIALIZER, 0}, others_go_on = {PTHREAD_COND_INITIALIZER, 0};

static bool somebody_runs(void) {
  for (const struct tw_thread *t = tw_threads; t; t = t->next) {
    if (t->doing == TW_RUNS) return true;
  }
  return false;
}

#ifdef TW_CHECK_STOPS
_Noreturn void tw_wrong(const char *what) {
  fprintf(stderr, "error: internal: %s\n", what);
  fflush(stderr);
  _exit(70);
}
static void check_waits(void) {
  if (!tw_stopper && others_go_on.untold) tw_wrong("a thread stands still, and nobody told it that the others go on");
  if (tw_stopper && all_stand.untold && !somebody_runs()) tw_wrong("a thread waits until all stand still, and nobody told it that they do");
}
static void check_others_stand(void) {
  for (const struct tw_thread *t = tw_threads; t; t = t->next) {
    if (t != tw_stopper && t->doing == TW_RUNS) tw_wrong("a thread runs while another one has stopped all");
  }
}
void tw_check_asked(void) {
  if (tw_stopper && !(__atomic_load_n(&TW_STATE->asked, __ATOMIC_RELAXED) & TW_STAND_STILL)) tw_wrong("a thread goes on, because nobody asked it to stand still");
}
void tw_check_not_on_stack(const void *at) {
  if ((uintptr_t)at - ((uintptr_t)TW_STATE & -TW_SPAN) < TW_SPAN) tw_wrong("a task waits, and others need something that is on its stack");
}
int tw_threads_that_wait(void) {
  pthread_mutex_lock(&tw_heap_lock);
  int count = others_go_on.untold;
  pthread_mutex_unlock(&tw_heap_lock);
  return count;
}
void tw_check_outside(void) {
  if (tw_ends_program(ME)) return;
  if (ME->doing != TW_IS_OUTSIDE) tw_wrong("a thread waits for something, and has not said that it is outside");
}
#else
#define check_waits()
#define check_others_stand()
#endif

static void lock(void) { pthread_mutex_lock(&tw_heap_lock); }
static void unlock(void) {
  check_waits();
  pthread_mutex_unlock(&tw_heap_lock);
}
static void wait_for(struct moment *m) {
  m->untold++;
  check_waits();
  pthread_cond_wait(&m->came, &tw_heap_lock);
}
static void tell(struct moment *m) {
  m->untold = 0;
  pthread_cond_broadcast(&m->came);
}

#ifdef TW_CHECK_STOPS
void tw_check_free(void) {
  struct tw_thread *me = ME;
  if (me && me->has_tasks) tw_wrong("a thread could stop here for a collection, and has the lock of the scheduler");
  if (__atomic_load_n(&tw_has_memory, __ATOMIC_RELAXED) == TW_STATE) tw_wrong("a thread could stop here for a collection, and has the lock of the memory for buffers");
}
#endif

// With the lock. The watcher looks without it, and what it sees can be over a moment later.
static void now_does(struct tw_thread *t, int what) { __atomic_store_n(&t->doing, what, __ATOMIC_RELAXED); }

// This thread does not run any more.
static void does(struct tw_thread *me, int what) {
  tw_check_asked();
  tw_check_free();
  now_does(me, what);
  if (tw_stopper && !somebody_runs()) tell(&all_stand);
}

static void wait_until_others_go_on(struct tw_thread *me) {
  while (tw_stopper) wait_for(&others_go_on);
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

bool tw_start_thread(void *(*f)(void *), void *data, bool signals) {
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
  unlock();
}

// ── Stops ─────────────────────────────────────────────────────────────────────────────────

uint64_t tw_stop_from(uint64_t *registers, char *place) {
  struct tw_thread *me = ME;
  me->place = place;
  tw_check_free();
  lock();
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
  while (somebody_runs()) wait_for(&all_stand);
  check_others_stand();
  return true;
}

void tw_go_on(void) {
  check_others_stand();
  now_does(tw_stopper, TW_RUNS);
  __atomic_store_n(&tw_stopper, (struct tw_thread *)0, __ATOMIC_SEQ_CST);
  tell(&others_go_on);
  unlock();
}

uint64_t tw_stand_from(uint64_t *registers, char *place) {
  struct tw_thread *me = ME;
  me->place = place;
  lock();
  if (tw_stopper) does(me, TW_STANDS);
  wait_until_others_go_on(me);
  unlock();
  return 0;
}

uint64_t tw_outside_from(uint64_t *registers, char *place) {
  struct tw_thread *me = ME;
  // It may have this lock already, and there is no collection any more that it could hold up.
  if (tw_ends_program(me)) return 0;
  me->place = place;
#ifdef TW_CHECK_STOPS
  if (me->lost_place) tw_wrong("a task runs, and its thread has no place");
#endif
#ifdef TW_LONG_CALLS
  if (TW_STATE->task) tw_lose_place();
#endif
  lock();
  does(me, TW_IS_OUTSIDE);
  unlock();
  return 0;
}

void tw_outside_end(void) {
  struct tw_thread *me = ME;
  if (tw_ends_program(me)) return;
  lock();
  wait_until_others_go_on(me);
  me->reads = 0; // not before, since the collector may look at it
  if (TW_UNLIKELY(me->lost_place)) {
    unlock();
    tw_come_back();
    return;
  }
  unlock();
}

bool tw_take_place(struct tw_thread *t) {
  // Nobody waits for the lock of the scheduler while all stand still, so whoever has it may wait for this one.
  lock();
  bool takes = t->doing == TW_IS_OUTSIDE && !t->lost_place;
  if (takes) t->lost_place = true;
  unlock();
  return takes;
}
