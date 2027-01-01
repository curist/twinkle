// What the parts of the scheduler share: stacks (twinkle_stacks.c) and who has which (twinkle_ranges.c), tasks and channels (twinkle_tasks.c), and the loop that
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
//   TW_TASK_STATS=1      a variable of the environment: prints at the end how many stacks came from the system, how often
//                        one was copied, and what the scheduler still holds
//   -DTW_RANGES=N        for tests: after so many stacks, tasks share them (twinkle_ranges.c). With 1 nearly each turn copies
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
  enum { NOT_STARTED, READY, HAS_TURN, TO_SEND, TO_RECEIVE, FOR_TASK, OUTSIDE, ENDED } state;
  struct range *range;    // where its stack is, or null before it starts
  struct tw_state *stack; // the state at its end, or null
  void *place; // where it stopped, null while it runs
  char *copy;  // of its stack from there on, while another one is in its range. Or null
  void *results; // of a call that went on without it, until it goes on itself. Or null
  bool was_stopped; // could have gone on when its last turn ended
  void *sanitizer, *fiber; // for the one of addresses, and the one of threads
  // The function until the task starts, then what it sends, or what it waited for, and its result in the end.
  tw_ref value;
  uint64_t stopped; // the number of its last stop
  bool closed;                // the channel that it waited for
  struct tw_failure *failure; // like `value`, if there is none because of an error
  struct error *error;        // that it ended with
  bool asked;                 // whether anybody waited for this one
  struct tw_queue waiting;
  // For who asks where it is (twinkle_where.c): the number of the task that it waits for, and what it waits for outside, or null.
  uint64_t awaits;
  const struct tw_wait *waits;
};
static inline bool is_in_channel(const struct task *t) { return t->state == TO_SEND || t->state == TO_RECEIVE; }

// An error before it is an object. The memory is not that of the collector. Behind the message are the `count` addresses
// of its trace.
struct error {
  size_t length, count;
  char message[];
};

// A stack, and those who share it. None is ever given back, only the memory of a deep one: with the page tables that the system needs for so many
// addresses, a stack costs 32 KB on macOS and 12 KB on Linux, and to make one takes far longer than all else that starts a task.
#ifndef TW_RANGES
#define TW_RANGES 1024
#endif
struct range {
  struct tw_state *stack;
  struct task *in;       // whose stack is there, or null
  uint32_t tasks;        // that started there and have not ended
  struct tw_thread *user; // may change `in` without the lock. Null if no thread uses it
  bool has_memory;       // since a task used it, and until it was emptied
  struct tw_queue line;  // of those that are ready, but somebody else uses it
  struct range *older, *newer; // of those that nobody uses
};

// Everything that the scheduler changes, but for what is in twinkle_wait.c. For who has the lock.
extern struct tw_tasks {
  pthread_mutex_t lock;
  // All that give turns, how many they are, how many of them are not idle, and those that are.
  struct tw_thread *workers, *idle;
  uint32_t worker_count, busy;
  uint32_t away; // are in a long call. They are not idle, and do not count as busy
  bool too_many; // another thread should have come, and there may be no more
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
  // Of the ranges that no thread uses: those with tasks, by when they were left, and those without any, linked by `newer`.
  struct range *oldest, *newest_range, *unused_ranges;
  uint32_t range_count, unused_count, empty_count; // of the unused ones, so many have no memory
  uint32_t in_lines;       // how many tasks are in the line of a range
  uint64_t copies, copied; // how often a stack was copied aside, and how many bytes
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
#ifdef TW_CHECK_STOPS
  if (q->last == t) tw_wrong("a task gets a turn before it has stopped, since it is in a queue twice");
#endif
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
#ifdef TW_TSAN
// Around everything that changes what the sanitizer knows about the fiber of this thread. A signal in the middle of that finds neither the old one nor the
// new one. Then the sanitizer fails a check of its own, and waits for itself for ever. So signals wait.
#define WITHOUT_SIGNALS(call)                                                                  \
  do {                                                                                         \
    sigset_t before_ = tw_hold_back_signals();                                                 \
    call;                                                                                      \
    pthread_sigmask(SIG_SETMASK, &before_, 0);                                                 \
  } while (0)
#endif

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
  WITHOUT_SIGNALS(__tsan_switch_to_fiber(TW_STATE->room.thread->loop_fiber, 0));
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

// twinkle_stacks.c. Null if the system has no addresses for it. Takes no lock.
struct tw_state *tw_new_stack(void);
// So much of a stack keeps its memory for whoever uses it next.
#define TW_KEPT_DEPTH ((size_t)256 << 10)
// Whether calls went deeper than that, and what gives back the memory there.
bool tw_was_deep(const struct tw_state *stack);
void tw_empty_stack(struct tw_state *stack);
// All of it but for the page with the state. For one that no task uses.
void tw_empty_unused_stack(struct tw_state *stack);
// From now on, an overflow is an error of the task that runs.
void tw_handle_faults(void);
// For the handler of a signal: the thread of the program that it has interrupted, or null for any other. Needs `tw_handle_faults` in that thread.
struct tw_thread *tw_interrupted_thread(const void *signal_context);

// twinkle_ranges.c. A task that is ready gets its range for a turn, also its first. False if another one uses it: then the task is in its
// line, and is ready again later.
bool tw_take_range(struct task *t);
// After that, without the lock: its stack is where it belongs. That of a new task is still to be made.
void tw_move_in(struct task *t);
// The turn of a thread is over, or its task is out of the call. With the lock.
void tw_leave_range(struct tw_thread *user, bool ended);
#ifdef TW_CHECK_STOPS
// For system/ranges.c: called when a stack is about to be copied aside, or back.
extern void (*tw_while_copying)(bool aside);
#endif
#ifdef TW_LONG_CALLS
// For tests: at once, although nobody needs the range.
void tw_put_aside(struct task *t);
#endif
// Shows the collector the stack of a task that waits or is in a call, wherever it is, and the place of a reference in the state at its end.
void tw_look_at_stack(const struct task *t, void (*place)(tw_ref *), void (*words)(char *from, char *to));

// twinkle_on_thread.c. The task of the call that the thread is in waits from now on, and what belongs to the thread is with its loop.
void tw_leave_call(struct tw_thread *t);
// twinkle_trace.c. The same as `tw_trace_calls` behind those that are there, for a stack that is `moved` from where it belongs.
void tw_trace_more_calls(struct tw_trace *trace, const void *frame, const struct tw_state *stack, ptrdiff_t moved);
// The same from a place on, as `tw_switch` leaves it. The function that stopped there can be one of Twinkle: the C compiler puts functions of the runtime into
// those that call them, and then no frame returns to it.
void tw_trace_place(struct tw_trace *trace, const char *place, const struct tw_state *stack, ptrdiff_t moved);

// twinkle_loop.c. The task that runs has ended.
_Noreturn void tw_end_task(void);
// If the thread is in a call of a task, that task loses its place and its range, and others can have them. The call goes on. False if it is in none. With the lock.
bool tw_take_out_of_call(struct tw_thread *t);
#ifdef TW_CHECK_STOPS
// For system/long_calls.c: called when the place is taken, and the rest is not done yet.
extern void (*tw_while_taking)(struct tw_thread *t);
#endif

// twinkle_tasks.c
void tw_make_failure(struct task *t);
void tw_add_unasked(struct tw_failure *failure, struct tw_task *of);
_Noreturn void tw_fail_with(const char *message, size_t length, const struct tw_trace *trace);
_Noreturn void tw_end_program(const struct tw_failure *f);
