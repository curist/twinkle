// Threads that run code of the program, what belongs to each of them, and how one stops the others for a collection. Between
// twinkle_threads.c, the collector (twinkle_heap.c) and the scheduler (twinkle_scheduler.h).
//
// **How a stop works.** Who wants one sets the word `asked` of the stack that each thread uses. A thread looks at it at a check, and
// when it needs more room for objects, and stands still then. A thread that waits for the system, or runs in a C library, has said
// that it is outside. It does not hold up a stop, and waits only if it comes back before the stop is over.
//
// **A short call takes no lock.** The thread writes `doing`, and then looks whether somebody stops all. Who stops all writes that first, and then looks at `doing`
// of each. So at least one of the two sees the other, when a call begins and when it ends. It is a compare and swap at the end, since the watcher may
// have given the place of the thread to another one meanwhile, and only one of the two can win. outside_model.py tries all orders.
//
// A thread that stands still or is outside has written down its registers, and where its stack ends. From there on the
// collector searches it, whoever collects. It is done the same way for the thread that collects.
#pragma once

#include "twinkle.h"
#include "twinkle_processor.h"

#include <pthread.h>
#include <signal.h>

struct tw_thread {
  // Of the collector (twinkle_heap.c).
  int64_t in_collector; // what boot/collector has for it
  int64_t marker;       // while threads mark together, or 0 if it has not helped yet (twinkle_marking.c)
  bool has_objects;     // to mark
  char *limit;          // of its room, if the program sees none

  // Of stops.
  struct tw_thread *next, *next_asleep; // of all, and of those that sleep
  bool sleeps;                          // until somebody wakes it up
  pthread_cond_t wakes_up;
  // With the lock, except that a thread goes outside and comes back without it. In a call only a compare and swap may change it. The last one is outside as well.
  enum tw_doing { TW_RUNS, TW_STANDS, TW_IS_OUTSIDE, TW_HAS_LOST_PLACE } doing;
  struct tw_state *stack; // the one in use
  // Unless it runs: what the collector searches.
  char *place;
  uint64_t registers[TW_SAVED_REGISTERS];
  // What a call reads while the thread is outside, or null.
  const void *reads;
  // The call of a task that runs on the stack of the thread (twinkle_on_thread.h). Without one, `of` is null.
  struct tw_call {
    struct task *of;
    void *c;
    size_t size;
    bool was_seen; // by whoever looks for long ones (twinkle_turns.c)
  } call;

  // Of the scheduler (twinkle_loop.c).
  struct tw_thread *next_worker; // of all that give turns. Only grows
  struct tw_thread *next_idle;
  // The stack of the task that has its turn here, or null, and how many turns began. For who looks after long ones (twinkle_turns.c).
  struct tw_state *has_turn;
  uint64_t turns, turns_seen;
  struct range *range;    // where that stack is, or null (twinkle_ranges.c)
  // An idle thread waits here until it is called.
  pthread_mutex_t bed;
  pthread_cond_t called_up;
  bool is_called;
  // Back from a call in which somebody took the place (`tw_take_out_of_call`), and may not run a task before there is another one. Only for the thread itself.
  bool lost_place;
  char *fault_stack; // for `tw_handle_faults`
  volatile sig_atomic_t handles_fault;
  pthread_t system; // its name there, since it has that stack
  struct tw_trace *is_asked; // for a trace of where it is, by a signal (twinkle_where.c). Null when that is there
  void *loop; // where its loop stopped (twinkle_loop.c). Null while that runs, and when the thread ends the program
  void (*last_function)(void); // for `tw_run_on_new_stack`
  // For the address sanitizer, which has to know about each switch.
  void *loop_sanitizer;
  const void *loop_stack;
  size_t loop_stack_size;
  void *loop_fiber; // the same for the thread sanitizer
  char random[256]; // bytes from the system that nobody has got yet, the first `random_left` of these
  uint32_t random_left;
  bool has_tasks, has_output; // the lock of the scheduler, and that of the output
#ifdef TW_CHECK_STOPS
  bool rests, was_woken; // idle, and what happened to it since. For who has its `bed`
  bool awaits_taker;     // comes back from a call, and somebody has taken its task out of it
  bool looks;            // has just changed `doing` for a call, and not yet done what follows from that
#endif
};

