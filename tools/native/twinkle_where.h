// Where all tasks are, and what each of them waits for: an answer to "why does it hang?". Tests that take too long ask for it (twinkle_test_limits.c), and a debugger
// can do the same later.
//
// **Who asks is a thread that has nothing else to do,** and none of the program. So no handler of a signal looks at anything that somebody else may be changing.
//
// 1. All threads are asked to stand still, as for a collection. Who passes a check stops there, and the place has a line in the source. A thread in a call of C or of the system is
//    outside and goes on, and the place of its task is written down.
// 2. Who does not answer runs C code, or the runtime itself. A signal interrupts it for a moment, and its handler follows the calls on its own stack. Then it goes on.
// 3. With the lock of the scheduler all tasks are there to be looked at.
//
// Nobody waits for ever for any of these: what is not to be had after TW_ANSWER_MS is missing, and a note says so. A thread can hang while it has a lock, and then the answer is less, but never late.
#pragma once

#include "twinkle_threads.h"

#ifndef TW_ANSWER_MS
#define TW_ANSWER_MS 500
#endif
// So many different places. How many tasks are in others is only counted.
#define TW_MOST_PLACES 20

// Tasks with the same calls that do the same.
struct tw_place {
  uint64_t count;
  enum tw_does {
    TW_WORKS,
    TW_CALLS, // C or the system
    TW_IS_READY,
    TW_HAS_NOT_STARTED,
    TW_SENDS,
    TW_RECEIVES,
    TW_AWAITS_TASK,
    TW_AWAITS_TIME,
    TW_AWAITS_INPUT,
    TW_AWAITS_PROGRAM,
    TW_AWAITS_CONNECTION,
  } does;
  uint64_t number;  // of the task, or 0 for the top level. Of several, that of the oldest
  uint64_t awaits;  // the number of the task that it waits for, or 0 if these are several
  uint64_t time;    // nanoseconds until it goes on by itself. Of several, the longest
  struct tw_trace trace;
};
struct tw_places {
  uint32_t count;
  struct tw_place at[TW_MOST_PLACES + 1]; // the last one is for the next that comes
  uint64_t left_out; // tasks in other places
  // What could not be found out, or null.
  const char *note;
};

// For a thread with a state that is none of those of the program (`tw_threads`). Those stand still from now on. Who lets them go on has to give back what this
// takes: nobody needs that yet. Null if there is no memory.
const struct tw_places *tw_find_tasks(void);
// What the tasks there do, as text for people: "task 3 waits for input". `top` is the name of the top level.
void tw_describe_place(const struct tw_place *place, const char *top, char *text, size_t size);
