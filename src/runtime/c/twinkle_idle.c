// See twinkle_idle.h.
#include "twinkle_idle.h"
#include "twinkle_scheduler.h"

#ifdef TW_COLLECTOR

// So long nothing happens before: some time for every program, and more with much in use, because the work takes longer then. It needs up to 0.9 ms for each MB. So
// it costs at most about a tenth of one processor, however the waits lie. It follows from what is in use and not from a clock, so a busy machine
// changes nothing.
#ifndef TW_IDLE_MS
#define TW_IDLE_MS 1000
#endif
#ifndef TW_IDLE_MS_FOR_MB
#define TW_IDLE_MS_FOR_MB 10
#endif
// It is only worth it if there is so much more than after the last time, and an eighth more. So it happens once, and not again while nothing changes.
#ifndef TW_IDLE_GROWTH
#define TW_IDLE_GROWTH ((size_t)32 << 20)
#endif

#ifdef TW_CHECK_STOPS
void (*tw_while_idle)(enum tw_kind_of_step step);
#endif

// Only the thread that asks the system comes here, one at a time.
static size_t left_behind;

int tw_idle_after(bool others_work) {
  struct tw_heap_size heap = tw_heap_size();
  size_t memory = heap.memory + tw_stacks_to_empty() * TW_KEPT_DEPTH;
  size_t least = left_behind / 8 > TW_IDLE_GROWTH ? left_behind / 8 : TW_IDLE_GROWTH;
  if (!others_work && memory < left_behind + least) return -1;
  size_t ms = TW_IDLE_MS + TW_IDLE_MS_FOR_MB * (heap.in_use >> 20);
  return ms > INT32_MAX ? INT32_MAX : (int)ms;
}

void tw_use_idle_time(bool (*work_has_come)(void)) {
  if (tw_empty_unused_stacks(work_has_come) && tw_tidy_heap(work_has_come)) left_behind = tw_heap_size().memory;
}

#else

int tw_idle_after(bool others_work) { return -1; }
void tw_use_idle_time(bool (*work_has_come)(void)) {}

#endif
