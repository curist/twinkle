// The loops that give turns to tasks. Each thread has one. Each task has a stack of its own, also the first one, which runs the top level
// of the program, and so has each loop: a task that has to wait puts itself in a queue and switches to the loop of its thread, which
// switches to the next task that can go on. So nobody runs on a stack when it is given back. Each stack has a `tw_state` at its end.
// That is why the loops do not stay on the stacks that the system gave us.
//
// **Threads.** The system's first one runs the first loop. Others start when a task could go on and no thread is idle, up to the
// number of processors that the program may use, and one more for each that is in a long call (see "Places"). They stay until the program ends. A thread without anything to do is idle, and one that
// gives back the lock while there is something to do calls it. Only one is called at a time: it calls the next one, if there is still
// something left when it has taken a task. So tasks that only hand the turn to each other do not wake up everybody each time.
//
// With one thread, tasks have their turns in the order of `createTaskScheduler` in tools/js_runtime/runtime.mjs.
#include "twinkle_scheduler.h"
#include "twinkle_tests.h"
#include "twinkle_turns.h"
#include "twinkle_wait.h"

#include <unistd.h>

struct tw_tasks tw_tasks = {.lock = PTHREAD_MUTEX_INITIALIZER};
static struct tw_thread first_thread;
// Set once, before the first task.
static tw_ref (*call_function)(tw_ref);
static void (*prepare)(void), (*program)(void);
// How many threads may run tasks at the same time, and how many there may be in all.
#ifndef TW_MOST_THREADS
#define TW_MOST_THREADS 1000
#endif
static uint32_t most_places, most_threads = TW_MOST_THREADS;
// The signals that the program held back when it began.
static sigset_t held_back;

#define ME (TW_STATE->room.thread)

// ── The lock ──────────────────────────────────────────────────────────────────────────────

#ifdef TW_COUNT_TURNS
// How many turns there were, how often somebody took the lock and had to wait for it, and for how long.
static uint64_t turn_count, lock_count, waits_for_lock, ns_for_lock;
#define COUNT(name, n) __atomic_fetch_add(&name, n, __ATOMIC_RELAXED)
static void take_lock(void) {
  COUNT(lock_count, 1);
  if (!pthread_mutex_trylock(&tw_tasks.lock)) return;
  uint64_t before = tw_nanoseconds();
  pthread_mutex_lock(&tw_tasks.lock);
  COUNT(waits_for_lock, 1);
  COUNT(ns_for_lock, tw_nanoseconds() - before);
}
#else
#define COUNT(name, n) ((void)0)
static void take_lock(void) { pthread_mutex_lock(&tw_tasks.lock); }
#endif

void tw_lock_tasks(void) {
  tw_check_free();
  take_lock();
  ME->has_tasks = true;
}

static void give_lock(void) {
#ifdef TW_CHECK_STOPS
  if (!ME->has_tasks) tw_die("internal: a thread gives back the lock of the scheduler, and does not have it");
#endif
  ME->has_tasks = false;
  pthread_mutex_unlock(&tw_tasks.lock);
}

#ifdef TW_CHECK_STOPS
// With several threads a program can go on although somebody was forgotten, and only waits when nobody is left who does something. So
// each time the lock is taken, what the numbers say has to be what is there.
static void check_threads(void) {
  uint32_t idle = 0;
  for (const struct tw_thread *t = tw_tasks.idle; t; t = t->next_idle) idle++;
  for (struct tw_thread *t = tw_tasks.workers; t; t = t->next_worker) {
    pthread_mutex_lock(&t->bed);
    if (t->rests && t->is_called && !t->was_woken) tw_wrong("a thread was called, and nobody woke it");
    pthread_mutex_unlock(&t->bed);
  }
  // Those that were started and have not come yet are no workers.
  if (tw_tasks.busy + tw_tasks.away + idle != tw_tasks.worker_count) tw_wrong("the number of threads that have something to do is wrong");
  if (tw_tasks.busy > most_places) tw_wrong("more threads run tasks than there are places");
  if (tw_tasks.somebody_comes && !tw_tasks.busy) tw_wrong("nobody comes");
}
#else
#define check_threads()
#endif

static void call(struct tw_thread *idle) {
  pthread_mutex_lock(&idle->bed);
  idle->is_called = true;
#ifdef TW_CHECK_STOPS
  idle->was_woken = true;
#endif
  pthread_cond_signal(&idle->called_up);
  pthread_mutex_unlock(&idle->bed);
}

