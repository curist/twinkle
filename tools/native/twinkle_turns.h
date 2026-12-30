// When the turn of a task ends although it could go on. Between twinkle_turns.c and the scheduler (twinkle_tasks.c).
//
// Every 10 ms a second thread, which runs no code of the program, looks whether the task that had the turn then still has it, and
// asks it to stop. So a turn takes 10 to 20 ms, and longer only if nobody waits for it. The task ends its
// turn at the next check, see `tw_check`.
//
// Tests cannot depend on a clock. With -DTW_TASK_SEED there is no such thread, and the order is that of Wasm, where no turn
// ends that way. If then the variable TW_TASK_SEED of the environment is a number, turns end after a random number
// of checks, and any of those that are ready is next. The same number does the same again, as long as the
// program itself does not wait for a time or for something outside.
#pragma once

#include "twinkle.h"

// The most checks in one turn with a seed. For tests that have to know when one is over at the latest.
#ifndef TW_LONGEST_TURN
#define TW_LONGEST_TURN 1024
#endif

// Before the first task.
void tw_prepare_turns(void);
// A turn begins on the stack with this state, and ends.
void tw_turn_begins(struct tw_state *stack);
void tw_turn_ends(void);
// From now on, turns that take too long are ended. Does nothing if they are already.
void tw_watch_turns(void);
// Nobody asks a state that had its turn before this call any more, so its memory can go.
void tw_forget_state(void);
// Around a wait for the system, while no task has a turn.
void tw_nobody_runs(bool so);
// A number below `n`. Without a seed always 0.
uint32_t tw_any_of(uint32_t n);
