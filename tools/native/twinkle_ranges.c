// Which stacks are where. A stack never moves, since clang does not say what refers to it: what a function has on it may have its own
// address anywhere. But it need not stay where it is while its task waits. So tasks share ranges of addresses (twinkle_stacks.c). When
// one gets a turn and the stack of another one is in its range, that one is **copied aside** first, into ordinary memory of just its size. It is
// copied back to the same addresses before it goes on, and all that referred to it is right again.
//
// - Copies are made only then. As long as there are ranges for all, or the same task goes on, nothing is copied.
// - A task that starts gets a range that nobody uses, or a new one, up to TW_RANGES. From then on it shares that of
//   others that wait, and stays there until it ends.
// - Two tasks of the same range cannot run at the same time. The second one is in the line of the range, and asks the first one to end its turn,
//   unless it had to end its own just now. That is what it costs: with more tasks than ranges, a task may wait for one that runs
//   although a processor is free. One that is in a call of a C library or of the system holds
//   nobody up: the call is on the stack of its thread, so whoever needs the range takes it (twinkle_on_thread.h).
//
// **Nobody but the task itself may use an address in its stack while it waits**: another stack is there. What others need, such as who
// waits for what (twinkle_wait.c), is in memory of its own. A build with -DTW_CHECK_STOPS writes over each stack that was copied, so that
// anybody who does it all the same finds nothing there.
#include "twinkle_idle.h"
#include "twinkle_scheduler.h"

#ifdef TW_ASAN
#include <sanitizer/asan_interface.h>
#endif

// Behind this, the state is that of the thread (twinkle.h). Another thread may write there at any time, to the stack that it found last.
static char *end_of_own(const struct task *t) { return (char *)&t->stack->asked; }
static size_t size_of(const struct task *t) { return (size_t)(end_of_own(t) - (char *)t->place); }

// ── Copies ────────────────────────────────────────────────────────────────────────────────

#ifdef TW_ASAN
// The sanitizer notes for each 8 bytes which of them may be used. That belongs to a stack too, and it does not want this to be read.
static char *notes_of(const char *at) {
  size_t scale, offset;
  __asan_get_shadow_mapping(&scale, &offset);
  return (char *)(((uintptr_t)at >> scale) + offset);
}
static size_t size_of_copy(size_t size) { return size + size / 8; }
__attribute__((no_sanitize("address"))) static void copy_bytes(volatile char *to, const volatile char *from, size_t size) {
  for (size_t i = 0; i < size; i++) to[i] = from[i];
}
static void copy_aside(char *copy, char *stack, size_t size) {
  copy_bytes(copy + size, notes_of(stack), size / 8);
  __asan_unpoison_memory_region(stack, size);
  memcpy(copy, stack, size);
}
static void copy_back(char *stack, const char *copy, size_t size) {
  __asan_unpoison_memory_region(stack, size);
  memcpy(stack, copy, size);
  copy_bytes(notes_of(stack), copy + size, size / 8);
}
#else
static size_t size_of_copy(size_t size) { return size; }
static void copy_aside(char *copy, char *stack, size_t size) { memcpy(copy, stack, size); }
static void copy_back(char *stack, const char *copy, size_t size) { memcpy(stack, copy, size); }
#endif

#ifdef TW_CHECK_STOPS
void (*tw_while_copying)(bool aside);
static void copy_begins(bool aside) {
  if (tw_while_copying) tw_while_copying(aside);
}
#else
static void copy_begins(bool aside) {}
#endif

static void put_aside(struct task *t) {
#ifdef TW_CHECK_STOPS
  if (!t->place) tw_wrong("a stack is copied aside while its task runs");
#endif
  size_t size = size_of(t);
  char *copy = resized(0, size_of_copy(size));
  copy_begins(true);
  copy_aside(copy, t->place, size);
  __atomic_store_n(&t->copy, copy, __ATOMIC_RELEASE);
  __atomic_fetch_add(&tw_tasks.copies, 1, __ATOMIC_RELAXED);
  __atomic_fetch_add(&tw_tasks.copied, size, __ATOMIC_RELAXED);
#ifdef TW_CHECK_STOPS
  memset(t->place, 0xA5, size);
#endif
  if (size > TW_KEPT_DEPTH) tw_empty_stack(t->stack);
}

#ifdef TW_LONG_CALLS
void tw_put_aside(struct task *t) {
  if (t->copy) return;
  // This thread is outside, so a collection does not wait for it.
  pthread_mutex_lock(&tw_heap_lock);
  put_aside(t);
  pthread_mutex_unlock(&tw_heap_lock);
  t->range->in = 0;
}
#endif

void tw_move_in(struct task *t) {
  struct range *r = t->range;
  if (r->in && r->in != t) put_aside(r->in);
  r->in = t;
  if (!t->copy) return;
  copy_begins(false);
  copy_back(t->place, t->copy, size_of(t));
  free(t->copy);
  t->copy = 0;
}