static bool start_worker(void);

// Whom somebody has to call who has just given back the lock.
struct coming {
  struct tw_thread *idle;
  bool starts;
  void (*tell)(void); // the one that waits for the system, or null
};
TW_INLINE struct coming who_comes(void) {
  struct coming c = {0};
  bool all_work = !tw_tasks.somebody_comes && tw_tasks.busy == most_places && tw_tasks.ready.first;
  if (!tw_tasks.somebody_comes && tw_tasks.busy < most_places && (tw_tasks.ready.first || (tw_outside && tw_outside->needs_somebody()))) {
    if ((c.idle = tw_tasks.idle)) tw_tasks.idle = c.idle->next_idle;
    else if (tw_tasks.worker_count < most_threads) c.starts = true;
    else tw_tasks.too_many = true;
    if (c.idle || c.starts) {
#ifdef TW_CHECK_STOPS
      if (tw_tasks.somebody_comes) tw_wrong("two threads were called at once");
#endif
      tw_tasks.somebody_comes = true;
      tw_tasks.busy++;
      tw_tasks.worker_count += c.starts;
    }
  }
  // Who waits for the system can take a turn as well, or has to ask it something else.
  if (tw_outside && tw_outside->must_be_told(all_work)) c.tell = tw_outside->tell;
  return c;
}
static void call_who_comes(struct coming c) {
  if (c.tell) c.tell();
  if (c.idle) call(c.idle);
  while (c.starts && !start_worker()) {
    // The system gives no more. Then this is as many as there can be.
    pthread_mutex_lock(&tw_tasks.lock);
    tw_tasks.somebody_comes = false;
    tw_tasks.busy--;
    most_threads = --tw_tasks.worker_count;
    c = who_comes();
    pthread_mutex_unlock(&tw_tasks.lock);
    if (c.tell) c.tell();
    if (c.idle) call(c.idle);
  }
}

void tw_unlock_tasks(void) {
  struct coming c = who_comes();
  give_lock();
  if (TW_UNLIKELY(c.idle || c.starts || c.tell)) call_who_comes(c);
}
void tw_unlock_without_state(void) {
  struct coming c = who_comes();
  pthread_mutex_unlock(&tw_tasks.lock);
  call_who_comes(c);
}

// ── Turns ─────────────────────────────────────────────────────────────────────────────────

_Noreturn void tw_end_task(void) {
  current->state = ENDED;
  end_turn();
  __builtin_unreachable();
}

static void start_task(void) {
#ifdef TW_ASAN
  __sanitizer_finish_switch_fiber(0, 0, 0);
#endif
  if (current == &tw_tasks.top) {
    program();
  } else {
    tw_ref function = current->value;
    current->value = 0;
    current->value = call_function(function);
    TW_NOW_SHARED(current->value);
  }
  tw_end_task();
}

// The task has ended. Nobody has the lock at the start, and this thread at the end.
static void finish(struct task *t) {
  struct tw_state *stack = t->stack;
  bool was_deep = tw_was_deep(stack);
  t->stack = t->place = 0;
  t->range = 0;
  stack->task = 0;
#ifdef TW_TSAN
  WITHOUT_SIGNALS(__tsan_destroy_fiber(t->fiber));
#endif
  if (t->error) {
    free(t->results); // It may have run out of stack before it fetched them.
    tw_make_failure(t);
  }
  tw_lock_tasks();
  tw_turn_ends();
  if (t != &tw_tasks.top) {
    struct tw_task *seen_as = t->seen_as;
    if (t->failure) t->failure->asked = t->asked;
    seen_as->failure = t->failure;
    seen_as->result = t->value;
    seen_as->runs = 0;
    if (t->failure && !t->asked) tw_add_unasked(t->failure, seen_as);
    for (struct task *w; (w = take(&t->waiting));) {
      w->value = t->value;
      w->failure = t->failure;
      wake(w);
    }
    forget(t);
    free(t);
  }
  if (was_deep) {
    // Nobody else uses it until then.
    tw_unlock_tasks();
    tw_empty_stack(stack);
    tw_lock_tasks();
  }
  tw_leave_range(ME, true);
}

static void take_along(struct tw_state *from, struct tw_state *to) {
  tw_take_along(from, to);
#ifdef TW_CHECK_STOPS
  if (to->room.thread != from->room.thread || to->room.next != from->room.next || to->room.limit != from->room.limit) {
    tw_wrong("a stack is used without what belongs to its thread");
  }
#endif
}

