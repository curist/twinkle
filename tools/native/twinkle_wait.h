// Waiting for what happens outside of the program: a time, input, a socket. twinkle_wait.c does it, and only its own
// functions look at what is in these structs.
#pragma once

#include "twinkle.h"

#define TW_NEVER UINT64_MAX

enum tw_outcome {
  TW_READY,    // the system has something for it, maybe only an error
  TW_TOO_LATE, // the time was over first
  TW_STOPPED,  // somebody called `tw_stop_waiting`. The source may be gone
};

// A task that waits, on its own stack.
struct tw_wait {
  struct task *who;
  struct tw_source *source; // or null if it waits only for a time, or its source is gone
  struct tw_side *side;
  struct tw_wait *next;     // in the side
  uint64_t since, until;    // on the clock of tw_nanoseconds
  uint64_t number;          // counts, for those with the same time
  uint32_t place;           // in the heap, from 1
  void *what;               // for `answers` of the side
  bool pauses;              // only lets the outside have a turn, and goes on without waiting for the time
  bool rests;               // wants to know nothing of the system before the time is over
  enum tw_outcome outcome;
#ifdef TW_CHECK_WAITS // twinkle_wait_check.h
  struct tw_wait *other;
  uintptr_t waits;
  bool is_in_line, child_has_ended;
#endif
};

// Those that wait to read, or to write, in the order in which they get their turn.
struct tw_side {
  struct tw_wait *first, *last;
  struct tw_wait *served; // was told to go on and has not done so yet. Until then nobody else is
  // Null where the first one gets whatever there is. Otherwise an answer of the system can be for any of them, and for several: `take`
  // takes it, and then all go on for which `answers` is true.
  void (*take)(void);
  bool (*answers)(void *what);
};

// A number of the system for something open. It must stay where it is while somebody waits.
struct tw_source {
  int fd;
  uint32_t place; // among those that the system is asked about, from 1
  struct tw_side in, out;
};

// The task that runs waits until `side` of `source` is ready, or until a time. It gets behind all others that wait
// there, or before them if it had its turn and could not end what it wanted. Afterwards it has to find out anew whether
// what it works with still exists.
enum tw_outcome tw_wait_for(struct tw_source *source, struct tw_side *side, uint64_t until, bool before_others);
// The same, but the system is not asked before the time is over.
enum tw_outcome tw_rest(struct tw_source *source, struct tw_side *side, uint64_t until);
// Whether a new one would have to get in line.
static inline bool tw_is_awaited(const struct tw_side *side) { return side->first || side->served; }
// Wakes all that wait for this. To be called before the number of the system is closed.
void tw_stop_waiting(struct tw_source *source);
uint64_t tw_in_ms(int64_t ms);

// ── Between this and the scheduler (twinkle_loop.c) ───────────────────────────────────────

// Whether the outside comes before the tasks that are ready.
extern bool tw_outside_first;
// Waits until something has happened, and wakes one task for it. False if nobody waits. Null until somebody does, so
// that a program without anything to wait for does not contain what is for it.
extern bool (*tw_look_outside)(void);

// For a turn that ends although the task could go on: gives it to whoever waits for the outside. False if nobody does. Null
// as above.
extern bool (*tw_pause)(void);

struct task *tw_task_that_runs(void);
// Ends the turn. Whoever gets the task wakes it.
void tw_park(void);
void tw_wake(struct task *t);
