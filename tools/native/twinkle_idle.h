// A program that has waited for a while collects, moves its objects together, and gives all memory back that it does not use. See
// docs/design/idle-memory.md.
//
// The thread that asks the system (twinkle_wait.c) does it, when all others are idle. So only the system can bring work, or a time that comes. It looks for
// both after each step, and ends early then.
//
// No thread is started for this, neither at the start of a program nor for a collection. A program without tasks may call `fork`, which keeps only the
// thread that calls it.
#pragma once

#include "twinkle.h"

// For a thread that is about to wait for the system, with the lock of the scheduler: after how many ms it should call `tw_use_idle_time`, or -1 if there would be
// nothing to win. If `others_work`, that can change while it waits.
int tw_idle_after(bool others_work);
// Without the lock. `work_has_come` is asked after each step.
void tw_use_idle_time(bool (*work_has_come)(void));

#ifdef TW_COLLECTOR
enum tw_kind_of_step { TW_MARKS, TW_CHOOSES, TW_FINDS_PLACES, TW_MOVES, TW_GIVES_BACK, TW_EMPTIES_STACKS, TW_KINDS_OF_STEPS };
#ifdef TW_CHECK_STOPS
// A test can do something after each step.
extern void (*tw_while_idle)(enum tw_kind_of_step step);
#endif

// How much moves between two looks for work, see `choose` in boot/collector/move.tw.
#ifndef TW_MOVED_AT_ONCE
#define TW_MOVED_AT_ONCE ((int64_t)2 << 20)
#endif
// So many blocks.
#ifndef TW_LOOKED_AT_AT_ONCE
#define TW_LOOKED_AT_AT_ONCE 4096
#endif
#ifndef TW_GIVEN_BACK_AT_ONCE
#define TW_GIVEN_BACK_AT_ONCE ((int64_t)8 << 20)
#endif

// In twinkle_heap.c. False if it has ended early.
bool tw_tidy_heap(bool (*work_has_come)(void));
struct tw_heap_size {
  size_t memory; // of all blocks
  size_t in_use; // after the last collection
} tw_heap_size(void);
#endif

// In twinkle_ranges.c: stacks that no task uses and that still have memory. The first one needs the lock of the scheduler, and the second one takes it. False if it has ended early.
uint32_t tw_stacks_to_empty(void);
bool tw_empty_unused_stacks(bool (*work_has_come)(void));