// With the lock, before and after. In between others have it. Nothing happens if another task runs where this one has its stack.
// While the task runs, nobody searches the stack here, neither for what is alive nor for what must not move. So there can be no reference to an
// object in any function between `loop` and `tw_switch`.
static void give_turn(struct task *t) {
  bool starts = t->state == NOT_STARTED;
#ifdef TW_CHECK_STOPS
  check_threads();
  if (!starts && (t->state != READY || !t->place)) tw_wrong("a task gets a turn before it has stopped");
  if (ME->lost_place) tw_wrong("a thread gives a turn, and has no place");
#endif
  // Before this, since the one who has the range can go into a call, and somebody has to look at that.
  tw_somebody_runs();
  if (!tw_take_range(t)) return;
  t->state = HAS_TURN;
  tw_unlock_tasks();
  COUNT(turn_count, 1);

  tw_move_in(t);
  if (starts) {
    // What another one left there, down to what belongs to the thread.
    memset(t->stack, 0, offsetof(struct tw_state, asked));
    t->stack->task = t;
#ifdef TW_TSAN
    WITHOUT_SIGNALS(t->fiber = __tsan_create_fiber(0));
#endif
    t->place = tw_new_place((char *)t->stack, start_task);
  }
  tw_turn_begins(t->stack);
  take_along(TW_STATE, t->stack);
  void *place = t->place;
  t->place = 0;
#ifdef TW_ASAN
  __sanitizer_start_switch_fiber(&ME->loop_sanitizer, tw_start_of_stack(t->stack), TW_STACK_SIZE);
#endif
#ifdef TW_TSAN
  WITHOUT_SIGNALS(__tsan_switch_to_fiber(t->fiber, 0));
#endif
  tw_switch(&ME->loop, place);
#ifdef TW_ASAN
  __sanitizer_finish_switch_fiber(ME->loop_sanitizer, 0, 0);
#endif
  ME->loop = 0;
  if (t->state == ENDED) {
    take_along(t->stack, TW_STATE);
    finish(t);
    return;
  }
#ifdef TW_TSAN
  __tsan_mutex_pre_lock(&tw_tasks.lock, 0);
  __tsan_mutex_post_lock(&tw_tasks.lock, 0, 0);
#endif
  t->stopped = ++tw_tasks.stops;
  // Back from a call that went on without the task. Its range may have somebody else.
  if (ME->lost_place) return;
  take_along(t->stack, TW_STATE);
  tw_turn_ends();
  tw_leave_range(ME, false);
}

// ── For twinkle_wait.c ────────────────────────────────────────────────────────────────────

const struct tw_outside *tw_outside;
enum tw_first tw_outside_first;
struct task *tw_task_that_runs(void) { return current; }
bool tw_somebody_is_ready(void) { return tw_tasks.ready.first; }
bool tw_has_other_threads(void) { return most_places > 1 || tw_tasks.worker_count > 1; }
// Nobody knows what a long call does, so it counts too.
bool tw_others_work(void) { return tw_tasks.busy + tw_tasks.away > 1; }
void tw_park(const struct tw_wait *wait) {
  current->state = OUTSIDE;
  current->waits = wait;
  end_turn();
}
void tw_wake(struct task *t) { wake(t); }
void tw_let_next_go(void) {
  current->was_stopped = true;
  wake(current);
  end_turn();
}

void tw_let_others_go(void) {
  tw_lock_tasks();
  if (tw_outside && tw_outside->pause()) return;
  if (tw_tasks.ready.first || current->range->line.first) {
    tw_let_next_go();
  } else {
    tw_unlock_tasks();
    tw_turn_begins(TW_STATE);
  }
}

void tw_end_tasks(void) {
#ifdef TW_COUNT_TURNS
  tw_say("threads: %u, turns: %" PRIu64 ", lock taken: %" PRIu64 ", waited for it: %" PRIu64 " times, %.3f ms\n", tw_tasks.worker_count,
          turn_count, lock_count, waits_for_lock, (double)ns_for_lock / 1e6);
#endif
  char *on = getenv("TW_TASK_STATS");
  if (!on || !strcmp(on, "0")) return;
  tw_say("stacks from the system: %u, kept: %u; tasks: %u, failures: %zu; copies of stacks: %" PRIu64 ", bytes: %" PRIu64 "\n",
          tw_tasks.range_count, tw_tasks.unused_count, tw_tasks.count, tw_tasks.unasked_count, tw_tasks.copies, tw_tasks.copied);
}

