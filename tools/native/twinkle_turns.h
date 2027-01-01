// When the turn of a task ends although it could go on. Between twinkle_turns.c and the scheduler (twinkle_loop.c).
//
// Every 10 ms a thread that runs no code of the program looks at each task that had its turn then and still has it. If others wait, it asks
// the task to stop. So a turn takes 10 to 20 ms, and longer only if nobody waits for it. The task ends its turn at the next check,
// see `tw_check`.
//
// It also takes the place of a thread that is in a long call (twinkle_loop.c). While calls hold all places and a task is ready, it looks at them again after 50 µs,
// and later each time that it finds no long one, up to 10 ms. So a call is long after 50 to 100 µs if there have been others, and a program with many short
// calls costs little. Turns do not get shorter by this.
//
// Tests cannot depend on a clock, and not on several threads. With -DTW_TASK_SEED there is one thread, and nobody who looks at a clock. The
// order is that of Wasm, where no turn ends that way. If then the variable TW_TASK_SEED of the environment is a number, turns end after a
// random number of checks, and any of those that are ready is next. The same number does the same again, as long as the
// program itself does not wait for a time or for something outside.
//
// -DTW_THREADS=N, also for tests, is another number of threads than that of the processors which the program may use.
#pragma once

#include "twinkle.h"

// The most checks in one turn with a seed. For tests that have to know when one is over at the latest.
#ifndef TW_LONGEST_TURN
#define TW_LONGEST_TURN 1024
#endif

// How many threads may give turns. Always the same number, also for `Task.parallelism`.
uint32_t tw_most_threads(void);
// Before the first task.
void tw_prepare_turns(void);
// On this thread a turn begins on the stack with this state, and ends. The second one is for who has the lock of the scheduler: afterwards
// nobody writes to that stack any more.
void tw_turn_begins(struct tw_state *stack);
void tw_turn_ends(void);
// From now on, turns that take too long are ended. Does nothing if they are already.
void tw_watch_turns(void);
// In nanoseconds: between two looks at turns, and at least between two looks at calls.
#define TW_TURN 10000000
#define TW_SHORTEST_PAUSE 50000
// How long the next pause is after one of this length, and whether the look after it has taken a place. For who has the lock, and here only for tests.
uint64_t tw_next_pause(uint64_t pause, bool took_place);
// What happens every 10 ms. For who has the lock, and here only for programs that let time pass themselves (system/waits.c).
void tw_look_at_turns(void);
// A thread is about to give a turn. For who has the lock.
void tw_somebody_runs(void);
// A number below `n`. Without a seed always 0. For who has the lock.
uint32_t tw_any_of(uint32_t n);
