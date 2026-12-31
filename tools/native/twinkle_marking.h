// Marking with several threads. Between the collector (twinkle_heap.c), those who stand still meanwhile (twinkle_threads.c), and
// twinkle_marking.c.
//
// **How it works.** The thread that collects begins alone. When it has marked some objects and there are many left, it wakes one of the
// threads that stand still, which are there anyway, and hands over the older half of what it still has to look at. Whoever has enough does
// the same from time to time, as long as somebody has nothing to do. So a thread is only woken when there is work for it, a small
// heap wakes nobody, and nobody has to guess how large a heap is. A thread that has nothing left sleeps, and all is marked when no
// thread has anything.
//
// Threads that are outside do not help: idle ones of the scheduler, and those that wait for the system.
#pragma once

#include "twinkle_threads.h"

#ifdef TW_COLLECTOR

// The program holds what was added to the first marker. After this, all that it leads to is marked. For who has stopped the others. In
// between, `tw_heap_lock` is free: who comes back from outside sleeps, since the others are still stopped.
void tw_mark(int64_t heap);
// How often work was handed over since the start.
extern uint64_t tw_times_shared;

// For twinkle_threads.c, all with the lock.
//
// The thread marks what it was given until it has nothing left. The lock is free meanwhile.
void tw_help_to_mark(struct tw_thread *me);
// Why nobody would ever wake this thread, which sleeps, or null.
const char *tw_forgotten_in_marking(const struct tw_thread *asleep);
#endif