// ── The end ───────────────────────────────────────────────────────────────────────────────

// The error has the trace of whoever stopped last among those that still wait.
static _Noreturn void deadlock(const char *message) {
  struct task *last = tw_tasks.top.state == ENDED ? 0 : &tw_tasks.top;
  for (struct task *t = tw_tasks.newest; t; t = t->older) {
    if (!last || t->stopped > last->stopped) last = t;
  }
  struct tw_trace trace;
  tw_move_in(last);
  tw_trace_calls(&trace, TW_FRAME_OF_PLACE(last->place), last->stack);
  tw_end_with(message, strlen(message), &trace);
}

// Nobody can go on, and nothing from outside will change that. All other threads are idle, and nobody calls them any more.
static _Noreturn void end(void) {
  give_lock();
  bool channel = is_in_channel(&tw_tasks.top), task = tw_tasks.top.state == FOR_TASK;
  for (const struct task *t = tw_tasks.newest; t; t = t->older) {
    channel |= is_in_channel(t);
    task |= t->state == FOR_TASK;
  }
  if (channel) deadlock("task deadlock: remaining tasks are all blocked on channels/awaits");
  if (task) deadlock("task deadlock: remaining tasks are all blocked awaiting each other");
  // Of several that failed, the one that was started first.
  const struct tw_failure *first = 0;
  for (size_t i = 0; i < tw_tasks.unasked_count; i++) {
    const struct tw_failure *f = tw_tasks.unasked[i].failure;
    if (!f->asked && (!first || f->started < first->started)) first = f;
  }
  if (first) tw_end_program(first);
  tw_reaches_outside("the end");
  tw_test_reaches_end();
  tw_exit(0);
}

// ── The loop ──────────────────────────────────────────────────────────────────────────────

// The one that has been ready for longest, or any of some with a seed. But never the last one of several: that may have ended
// its turn just now, for the sake of the others.
static struct task *take_next(void) {
  struct task *before = 0, *t = tw_tasks.ready.first;
  for (uint32_t i = tw_any_of(8); i && t->next && t->next->next; i--) t = (before = t)->next;
  if (!before) return take(&tw_tasks.ready);
  before->next = t->next;
  return t;
}

// Until somebody calls this thread. With the lock, before and after.
static void rest(void) {
  struct tw_thread *me = ME;
  me->next_idle = tw_tasks.idle;
  tw_tasks.idle = me;
  tw_unlock_tasks();
  // A call of C may have gone deep there (twinkle_on_thread.c).
  if (tw_was_deep(TW_STATE)) tw_empty_stack(TW_STATE);
  tw_outside_begin();
  tw_check_outside();
  pthread_mutex_lock(&me->bed);
#ifdef TW_CHECK_STOPS
  me->rests = true;
  me->was_woken = false;
#endif
  while (!me->is_called) pthread_cond_wait(&me->called_up, &me->bed);
  me->is_called = false;
#ifdef TW_CHECK_STOPS
  me->rests = false;
#endif
  pthread_mutex_unlock(&me->bed);
  tw_outside_end();
  tw_lock_tasks();
  tw_tasks.somebody_comes = false;
}
static void be_idle(void) {
  check_threads();
  tw_tasks.busy--;
  rest();
}

// ── Places ────────────────────────────────────────────────────────────────────────────────
// A place is the right to run tasks. Every thread that is not idle has one, or is in a long call and has lost it: somebody looks after these (twinkle_turns.c),
// and then another thread runs tasks in its place. So a call that waits for another task does not keep that one from its turn, and there can be
// more threads than places. The call goes on without its task, which waits for its next turn when the call has ended (twinkle_on_thread.c).

#ifdef TW_CHECK_STOPS
void (*tw_while_taking)(struct tw_thread *t);
#endif

bool tw_take_out_of_call(struct tw_thread *t) {
#ifdef TW_CHECK_STOPS
  __atomic_store_n(&t->awaits_taker, false, __ATOMIC_SEQ_CST);
#endif
  if (!tw_take_place(t)) return false;
#ifdef TW_CHECK_STOPS
  if (tw_while_taking) tw_while_taking(t);
#endif
  tw_tasks.busy--;
  tw_tasks.away++;
  tw_leave_call(t);
  __atomic_store_n(&t->has_turn, (struct tw_state *)0, __ATOMIC_RELAXED);
  tw_leave_range(t, false);
  return true;
}

