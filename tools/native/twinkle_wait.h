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

// A task that waits. Not on its stack, where nobody may look meanwhile (twinkle_ranges.c).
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
  bool in_use;            // somebody reads or writes, see `tw_try_use`. Until then nobody else is told either
  // Null where the first one gets whatever there is. Otherwise an answer of the system can be for any of them, and for several: `take`
  // takes it, and then all go on for which `answers` is true.
  void (*take)(void);
  bool (*answers)(void *what);
};

// A number of the system for something open. It must stay where it is while somebody waits, and so cannot be on the stack of a task.
struct tw_source {
  int fd;
  uint32_t place; // among those that the system is asked about, from 1
  struct tw_side in, out;
};

// **One at a time.** Whoever wants to read or write uses the side: nobody else does until it has said that it is done, and nobody else is
// told that the system has something. So pieces of two that write do not get mixed, and what the system has for one is not gone when another
// one was told of it as well. The call of the system itself is made without the lock.
//
// All of these are for who has the lock of the scheduler (`tw_lock_tasks`), and has it again when they return.

// False if somebody else uses it or is first, and then the task has to wait. With `before_others` it does not matter who is in line.
bool tw_try_use(struct tw_side *side, bool before_others);
// To be called when it is done.
void tw_end_use(struct tw_source *source, struct tw_side *side);
// The task that runs waits until the system has something for `side` of `source`, or until a time. After TW_READY it uses the side, and
// after anything else it does not. It gets behind all others that wait there, or before them if it used the side until now
// (`had_turn`) and could not end what it wanted. Afterwards it has to find out anew whether what it works with still exists.
enum tw_outcome tw_wait_for(struct tw_source *source, struct tw_side *side, uint64_t until, bool had_turn);
// For one that used the side and waits only for the time. The system is not asked before that.
void tw_rest(struct tw_source *source, struct tw_side *side, uint64_t until);
// Whether somebody waits there.
static inline bool tw_is_awaited(const struct tw_side *side) { return side->first || side->served; }
// Wakes all that wait for this. To be called before the number of the system is closed.
void tw_stop_waiting(struct tw_source *source);

// Closes a number that somebody may have waited for, and nobody does any more. A thread that waits for the system may still ask about it. Then
// that one is told and closes it when it has come back, and wakes `closer`, or nobody if that is null. False if so. Until then the number is taken.
// Otherwise the system could give it to the next one while it still looks at it for us, and macOS does not come back from `close` before
// it has stopped looking. Who closes has the lock, without which that thread could not do anything.
bool tw_close(int fd, struct task *closer);

uint64_t tw_in_ms(int64_t ms);

// ── Between this and the scheduler (twinkle_loop.c) ───────────────────────────────────────

// What the scheduler calls, all but the last one with its lock. Null until somebody waits, so that a program without anything to wait for
// does not contain what is for it.
extern const struct tw_outside {
  // Whether somebody waits, and no thread asks the system for it.
  bool (*needs_somebody)(void);
  // Whether a thread waits for the system now.
  bool (*is_asked)(void);
  // Asks the system, and wakes one task if something has happened for it, or all of them (`TW_ALL_DUE_FIRST`). Waits until then, unless a
  // task is ready.
  void (*look)(void);
  // How often somebody did when no task was ready. Only then nobody waits for the outside longer than for the others.
  uint64_t (*looks)(void);
  // For a turn that ends although the task could go on: gives it to whoever waits for the outside. False if nobody does, or if
  // another thread asks the system already. Otherwise it comes back without the lock when the task has its next turn.
  bool (*pause)(void);
  // Whether the thread that waits for the system has to come back: because it should ask something else, or because there
  // is something ready and all other threads have a turn (`all_work`). True only once, and then `tell` has to be called.
  bool (*must_be_told)(bool all_work);
  void (*tell)(void);
} *tw_outside;
// Whether the outside comes before the tasks that are ready, once. A yield lets one task from there go on, as in Wasm. If there was always
// somebody ready for a while, all go on that are due by then. They get behind those that are ready, so neither side keeps the other one from its turns.
extern enum tw_first { TW_READY_FIRST, TW_ONE_FIRST, TW_ALL_DUE_FIRST } tw_outside_first;

// What a wait is for, and until when at most, or TW_NEVER. With the lock.
enum tw_awaited { TW_A_TIME, TW_A_TURN, TW_INPUT, TW_A_PROGRAM, TW_A_CONNECTION };
enum tw_awaited tw_what_it_waits_for(const struct tw_wait *wait, uint64_t *until);

struct task *tw_task_that_runs(void);
bool tw_somebody_is_ready(void);
bool tw_has_other_threads(void);
// Whether any of them has something to do, also in a call into C or the system. With the lock.
bool tw_others_work(void);
// Ends the turn. Whoever gets the task wakes it. The lock goes along, and the task comes back without it. `wait` is for who asks where the task is, and null for
// what has none.
void tw_park(const struct tw_wait *wait);
void tw_wake(struct task *t);
// The same for a turn that ends although the task could go on: it is the last one of those that are ready.
void tw_let_next_go(void);
