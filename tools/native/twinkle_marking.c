// See twinkle_marking.h.
#include "twinkle_marking.h"

#ifdef TW_COLLECTOR

// So many objects the thread that collects marks alone. Waking another one costs about as much as marking a few hundred.
#ifndef TW_MARKED_ALONE
#define TW_MARKED_ALONE 4096
#endif
// Between two looks whether somebody has nothing to do.
#ifndef TW_MARKED_AT_ONCE
#define TW_MARKED_AT_ONCE 256
#endif
// Whoever has fewer keeps them. Some of them are in its queue, and those cannot be handed over.
#ifndef TW_LEAST_TO_SHARE
#define TW_LEAST_TO_SHARE 64
#endif

uint64_t tw_times_shared;
#ifdef TW_CHECK_STOPS
uint32_t tw_most_marked;
#endif

// All of this is behind `tw_heap_lock`.
static struct {
  int64_t heap;     // while threads mark it, or 0
  int markers;      // so many have one already
  int have_objects; // so many threads
} marking;

static void lock(void) { pthread_mutex_lock(&tw_heap_lock); }

static struct tw_thread *somebody_without_objects(void) {
  for (struct tw_thread *t = tw_asleep; t; t = t->next_asleep) {
    if (tw_stands(t)) return t;
  }
  return 0;
}

static void share(struct tw_thread *me) {
  lock();
  struct tw_thread *other = somebody_without_objects();
  if (other && !other->marker && marking.markers < tw_collector_most_markers()) {
    other->marker = tw_collector_marker(marking.heap, marking.markers++);
  }
  if (other && other->marker) {
    tw_collector_hand_over(me->marker, other->marker);
    other->has_objects = true;
    marking.have_objects++;
    tw_times_shared++;
#ifdef TW_CHECK_STOPS
    if (!tw_stands(other)) tw_wrong("a thread that has no place marks");
    if (marking.have_objects > (int)tw_most_marked) tw_most_marked = (uint32_t)marking.have_objects;
#endif
    tw_wake_up(other);
  }
  tw_unlock_heap();
}

void tw_help_to_mark(struct tw_thread *me) {
  int64_t heap = marking.heap;
  tw_unlock_heap();
  for (int64_t left; (left = tw_collector_trace_some(heap, me->marker, TW_MARKED_AT_ONCE));) {
    if (left >= TW_LEAST_TO_SHARE && __atomic_load_n(&tw_can_help, __ATOMIC_RELAXED)) share(me);
  }
  lock();
  me->has_objects = false;
  if (!--marking.have_objects) tw_wake_up(tw_stopper);
}

void tw_mark(int64_t heap) {
  struct tw_thread *me = tw_stopper;
  tw_collector_begin_trace(heap);
  me->marker = tw_collector_marker(heap, 0);
  if (tw_collector_trace_some(heap, me->marker, TW_MARKED_ALONE)) {
    marking.heap = heap, marking.markers = 1, marking.have_objects = 1;
    me->has_objects = true;
    while (marking.have_objects) {
      if (me->has_objects) tw_help_to_mark(me);
      else tw_fall_asleep(me);
    }
#ifdef TW_CHECK_STOPS
    if (marking.have_objects) tw_wrong("marking ends while threads have objects");
#endif
    marking.heap = 0;
  }
  for (struct tw_thread *t = tw_threads; t; t = t->next) t->marker = 0;
  tw_collector_end_trace(heap);
}

bool tw_mark_in_steps(int64_t heap, bool (*goes_on)(void)) {
  int64_t marker = tw_collector_marker(heap, 0);
  tw_collector_begin_trace(heap);
  while (tw_collector_trace_some(heap, marker, TW_IN_ONE_STEP)) {
    if (goes_on()) continue;
    tw_collector_give_up(heap);
    return false;
  }
  tw_collector_end_trace(heap);
  return true;
}

const char *tw_forgotten_in_marking(const struct tw_thread *t) {
  if (t->has_objects) return "a thread has objects to mark, and nobody told it";
  if (marking.heap && t == tw_stopper && !marking.have_objects) return "a thread waits until all is marked, and nobody told it that it is";
  return 0;
}
#endif