// With the lock, for a thread that has come back and has left its task.
static void find_place(void) {
  check_threads();
  ME->lost_place = false;
  tw_tasks.away--;
  if (tw_tasks.busy < most_places) tw_tasks.busy++;
  else rest();
}

// With the lock.
static _Noreturn void give_turns(void) {
  for (;;) {
    if (TW_UNLIKELY(ME->lost_place)) find_place();
    bool looks = tw_outside && tw_outside->needs_somebody();
    if (tw_tasks.ready.first && !(looks && tw_outside_first)) {
      give_turn(take_next());
    } else if (tw_output_is_left()) {
      // A program that waits shows what it has printed.
      tw_unlock_tasks();
      tw_flush_output();
      tw_lock_tasks();
    } else if (looks) {
      tw_outside->look();
    } else if (tw_tasks.busy == 1 && !tw_tasks.away) {
      end();
    } else {
      be_idle();
    }
  }
}

// This thread gives turns from now on. It gets the lock.
static void begin(struct tw_thread *me) {
#ifdef TW_ASAN
  // Not from the first switch, since a thread may only go on with tasks that others have started.
  me->loop_stack = tw_start_of_stack(TW_STATE);
  me->loop_stack_size = TW_STACK_SIZE;
#endif
  pthread_mutex_init(&me->bed, 0);
  pthread_cond_init(&me->called_up, 0);
#ifdef TW_TSAN
  me->loop_fiber = __tsan_get_current_fiber();
#endif
  tw_thread_begins(me);
  tw_handle_faults();
  tw_lock_tasks();
  me->next_worker = tw_tasks.workers;
  tw_tasks.workers = me;
}

static _Noreturn void first_loop(void) {
#ifdef TW_ASAN
  __sanitizer_finish_switch_fiber(0, 0, 0);
#endif
  prepare();
  tw_prepare_turns();
  pthread_sigmask(SIG_SETMASK, 0, &held_back);
  most_places = call_function ? tw_most_threads() : 1;
  tw_tasks.worker_count = tw_tasks.busy = 1;
  begin(&first_thread);
  add(&tw_tasks.ready, &tw_tasks.top);
  give_turns();
}

// ── More threads ──────────────────────────────────────────────────────────────────────────

struct beginning {
  struct tw_thread *thread;
  void *place;
};

static _Noreturn void other_loop(void) {
#ifdef TW_ASAN
  __sanitizer_finish_switch_fiber(0, 0, 0);
#endif
  begin(ME);
  tw_tasks.somebody_comes = false;
  give_turns();
}

static void *go_to_other_loop(void *data) {
  struct beginning b = *(struct beginning *)data;
  free(data);
  // Who started this one can hold back all of them.
  pthread_sigmask(SIG_SETMASK, &held_back, 0);
#ifdef TW_ASAN
  __sanitizer_start_switch_fiber(0, tw_start_of_stack(b.thread->stack), TW_STACK_SIZE);
#endif
  void *never;
  tw_switch(&never, b.place);
  __builtin_unreachable();
}

// False if the system gives none.
static bool start_worker(void) {
  struct tw_state *stack = tw_new_stack();
  if (!stack) return false;
  struct tw_thread *new = resized(0, sizeof *new);
  *new = (struct tw_thread){0};
  stack->room.thread = new;
  new->stack = stack;
  struct beginning *b = resized(0, sizeof *b);
  *b = (struct beginning){new, tw_new_place((char *)stack, other_loop)};
  // If not, what was made for it stays. Nobody asks again.
  return tw_start_thread(go_to_other_loop, b, true);
}

_Noreturn void tw_run(void (*first)(void), void (*run_program)(void), tw_ref (*call)(tw_ref)) {
  prepare = first;
  program = run_program;
  call_function = call;
  struct tw_state *stack = tw_new_stack();
  if (!stack) {
    // All else needs a stack with a state.
    tw_say("error: no address space for the stack\n");
    _exit(1);
  }
  stack->room.thread = &first_thread;
#ifdef TW_ASAN
  __sanitizer_start_switch_fiber(0, tw_start_of_stack(stack), TW_STACK_SIZE);
#endif
  void *never;
  tw_switch(&never, tw_new_place((char *)stack, first_loop));
  __builtin_unreachable();
}
