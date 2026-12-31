// Marking with several threads. Between the collector (twinkle_heap.c), those who stand still meanwhile (twinkle_threads.c), and
// twinkle_marking.c.
//
// **How it works.** The thread that collects begins alone. When it has marked some objects and there are many left, it wakes one of the
// threads that stand still, which are there anyway, and hands over the older half of what it still has to look at. Whoever has enough does
// the same from time to time, as long as somebody has nothing to do. So a thread is only woken when there is work for it, a small
// heap wakes nobody, and nobody has to guess how large a heap is. A thread that has nothing left sleeps, and all is marked when no
// thread has anything.
//
// **Who helps:** only threads that have a place to run tasks (twinkle_loop.c) and stand still. So there are never more than places, and each has a processor. Those that
// are outside do not help: idle ones of the scheduler, those that wait for the system, and those in a call. Who comes back from a call meanwhile stands still like the
// others if it still has its place. If not, it only sleeps, and is not counted as one that could help. Otherwise those who mark would keep looking for its help.
#pragma once

#include "twinkle_threads.h"

#ifdef TW_COLLECTOR

// The program holds what was added to the first marker. After this, all that it leads to is marked. For who has stopped the others. In
// between, `tw_heap_lock` is free: who comes back from outside sleeps, since the others are still stopped.
void tw_mark(int64_t heap);
// The same alone, and without the lock. After every few objects it asks whether it should go on. Returns false if not, and then it is as if the collection
// had not begun.
#ifndef TW_IN_ONE_STEP
#define TW_IN_ONE_STEP 32768
#endif
bool tw_mark_in_steps(int64_t heap, bool (*goes_on)(void));
// How often work was handed over since the start.
extern uint64_t tw_times_shared;
#ifdef TW_CHECK_STOPS
extern uint32_t tw_most_marked; // so many threads had objects at the same time, at most
#endif

// For twinkle_threads.c, all with the lock.
//
// The thread marks what it was given until it has nothing left. The lock is free meanwhile.
void tw_help_to_mark(struct tw_thread *me);
// Why nobody would ever wake this thread, which sleeps, or null.
const char *tw_forgotten_in_marking(const struct tw_thread *asleep);
#endif