// All threads between `tw_thread_begins` and `tw_thread_ends`. For those who have `tw_heap_lock`.
extern struct tw_thread *tw_threads;
// For the blocks that threads take from the heap, and for everything about stops. Who has it makes no object, and does not wait
// for anything else.
extern pthread_mutex_t tw_heap_lock;
// Who stops the others, or null.
extern struct tw_thread *tw_stopper;

// The thread runs code of the program from now on, on the stack in use, or does not any more. The memory of `thread` is used
// in between, and can be for another one afterwards. Whoever faults may read it at any time, so it is never given back.
void tw_thread_begins(struct tw_thread *thread);
void tw_thread_ends(void);
// Whether it stands still, and whether it is in a call or waits. Others may ask at any time.
TW_INLINE bool tw_stands(const struct tw_thread *thread) { return __atomic_load_n(&thread->doing, __ATOMIC_SEQ_CST) == TW_STANDS; }
TW_INLINE bool tw_is_outside(const struct tw_thread *thread) { return __atomic_load_n(&thread->doing, __ATOMIC_SEQ_CST) >= TW_IS_OUTSIDE; }
// For a thread that is about to start another one, which gets this from it: no signal of the program comes to it. Gives back what to set
// afterwards. A fault in the thread itself still ends the program. What happens to one that is held back is not defined, and macOS runs into it
// for ever.
sigset_t tw_hold_back_signals(void);
// A thread that nobody waits for, on a small stack of the system. False if the system gives none. Without signals, none of the program comes
// to it.
bool tw_start_thread(void *(*f)(void *), void *data, bool signals);
// Whoever starts a thread says so here. Only a program that has never had a second one can split (twinkle_tests.c).
extern bool tw_threads_were_started;
// In twinkle_heap.c. A thread that others may not see any more has no room for objects either.
void tw_close_room(struct tw_thread *thread);

#ifdef TW_CHECK_STOPS
TW_INLINE void tw_now_looks(struct tw_thread *thread, bool so) { __atomic_store_n(&thread->looks, so, __ATOMIC_SEQ_CST); }
TW_INLINE void tw_now_awaits_taker(struct tw_thread *thread) { __atomic_store_n(&thread->awaits_taker, true, __ATOMIC_SEQ_CST); }
#else
#define tw_now_looks(thread, so) ((void)0)
#define tw_now_awaits_taker(thread) ((void)0)
#endif

// Everything that belongs to the thread goes from one stack to another one, which it uses from now on.
TW_INLINE void tw_take_along(struct tw_state *from, struct tw_state *to) {
  to->room = from->room;
  // Either this sees who stops the others, or that one sees this stack.
  __atomic_store_n(&to->room.thread->stack, to, __ATOMIC_SEQ_CST);
  if (TW_UNLIKELY(__atomic_load_n(&tw_stopper, __ATOMIC_SEQ_CST) != 0)) __atomic_fetch_or(&to->asked, TW_STAND_STILL, __ATOMIC_RELAXED);
}

// After the first one, no other thread runs code of the program until the second one. False if somebody else has done
// the same, and it is over now. The thread that stops the others has `tw_heap_lock` in between, but not while it marks (twinkle_marking.h).
uint64_t tw_stop_from(uint64_t *registers, char *place);
TW_INLINE bool tw_stop_others(void) {
  return tw_save_and_call(TW_STATE->room.thread->registers, tw_stop_from);
}
void tw_go_on(void);
// For who was asked. Comes back when nobody stops the others any more, which can be at once.
uint64_t tw_stand_from(uint64_t *registers, char *place);
TW_INLINE void tw_stand_still(void) {
  tw_save_and_call(TW_STATE->room.thread->registers, tw_stand_from);
}

// Around something that may wait, for the loop of a thread, both in the same function. In between the thread touches no object. Tasks have `tw_call` (twinkle_on_thread.h).
uint64_t tw_outside_from(uint64_t *registers, char *place);
TW_INLINE void tw_outside_begin(void) { tw_save_and_call(TW_STATE->room.thread->registers, tw_outside_from); }
void tw_outside_end(void);

