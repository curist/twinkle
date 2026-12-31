// What the parts of the scheduler share: stacks (twinkle_stacks.c), tasks and channels (twinkle_tasks.c), and the loop that
// gives turns (twinkle_loop.c). No other file looks at what is in here.
//
// They do what `createTaskScheduler` in tools/js_runtime/runtime.mjs does for Wasm, and in the same order, because a program
// sees the order.
// Whatever a task needs to go on with is in its `struct task`, which exists until it ends and is in one queue at
// most. What others can ask for later is in an object that the program holds: `tw_task`, `tw_channel`. When nobody
// can reach one of these any more, the collector frees it with the results and values in it. It
// looks at the tasks that have not ended, with their stacks, and at the errors that nobody has asked for.
//
// One lock is for all of it, `tw_lock_tasks` in twinkle_threads.h. Nobody who has it makes an object: whoever collects waits for all
// others, and one of these can wait for the lock. So new objects are there before it is taken, and what depends on them is looked at
// after that.
//
// A task that waits is in a queue before all of its registers are saved, so nobody may take it out until they are. That is why the lock
// goes along to the loop, which gives it back.
//
//   TW_TASK_STATS=1      a variable of the environment: prints at the end how many stacks came from the system, and
//                        what the scheduler still holds
#pragma once

#include "twinkle_threads.h"

#if defined(__has_feature)
#if __has_feature(address_sanitizer)
#define TW_ASAN
#include <sanitizer/common_interface_defs.h>
#endif
#endif
#ifdef TW_TSAN
#include <sanitizer/tsan_interface.h>
#endif

struct task {
  struct task *next; // in its queue
  struct task *older, *newer; // of all that have not ended
  uint64_t started;           // counts
  struct tw_task *seen_as;    // what the program has, null for the top level
  enum { NOT_STARTED, READY, HAS_TURN, IN_CHANNEL, FOR_TASK, OUTSIDE, ENDED } state;
  struct tw_state *stack; // the state at its end, or null
  void *place; // where it stopped, null while it runs
  void *sanitizer, *fiber; // for the one of addresses, and the one of threads
  // The function until the task starts, then what it sends, or what it waited for, and its result in the end.
  tw_ref value;
  uint64_t stopped; // the number of its last stop
  bool closed;                // the channel that it waited for
  struct tw_failure *failure; // like `value`, if there is none because of an error
  struct error *error;        // that it ended with
  bool asked;                 // whether anybody waited for this one
  struct tw_queue waiting;
};

// An error before it is an object. The memory is not that of the collector. Behind the message are the `count` addresses
// of its trace.
struct error {
  bool exits;
  int code;
  size_t length, count;
  char message[];
};

// So many stacks wait for the next tasks, with the memory that they have used. To give one back and get another one takes the system longer than all else
// that starts a task.
#define KEPT_STACKS 1024

// Everything that the scheduler changes, but for what is in twinkle_wait.c. For who has the lock.
extern struct tw_tasks {
  pthread_mutex_t lock;
  // All that give turns, how many they are, how many of them are not idle, and those that are.
  struct tw_thread *workers, *idle;
  uint32_t worker_count, busy;
  // One was called because there is something to do, and has not looked yet what it is. Until then nobody else is.
  bool somebody_comes;
  struct tw_queue ready;
  struct task top;        // the top level of the program
  struct task *newest;    // of the others that have not ended
  uint32_t count;         // without the top level
  uint64_t started;       // how many tasks there were
  uint64_t stops;         // how often a task stopped
  // The errors that nobody has asked for yet, because the first of them is reported in the end. Other entries stay
  // until the next collection. `of` is null when the program cannot reach the task any more.
  struct unasked {
    struct tw_failure *failure;
    struct tw_task *of;
  } *unasked;
  size_t unasked_count, unasked_room;
  // Stacks for the next tasks, see twinkle_stacks.c.
  struct tw_state *kept_stacks[KEPT_STACKS];
  int kept_count;
  uint64_t new_stacks;
} tw_tasks;

// The task that runs, null for the loop.
#define current (TW_STATE->task)

// ── Memory ────────────────────────────────────────────────────────────────────────────────

static void *resized(void *old, size_t size) {
  void *p = realloc(old, size);
  if (!p) tw_die("the system has no more memory");
  return p;
}

static void add(struct tw_queue *q, struct task *t) {
  tw_check_tasks();
  t->next = 0;
  if (q->last) q->last->next = t;
  else q->first = t;
  q->last = t;
}
static struct task *take(struct tw_queue *q) {
  tw_check_tasks();
  struct task *t = q->first;
  if (t && !(q->first = t->next)) q->last = 0;
  return t;
}

// ── Tasks that have not ended ─────────────────────────────────────────────────────────────

static void remember(struct task *t) {
  tw_check_tasks();
  t->older = tw_tasks.newest;
  if (tw_tasks.newest) tw_tasks.newest->newer = t;
  tw_tasks.newest = t;
  tw_tasks.count++;
}
static void forget(struct task *t) {
  tw_check_tasks();
  if (t->older) t->older->newer = t->newer;
  if (t->newer) t->newer->older = t->older;
  else tw_tasks.newest = t->older;
  tw_tasks.count--;
}

// ── Turns ─────────────────────────────────────────────────────────────────────────────────

// Lets the loop go on, which gets the lock. Comes back without it when the task gets another turn, maybe in another thread. A task that has
// ended does not have the lock here, and does not come back.
static void end_turn(void) {
  struct task *me = current;
#ifdef TW_CHECK_STOPS
  if (me->state != ENDED && !TW_STATE->room.thread->has_tasks) tw_wrong("a task gives back the lock of the scheduler before it has stopped");
#endif
#ifdef TW_ASAN
  __sanitizer_start_switch_fiber(me->state == ENDED ? 0 : &me->sanitizer, TW_STATE->room.thread->loop_stack, TW_STATE->room.thread->loop_stack_size);
#endif
#ifdef TW_TSAN
  // For this sanitizer each stack is a thread, and one of these does not give back the lock of another one.
  if (me->state != ENDED) {
    __tsan_mutex_pre_unlock(&tw_tasks.lock, 0);
    __tsan_mutex_post_unlock(&tw_tasks.lock, 0);
  }
  __tsan_switch_to_fiber(TW_STATE->room.thread->loop_fiber, 0);
#endif
  tw_switch(&me->place, TW_STATE->room.thread->loop);
#ifdef TW_ASAN
  __sanitizer_finish_switch_fiber(me->sanitizer, 0, 0);
#endif
}

static void wake(struct task *t) {
  t->state = READY;
  add(&tw_tasks.ready, t);
}

// ── Between the parts ─────────────────────────────────────────────────────────────────────

// twinkle_stacks.c. The first one gives null if the system has no addresses for it.
struct tw_state *tw_new_stack(void);
// Another one ends the program if there is none.
struct tw_state *tw_stack_from_system(void);
// Whether calls went so deep that it is not worth to keep it.
bool tw_was_deep(const struct tw_state *stack);
// No thread uses it any more. Without the lock.
void tw_drop_stack(struct tw_state *stack);
// From now on, an overflow is an error of the task that runs.
void tw_handle_faults(void);

// twinkle_loop.c. The task that runs has ended.
_Noreturn void tw_end_task(void);

// twinkle_tasks.c
void tw_make_failure(struct task *t);
void tw_add_unasked(struct tw_failure *failure, struct tw_task *of);
_Noreturn void tw_fail_with(const char *message, size_t length, const struct tw_trace *trace);
_Noreturn void tw_end_program(const struct tw_failure *f);
