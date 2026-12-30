// Threads that run code of the program, what belongs to each of them, and how one stops the others for a collection. Between
// twinkle_threads.c, the collector (twinkle_heap.c) and the scheduler (twinkle_scheduler.h).
//
// **How a stop works.** Who wants one sets the word `asked` of the stack that each thread uses. A thread looks at it at a check, and
// when it needs more room for objects, and stands still then. A thread that waits for the system, or runs in a C library, has said
// that it is outside. It does not hold up a stop, and waits only if it comes back before the stop is over.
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
  char *limit;          // of its room, if the program sees none

  // Of stops.
  struct tw_thread *next; // of all
  enum { TW_RUNS, TW_STANDS, TW_IS_OUTSIDE } doing;
  struct tw_state *stack; // the one in use
  // Unless it runs: what the collector searches.
  char *place;
  uint64_t registers[TW_SAVED_REGISTERS];

  // Of the scheduler.
  char *fault_stack; // for `tw_handle_faults`
  volatile sig_atomic_t handles_fault;
  void *loop; // where its loop stopped (twinkle_loop.c)
  void (*last_function)(void); // for `tw_run_on_new_stack`
  // For the address sanitizer, which has to know about each switch.
  void *loop_sanitizer;
  const void *loop_stack;
  size_t loop_stack_size;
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
// In twinkle_heap.c. A thread that others may not see any more has no room for objects either.
void tw_close_room(struct tw_thread *thread);

// Everything that belongs to the thread goes from one stack to another one, which it uses from now on.
TW_INLINE void tw_take_along(struct tw_state *from, struct tw_state *to) {
  to->room = from->room;
  // Either this sees who stops the others, or that one sees this stack.
  __atomic_store_n(&to->room.thread->stack, to, __ATOMIC_SEQ_CST);
  if (TW_UNLIKELY(__atomic_load_n(&tw_stopper, __ATOMIC_SEQ_CST) != 0)) __atomic_fetch_or(&to->asked, TW_STAND_STILL, __ATOMIC_RELAXED);
}
// After this, nobody writes any more to a stack that no thread uses, so its memory can go.
void tw_forget_stack(void);

// After the first one, no other thread runs code of the program until the second one. False if somebody else has done
// the same, and it is over now. The thread that stops the others has `tw_heap_lock` in between.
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

// Around a call that may wait, both in the same function. In between the thread touches no object. `errno` has to be read
// before the second one.
uint64_t tw_outside_from(uint64_t *registers, char *place);
TW_INLINE void tw_outside_begin(void) {
  tw_save_and_call(TW_STATE->room.thread->registers, tw_outside_from);
}
void tw_outside_end(void);

// Tests are built with this. A thread that waits for something that does not come would only wait. So whenever somebody
// gives back the lock, the program looks who waits for what, and ends with a message if that has happened already.
#ifdef TW_CHECK_STOPS
// A thread runs, so if somebody stops the others, it was asked too. With the lock.
void tw_check_asked(void);
// The thread waits for something that is not in here.
void tw_check_outside(void);
// How many wait until the others go on.
int tw_threads_that_wait(void);
#else
#define tw_check_asked() ((void)0)
#define tw_check_outside() ((void)0)
#define tw_threads_that_wait() 0
#endif