void tw_look_at_stack(const struct task *t, void (*place)(tw_ref *), void (*words)(char *, char *)) {
  // One that has not started has no stack, and the collector itself looks at those of the threads.
  if (!t->place) return;
  char *from = t->copy ? t->copy : t->place;
  char *state = from + ((char *)t->stack - (char *)t->place);
  words(from, state);
  place(&((struct tw_state *)state)->cells_in_update);
}

// ── Ranges ────────────────────────────────────────────────────────────────────────────────

// Those that no thread uses, but some task that has not ended. The one that was left first is the first.
static void leave_list(struct range *r) {
  *(r->older ? &r->older->newer : &tw_tasks.oldest) = r->newer;
  *(r->newer ? &r->newer->older : &tw_tasks.newest_range) = r->older;
  r->older = r->newer = 0;
}
static void add_newest(struct range *r) {
  r->older = tw_tasks.newest_range;
  *(r->older ? &r->older->newer : &tw_tasks.oldest) = r;
  tw_tasks.newest_range = r;
}
static void add_oldest(struct range *r) {
  r->newer = tw_tasks.oldest;
  *(r->newer ? &r->newer->older : &tw_tasks.newest_range) = r;
  tw_tasks.oldest = r;
}

static struct range *new_range(void) {
  struct tw_state *stack = tw_new_stack();
  if (!stack) return 0;
  struct range *r = resized(0, sizeof *r);
  *r = (struct range){.stack = stack};
  tw_tasks.range_count++;
  return r;
}

// Of some that were left long ago, the one with the least to copy.
static struct range *best_to_share(void) {
  struct range *best = 0;
  size_t least = SIZE_MAX;
  int left = 8;
  for (struct range *r = tw_tasks.oldest; r && left--; r = r->newer) {
    size_t size = r->in ? size_of(r->in) : 0;
    if (size < least) best = r, least = size;
  }
  return best;
}

static struct range *range_for_new(void) {
  struct range *r = tw_tasks.unused_ranges;
  if (r) {
    tw_tasks.unused_ranges = r->newer;
    r->newer = 0;
    tw_tasks.unused_count--;
    if (!r->has_memory) tw_tasks.empty_count--;
#ifdef TW_CHECK_STOPS
    if (r->in) tw_wrong("a task gets the stack of another one that has not ended");
#endif
    return r;
  }
  // Threads can use all that there are, if these are very few. And the system may have no addresses for another one.
  if ((tw_tasks.range_count < TW_RANGES || !tw_tasks.oldest) && (r = new_range())) return r;
  if (!(r = best_to_share())) tw_die("no address space for the first task");
  leave_list(r);
  return r;
}

bool tw_take_range(struct task *t) {
  tw_check_tasks();
  struct range *r = t->range;
  bool others_wait = r && r->line.first;
  if (!r) {
    r = t->range = range_for_new();
    t->stack = r->stack;
    r->tasks++;
  } else if (r->user && (!tw_take_out_of_call(r->user) || others_wait)) {
    // In the second case the first of these is the next one that is ready.
    add(&r->line, t);
    tw_tasks.in_lines++;
    // Both could go on for long. If each one stopped the other at once, they would do little else.
    if (!t->was_stopped) __atomic_fetch_or(&r->stack->asked, TW_END_TURN, __ATOMIC_RELAXED);
    return false;
  } else {
    leave_list(r);
  }
  struct tw_thread *me = TW_STATE->room.thread;
  r->user = me;
  r->has_memory = true;
  me->range = r;
  t->was_stopped = false;
  // What the one before was asked.
  __atomic_fetch_and(&r->stack->asked, ~TW_END_TURN, __ATOMIC_RELAXED);
  return true;
}

void tw_leave_range(struct tw_thread *user, bool ended) {
  tw_check_tasks();
  struct range *r = user->range;
  user->range = 0;
  r->user = 0;
  if (ended) {
    r->in = 0;
    r->tasks--;
  }
  if (!r->tasks) {
    r->newer = tw_tasks.unused_ranges;
    tw_tasks.unused_ranges = r;
    tw_tasks.unused_count++;
  } else if (ended) {
    add_oldest(r);
  } else {
    add_newest(r);
  }
  struct task *next = take(&r->line);
  if (!next) return;
  // It has waited for its turn already.
  tw_tasks.in_lines--;
  next->next = tw_tasks.ready.first;
  tw_tasks.ready.first = next;
  if (!next->next) tw_tasks.ready.last = next;
}

// ── While the program waits ───────────────────────────────────────────────────────────────

uint32_t tw_stacks_to_empty(void) {
  tw_check_tasks();
  return tw_tasks.unused_count - tw_tasks.empty_count;
}

bool tw_empty_unused_stacks(bool (*work_has_come)(void)) {
  tw_lock_tasks();
  bool goes_on = true;
  for (struct range *r = tw_tasks.unused_ranges; r && goes_on; r = r->newer) {
    if (!r->has_memory) continue;
    tw_empty_unused_stack(r->stack);
    r->has_memory = false;
    tw_tasks.empty_count++;
    goes_on = !work_has_come();
  }
  tw_unlock_tasks();
  return goes_on;
}