// What both are made of. From the first one on nobody waits for this thread. What the collector searches has to be written down before.
void tw_tell_stopper(void);
TW_INLINE void tw_goes_outside(struct tw_thread *me) {
  tw_now_looks(me, true);
  __atomic_store_n(&me->doing, TW_IS_OUTSIDE, __ATOMIC_SEQ_CST);
  if (TW_UNLIKELY(__atomic_load_n(&tw_stopper, __ATOMIC_SEQ_CST) != 0)) tw_tell_stopper();
  tw_now_looks(me, false);
}
// The thread runs again, and nobody stops the others. False if it has lost its place meanwhile.
void tw_stand_after_call(struct tw_thread *me);
void tw_is_back_without_place(struct tw_thread *me);
TW_INLINE bool tw_is_back(struct tw_thread *me) {
  enum tw_doing outside = TW_IS_OUTSIDE;
  tw_now_looks(me, true);
  if (TW_UNLIKELY(!__atomic_compare_exchange_n(&me->doing, &outside, TW_RUNS, false, __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST))) {
    tw_is_back_without_place(me);
    return false;
  }
  if (TW_UNLIKELY(__atomic_load_n(&tw_stopper, __ATOMIC_SEQ_CST) != 0)) tw_stand_after_call(me);
  tw_now_looks(me, false);
  me->reads = 0; // not before, since the collector may look at it
  return true;
}
// If the thread is in a call of a task (twinkle_on_thread.c), adds what led to the call.
void tw_trace_task_of_call(struct tw_trace *trace);
// For `tw_take_out_of_call`: whether the thread is in a call now, and nobody else has taken its place.
bool tw_take_place(struct tw_thread *thread);

// For those who have `tw_heap_lock`, and wait for something of a stop. It is free while the thread sleeps. Who wakes one that does not sleep does
// nothing.
extern struct tw_thread *tw_asleep; // all of them
// How many of them stand still, and could mark. Who comes back from a call without a place sleeps too, but is none of them.
extern uint32_t tw_can_help;
#ifdef TW_CHECK_STOPS
extern uint64_t tw_slept_after_calls; // how often one came back from a call, and had to sleep
#endif
void tw_fall_asleep(struct tw_thread *me);
void tw_wake_up(struct tw_thread *t);
// Instead of only giving back `tw_heap_lock`, for the checks below.
void tw_unlock_heap(void);

// ── The lock of the scheduler ─────────────────────────────────────────────────────────────

// For all that threads share to give turns to tasks: queues, channels, results, and who waits for what (twinkle_loop.c). Who waits for
// this lock counts as running, and holds up whoever wants to collect. So nobody who has it makes an object, passes a check, goes
// outside or waits for anything. It is for a few steps, and goes along when a task ends its turn. The second one also
// calls another thread, if there is something for it to do. Each function that needs the lock says so with `tw_check_tasks`.
void tw_lock_tasks(void);
void tw_unlock_tasks(void);
// The same for a thread of the runtime that has no `tw_state`, and took the lock itself.
void tw_unlock_without_state(void);

// ── Checks for tests ──────────────────────────────────────────────────────────────────────

// Tests are built with -DTW_CHECK_STOPS. A thread that waits for something that does not come would only wait. So whenever somebody
// gives back the lock, the program looks who waits for what, and ends with a message if that has happened already.
#ifdef TW_CHECK_STOPS
// A thread runs, so if somebody stops the others, it was asked too. With the lock.
void tw_check_asked(void);
// That this thread has stopped all others.
void tw_check_stopped(void);
// The thread waits for something that is not in here.
void tw_check_outside(void);
// Others use this while the task waits, so it cannot be on a stack.
void tw_check_not_on_stack(const void *at);
// How many wait until the others go on.
int tw_threads_that_wait(void);
// Ends the program without a trace, for which it would need locks and stacks while others still run.
_Noreturn void tw_wrong(const char *what);
// The one who looks after long turns has no state (twinkle_turns.c).
bool tw_is_watcher(void);
#define tw_check_tasks()                                                                       \
  ((void)(tw_is_watcher() || TW_STATE->room.thread->has_tasks || (tw_wrong("something of the scheduler is used without its lock"), 0)))
#else
#define tw_check_tasks() ((void)0)
#define tw_check_asked() ((void)0)
#define tw_check_stopped() ((void)0)
#define tw_check_outside() ((void)0)
#define tw_check_not_on_stack(at) ((void)0)
#define tw_threads_that_wait() 0
#endif
