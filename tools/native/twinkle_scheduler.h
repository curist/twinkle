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
// Nothing here makes an object between looking at one of these states and changing it: a collection could come in between,
// and with several threads other tasks.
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

struct task {
  struct task *next; // in its queue
  struct task *older, *newer; // of all that have not ended
  uint64_t started;           // counts
  struct tw_task *seen_as;    // what the program has, null for the top level
  enum { NOT_STARTED, READY, IN_CHANNEL, FOR_TASK, OUTSIDE, ENDED } state;
  struct tw_state *stack; // the state at its end, or null
  void *place; // where it stopped, null while it runs
  void *sanitizer;
  // The function until the task starts, then what it sends, or what it waited for, and its result in the end.
  tw_ref value;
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

// Everything that the scheduler changes, but for what is in twinkle_wait.c. With several threads, one lock is for all of that.
#define KEPT_STACKS 16
extern struct tw_tasks {
  struct tw_queue ready;
  struct task top;        // the top level of the program
  struct task *newest;    // of the others that have not ended
  uint32_t count;         // without the top level
  uint64_t started;       // how many tasks there were
  struct task *latest;    // had the last turn, null if it has ended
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
  char *last_range;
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
  t->next = 0;
  if (q->last) q->last->next = t;
  else q->first = t;
  q->last = t;
}
static struct task *take(struct tw_queue *q) {
  struct task *t = q->first;
  if (t && !(q->first = t->next)) q->last = 0;
  return t;
}

// ── Tasks that have not ended ─────────────────────────────────────────────────────────────

static void remember(struct task *t) {
  t->older = tw_tasks.newest;
  if (tw_tasks.newest) tw_tasks.newest->newer = t;
  tw_tasks.newest = t;
  tw_tasks.count++;
}
static void forget(struct task *t) {
  if (t->older) t->older->newer = t->newer;
  if (t->newer) t->newer->older = t->older;
  else tw_tasks.newest = t->older;
  tw_tasks.count--;
}

// ── Turns ─────────────────────────────────────────────────────────────────────────────────

// Lets the loop go on. Comes back when the task gets another turn, and never if it has ended.
static void end_turn(void) {
  struct task *me = current;
#ifdef TW_ASAN
  __sanitizer_start_switch_fiber(me->state == ENDED ? 0 : &me->sanitizer, TW_STATE->room.thread->loop_stack, TW_STATE->room.thread->loop_stack_size);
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
struct tw_state *tw_get_stack(void);
void tw_give_back_stack(struct tw_state *stack);
// From now on, an overflow is an error of the task that runs.
void tw_handle_faults(void);

// twinkle_loop.c. The task that runs has ended.
_Noreturn void tw_end_task(void);

// twinkle_tasks.c
void tw_make_failure(struct task *t);
void tw_add_unasked(struct tw_failure *failure, struct tw_task *of);
_Noreturn void tw_fail_with(const char *message, size_t length, const struct tw_trace *trace);
_Noreturn void tw_end_program(const struct tw_failure *f);
