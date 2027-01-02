// Calls that may wait: into the system, or into a C library. They run on the stack of the thread, and not on that of their task (docs/design/long-calls.md).
//
//   struct reading r = {.path = name};   // all that the function gets, and all that it gives back
//   tw_call(read_it, &r);                // runs `read_it(&copy of r)` there, and copies it back
//
// **The function sees only the struct.** While it runs, the stack of the task can be somewhere else, and another one be at its addresses. So the struct holds no address of
// anything else on that stack, and the function gives nothing back in another way. `errno` belongs in the struct too, since the task may go on in another thread. What
// the function gets from `malloc` stays where it is.
//
// In between, the thread is outside (twinkle_threads.h): it does not hold up a collection, and touches no object, except for the bytes that `tw_call_with` names.
// If somebody needs the place of the thread or the range of the task meanwhile, the call goes on alone, and the task waits for its next turn when it is over.
//
// The loop of a thread makes calls as well, for example to write what is left of the output. It is on that stack already.
#pragma once

#include "twinkle_threads.h"

// Runs `f(c)`, and gives back `c`, unless somebody took the task out of the call. Then it gives null, and `tw_get_results` has what came out of it.
void *tw_call_below(struct task *t, void *c, void (*f)(void *), size_t size, struct tw_thread *me);
void tw_get_results(void *c, size_t size);
void tw_call_from_loop(void (*f)(void *), void *c);
// For the handler of faults: goes on here, below the loop, when the call has used up the stack.
_Noreturn void tw_call_overflowed(void);

// Always a part of the function around it. So clang knows the size, and copies a small struct with a few instructions.
__attribute__((always_inline)) static inline void tw_call_sized(void (*f)(void *), void *c, size_t size) {
  struct tw_state *stack = TW_STATE;
  struct tw_thread *me = stack->room.thread;
  char *loop = me->loop;
  if (TW_UNLIKELY(!loop)) {
    tw_call_from_loop(f, c);
    return;
  }
  void *there = loop - TW_PLACE_SIZE % 16 - ((size + 15) & ~(size_t)15); // where a stack pointer may be
  memcpy(there, c, size);
  void *back = tw_call_below(stack->task, there, f, size, me);
  if (TW_LIKELY(back != 0)) memcpy(c, back, size);
  else tw_get_results(c, size);
}
#define tw_call(f, c) tw_call_sized(f, c, sizeof *(c))
// The same for a function that reads the bytes of an object. No place on a stack need lead to it any more.
#define tw_call_with(bytes, f, c) (TW_STATE->room.thread->reads = (bytes), tw_call_sized(f, c, sizeof *(c)))
