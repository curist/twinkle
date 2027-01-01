// The collector with several threads, and without the scheduler: shared_heap_check.py builds this in place of a program, with -DTW_CHECK_STOPS
// (see twinkle_threads.h), and runs it with a collection whenever a range is full.
//
//   random SEED THREADS STEPS   threads make, change, swap and drop objects, wait outside and change their stacks, and look all the time
//                               whether what they hold is still what they wrote
//   any other name              one of `cases` below: what has to happen in one certain order
//   speed THREADS OBJECTS       for shared_heap_bench.py: so many small objects for each thread
//
// No thread here waits for a time. One that waits for another one is outside, and says for what. So it cannot hold up a stop, and the
// runtime sees when nobody can go on.
#include "twinkle_idle.h"
#include "twinkle_marking.h"
#include "twinkle_scheduler.h"
#include "twinkle_turns.h"

#include <sys/mman.h>

#define MOST_THREADS 64

static _Noreturn void wrong(const char *what) {
  // No trace, and nothing that needs a thread of ours.
  fprintf(stderr, "error: %s\n", what);
  fflush(stderr);
  _exit(3);
}

// ── Threads on stacks as tasks have them ──────────────────────────────────────────────────

struct worker {
  struct tw_thread thread;
  pthread_t id;
  int number;
  void (*work)(struct worker *);
  void *place, *back;
  // The other stack, for those that go to and fro between two.
  struct tw_state *stacks[2];
  int on;
  void *stopped[2];
  uint64_t random;
};
static struct worker workers[MOST_THREADS];

static struct worker *me(void) { return (struct worker *)TW_STATE->task; }

static int worker_count;

// So that a case knows that all others are there.
static void wait_until_all_have_begun(void) {
  static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
  static pthread_cond_t all_there = PTHREAD_COND_INITIALIZER;
  static int begun;
  tw_outside_begin();
  tw_check_outside();
  pthread_mutex_lock(&lock);
  if (++begun == worker_count) pthread_cond_broadcast(&all_there);
  while (begun < worker_count) pthread_cond_wait(&all_there, &lock);
  pthread_mutex_unlock(&lock);
  tw_outside_end();
}

static void on_own_stack(void) {
  tw_thread_begins(&me()->thread);
  wait_until_all_have_begun();
  me()->work(me());
  tw_thread_ends();
  void *never;
  tw_switch(&never, me()->back);
}

static void *start(void *data) {
  struct worker *w = data;
  tw_switch(&w->back, w->place);
  return 0;
}

static void on_other_stack(void);

static void run_threads(int count, void (*work)(struct worker *)) {
  worker_count = count;
  for (int i = 0; i < count; i++) {
    struct worker *w = &workers[i];
    w->number = i, w->work = work;
    for (int k = 0; k < 2; k++) {
      w->stacks[k] = tw_new_stack();
      if (!w->stacks[k]) wrong("no address space for a stack");
      w->stacks[k]->task = (struct task *)w;
    }
    w->place = tw_new_place((char *)w->stacks[0], on_own_stack);
    w->stopped[1] = tw_new_place((char *)w->stacks[1], on_other_stack);
  }
  for (int i = 0; i < count; i++) {
    if (pthread_create(&workers[i].id, 0, start, &workers[i])) wrong("the system gives no thread");
  }
  for (int i = 0; i < count; i++) pthread_join(workers[i].id, 0);
}

// As the scheduler does it at the end of a turn. The stack that it leaves is not searched here, so nothing may be only there.
static void change_stack(void) {
  struct worker *w = me();
  int from = w->on, to = !from;
  w->on = to;
  tw_take_along(w->stacks[from], w->stacks[to]);
  tw_switch(&w->stopped[from], w->stopped[to]);
}

// What one thread tells the others: that so many steps of a case are done.
static pthread_mutex_t steps_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t step_done = PTHREAD_COND_INITIALIZER;
static int steps;
static void now(int step) {
  pthread_mutex_lock(&steps_lock);
  steps = step;
  pthread_cond_broadcast(&step_done);
  pthread_mutex_unlock(&steps_lock);
}
static void one_more_step(void) {
  pthread_mutex_lock(&steps_lock);
  steps++;
  pthread_cond_broadcast(&step_done);
  pthread_mutex_unlock(&steps_lock);
}
static bool is_done(int step) {
  pthread_mutex_lock(&steps_lock);
  bool so = steps >= step;
  pthread_mutex_unlock(&steps_lock);
  return so;
}
// While the thread is outside.
static void wait_for_step(int step) {
  tw_check_outside();
  pthread_mutex_lock(&steps_lock);
  while (steps < step) pthread_cond_wait(&step_done, &steps_lock);
  pthread_mutex_unlock(&steps_lock);
}
static void wait_outside_for_step(int step) {
  tw_outside_begin();
  wait_for_step(step);
  tw_outside_end();
}
// While it runs. It does not look at `asked`, and makes nothing. Somebody has to stop all after this call, and not before. The other
// one waits for a step, so that this is sure.
static void go_round_until_somebody_stops_all(void) {
  while (!__atomic_load_n(&tw_stopper, __ATOMIC_SEQ_CST)) {}
  // Whoever has set it asks all before it gives back the lock.
  pthread_mutex_lock(&tw_heap_lock);
  pthread_mutex_unlock(&tw_heap_lock);
}

// ── Objects ───────────────────────────────────────────────────────────────────────────────

static uint64_t next_random(struct worker *w) {
  uint64_t x = w->random += 0x9E3779B97F4A7C15;
  x = (x ^ x >> 30) * 0xBF58476D1CE4E5B9;
  x = (x ^ x >> 27) * 0x94D049BB133111EB;
  return x ^ x >> 31;
}

// Its bytes follow from the first one and the length, so anybody can look whether they are still there.
static __attribute__((noinline)) tw_ref new_bytes(uint32_t length, uint8_t first) {
  tw_ref r = tw_allocate((offsetof(struct tw_bytes, at) + length + 7) & ~(size_t)7, TW_HEADER(TW_BYTES, length));
  uint8_t *at = (uint8_t *)((struct tw_bytes *)r)->at;
  for (uint32_t i = 0; i < length; i++) at[i] = (uint8_t)(first + i * 7);
  return r;
}
static uint32_t length_of(tw_ref r) { return (uint32_t)(*(uint64_t *)r >> 32); }
static uint32_t type_of(tw_ref r) { return (uint32_t)(*(uint64_t *)r & 0xFFFFFF); }

static void look_at_bytes(tw_ref r) {
  if (type_of(r) != TW_BYTES) wrong("an object that a thread holds is lost");
  uint32_t length = length_of(r);
  const uint8_t *at = (const uint8_t *)((struct tw_bytes *)r)->at;
  for (uint32_t i = 1; i < length; i++) {
    if (at[i] != (uint8_t)(at[0] + i * 7)) wrong("somebody else has written into an object");
  }
}

// ── At random ─────────────────────────────────────────────────────────────────────────────

#define HELD 24
static uint64_t first_seed;
static int thread_count, random_steps;
// On the stack of the first thread, which stays until all others have ended.
static tw_ref *exchange;

static uint32_t any_length(struct worker *w) {
  uint64_t r = next_random(w);
  switch (r % 64) {
  case 0: return (uint32_t)(r >> 32) % 100000;
  case 1: case 2: case 3: return (uint32_t)(r >> 32) % 30000;
  case 4: case 5: case 6: case 7: case 8: return (uint32_t)(r >> 32) % 2000;
  default: return (uint32_t)(r >> 32) % 100;
  }
}

static void look_at(tw_ref r) {
  if (type_of(r) == TW_BYTES) {
    look_at_bytes(r);
    return;
  }
  if (type_of(r) != TW_VALUES) wrong("an object that a thread holds is lost");
  for (uint32_t i = 0; i < length_of(r); i++) {
    tw_ref v = ((struct tw_values *)r)->at[i];
    if (v) look_at_bytes(v);
  }
}

static __attribute__((noinline)) tw_ref new_values(struct worker *w, tw_ref volatile *held) {
  uint32_t length = 1 + next_random(w) % 12;
  tw_ref r = tw_allocate(offsetof(struct tw_values, at) + length * sizeof(tw_ref), TW_HEADER(TW_VALUES, length));
  for (uint32_t i = 0; i < length; i++) {
    tw_ref v = held[next_random(w) % HELD];
    ((struct tw_values *)r)->at[i] = v && type_of(v) == TW_BYTES ? v : 0;
  }
  // From now on it is whole, and each of its references can become a new object.
  for (uint32_t i = 0; i < length; i += 3) {
    tw_ref v = new_bytes(any_length(w), (uint8_t)next_random(w));
    ((struct tw_values *)r)->at[i] = v;
  }
  return r;
}

// In a frame of its own, which the collector does not look at: it may read what changes meanwhile in the frames before that, and what it
// finds there does not matter, but the thread sanitizer would complain.
static __attribute__((noinline)) void do_something_else(int rounds) {
  for (volatile int k = 0; k < rounds; k++) {}
}

static void one_step(struct worker *w, tw_ref volatile *held) {
  uint64_t r = next_random(w);
  uint32_t i = (uint32_t)(r >> 8) % HELD;
  tw_check();
  switch (r % 32) {
  case 0:
    tw_outside_begin();
    do_something_else((int)(r >> 40) % 2000);
    tw_outside_end();
    break;
  case 1: case 2: case 3: {
    // Others get what this one has made, and the other way round.
    tw_ref v = held[i];
    if (v) held[i] = __atomic_exchange_n(&exchange[(r >> 16) % MOST_THREADS], v, __ATOMIC_ACQ_REL);
    break;
  }
  case 4: case 5: held[i] = 0; break;
  case 6: case 7: case 8: case 9: case 10: held[i] = new_values(w, held); break;
  default: held[i] = new_bytes(any_length(w), (uint8_t)r);
  }
  tw_ref v = held[(r >> 24) % HELD];
  if (v) look_at(v);
}

static void work_at_random(struct worker *w) {
  tw_ref place[MOST_THREADS] = {0};
  tw_ref volatile held[HELD] = {0};
  w->random = first_seed * 1000003 + (uint64_t)w->number;
  if (!w->number) {
    exchange = place;
    now(1);
  } else {
    wait_outside_for_step(1);
  }
  for (int i = 0; i < random_steps; i++) one_step(w, held);
  for (int i = 0; i < HELD; i++) {
    if (held[i]) look_at(held[i]);
  }
  static int ended;
  if (__atomic_add_fetch(&ended, 1, __ATOMIC_ACQ_REL) == thread_count) now(2);
  if (w->number) return;
  wait_outside_for_step(2);
  for (int i = 0; i < MOST_THREADS; i++) {
    if (place[i]) look_at(place[i]);
  }
}

// ── In a certain order ────────────────────────────────────────────────────────────────────

// Too large for a hole, and without a range for it there is a collection, see `every_range` in twinkle_heap.c.
static __attribute__((noinline)) void collect(void) { new_bytes(1000, 1); }

// The object that a case is about. Whoever gets its place after it was lost makes another kind.
static __attribute__((noinline)) void make_into(tw_ref volatile *place) { *place = new_bytes(40, 5); }
static void look_at_it(tw_ref r) {
  look_at_bytes(r);
  if (length_of(r) != 40 || ((struct tw_bytes *)r)->at[0] != 5) wrong("an object that a thread holds is lost");
}

// The first thread collects while the second one runs and has an object, which only its stack knows.
static void someone_runs(struct worker *w) {
  if (!w->number) {
    wait_outside_for_step(1);
    for (int i = 0; i < 3; i++) collect();
    now(2);
    return;
  }
  tw_ref volatile mine = 0;
  make_into(&mine);
  now(1);
  go_round_until_somebody_stops_all();
  while (!is_done(2)) {
    tw_check();
    new_bytes(40, 7);
    look_at_it(mine);
  }
}

// Each thread collects once, while all others are certain to run. So wherever one is in the list of threads, there is a collection that has to ask it.
static void each_collects(struct worker *w) {
  for (int round = 0; round < worker_count; round++) {
    if (w->number == round) {
      wait_outside_for_step((round + 1) * (worker_count - 1));
      collect();
      continue;
    }
    one_more_step();
    go_round_until_somebody_stops_all();
    tw_check();
    // Whoever was not asked comes here during the stop, which waits for it.
    tw_outside_begin();
    tw_outside_end();
  }
}

// The same while the second one is outside, and waits there for the first one.
static void someone_is_outside(struct worker *w) {
  if (!w->number) {
    wait_outside_for_step(1);
    for (int i = 0; i < 3; i++) collect();
    now(2);
    return;
  }
  tw_ref volatile mine = 0;
  make_into(&mine);
  tw_outside_begin();
  now(1);
  wait_for_step(2);
  tw_outside_end();
  look_at_it(mine);
}

// The object is in a register that functions have to leave as it was, and nowhere else. `~hidden` is its address, and comes back
// the same way.
__attribute__((naked, noinline)) static uint64_t stand_still_with(uint64_t hidden, uint64_t *registers, uint64_t (*stand)(uint64_t *, char *),
                                                                  uint64_t (*save_and_call)(uint64_t *, uint64_t (*)(uint64_t *, char *))) {
#if defined(__aarch64__)
  __asm__("stp x29, x30, [sp, #-32]!\n stp x19, xzr, [sp, #16]\n"
          "mvn x19, x0\n mov x0, x1\n mov x1, x2\n blr x3\n"
          "mvn x0, x19\n ldr x19, [sp, #16]\n ldp x29, x30, [sp], #32\n ret\n");
#else
  __asm__("pushq %rbx\n movq %rdi, %rbx\n notq %rbx\n movq %rsi, %rdi\n movq %rdx, %rsi\n callq *%rcx\n"
          "movq %rbx, %rax\n notq %rax\n popq %rbx\n ret\n");
#endif
}
static __attribute__((noinline)) uint64_t new_and_hidden(void) { return ~(uint64_t)new_bytes(40, 5); }
static void someone_has_it_in_a_register(struct worker *w) {
  if (!w->number) {
    wait_outside_for_step(1);
    collect();
    return;
  }
  uint64_t hidden = new_and_hidden();
  now(1);
  go_round_until_somebody_stops_all();
  hidden = stand_still_with(hidden, w->thread.registers, tw_stand_from, tw_save_and_call);
  look_at_it((tw_ref)~hidden);
}

// Only the call that it waits for has an address in the object, which is on no stack and in no register.
static __attribute__((noinline)) void hand_on(uint64_t hidden) { TW_STATE->room.thread->reads = (const char *)~hidden + 16; }
static void someone_reads_outside(struct worker *w) {
  if (!w->number) {
    wait_outside_for_step(1);
    collect();
    now(2);
    return;
  }
  uint64_t hidden = new_and_hidden();
  hand_on(hidden);
  do_something_else(1);
  tw_outside_begin();
  now(1);
  wait_for_step(2);
  tw_outside_end();
  look_at_it((tw_ref)~hidden);
}

// The first one collects. The third one runs until the second one, which was outside, wants to come back. That has to wait then.
static void someone_comes_back(struct worker *w) {
  switch (w->number) {
  case 0:
    wait_outside_for_step(2);
    collect();
    return;
  case 1:
    tw_outside_begin();
    now(1);
    wait_for_step(3);
    tw_outside_end();
    // There is no other stop.
    if (__atomic_load_n(&tw_stopper, __ATOMIC_SEQ_CST)) wrong("a thread comes back from a call during a stop, and goes on");
    now(4);
    return;
  default:
    wait_outside_for_step(1);
    now(2);
    go_round_until_somebody_stops_all();
    now(3);
    while (!tw_threads_that_wait() && !is_done(4)) {}
    tw_check();
  }
}

// The first one waits until the second one stands still, and that one begins a call.
static void leave_during_a_stop(struct worker *w, bool looks_again) {
  if (!w->number) {
    wait_outside_for_step(1);
    collect();
    now(2);
    return;
  }
  tw_ref volatile mine = 0;
  make_into(&mine);
  now(1);
  go_round_until_somebody_stops_all();
  tw_outside_begin();
  if (looks_again) {
    // Whoever gives back the lock looks whether somebody waits for ever.
    pthread_mutex_lock(&tw_heap_lock);
    tw_unlock_heap();
  }
  wait_for_step(2);
  tw_outside_end();
  look_at_it(mine);
}
static void someone_leaves(struct worker *w) { leave_during_a_stop(w, true); }
// The call itself has to notice that nobody told the one that waits. After it nobody comes any more who could.
static void someone_leaves_alone(struct worker *w) { leave_during_a_stop(w, false); }

// Somebody has asked, and then the thread goes on with another stack, which nobody has asked.
static void on_other_stack(void) {
  for (;;) {
    new_bytes(1000, 11);
    change_stack();
  }
}
static void someone_changes_the_stack(struct worker *w) {
  if (!w->number) {
    wait_outside_for_step(1);
    collect();
    return;
  }
  now(1);
  go_round_until_somebody_stops_all();
  change_stack();
}

// Somebody has asked, and then a turn begins on the same stack, which is asked to end a turn no more.
static void a_turn_begins(struct worker *w) {
  if (!w->number) {
    wait_outside_for_step(1);
    collect();
    return;
  }
  now(1);
  go_round_until_somebody_stops_all();
  tw_turn_begins(TW_STATE);
  new_bytes(1000, 13);
  tw_turn_ends();
}

// The thread is gone before the first collection, but not what it made.
static void someone_ends(struct worker *w) {
  static tw_ref volatile *of_first;
  if (!w->number) {
    tw_ref volatile place = 0;
    of_first = &place;
    now(1);
    wait_outside_for_step(2);
    collect();
    look_at_it(place);
    return;
  }
  wait_outside_for_step(1);
  tw_ref r = new_bytes(40, 5);
  *of_first = r;
  // Old bytes behind it, as from a program that has used all of this once. Each word looks like an object that is far too large for a range.
  struct tw_room *room = &TW_STATE->room;
  for (uint64_t *at = (uint64_t *)room->next; at < (uint64_t *)room->limit; at++) *at = TW_HEADER(TW_BYTES, 1 << 24);
  if (w->number == 1) now(2);
}

// One thread holds many objects, and all others stand still when it collects. They have to help, and nothing may be lost. A tree of arrays,
// where each leads to several, and some also to those of their neighbours.
#define WIDE 12
static __attribute__((noinline)) tw_ref new_tree(int depth, uint8_t first) {
  if (!depth) return new_bytes(40, first);
  tw_ref r = tw_allocate(offsetof(struct tw_values, at) + WIDE * sizeof(tw_ref), TW_HEADER(TW_VALUES, WIDE));
  memset(((struct tw_values *)r)->at, 0, WIDE * sizeof(tw_ref));
  for (int i = 0; i < WIDE; i++) {
    tw_ref v = new_tree(depth - 1, (uint8_t)(first * 5 + i));
    ((struct tw_values *)r)->at[i] = v;
  }
  return r;
}
static void look_at_tree(tw_ref r, int depth, uint8_t first) {
  if (!depth) {
    look_at_bytes(r);
    if (length_of(r) != 40 || (uint8_t)((struct tw_bytes *)r)->at[0] != first) wrong("an object that a thread holds is lost");
    return;
  }
  if (type_of(r) != TW_VALUES || length_of(r) != WIDE) wrong("an object that a thread holds is lost");
  for (int i = 0; i < WIDE; i++) look_at_tree(((struct tw_values *)r)->at[i], depth - 1, (uint8_t)(first * 5 + i));
}
static void all_mark(struct worker *w) {
  static uint64_t rounds[MOST_THREADS];
  if (w->number) {
    while (!is_done(1)) {
      tw_check();
      __atomic_fetch_add(&rounds[w->number], 1, __ATOMIC_RELAXED);
    }
    return;
  }
  tw_ref volatile tree = new_tree(3, 1);
  uint64_t before = tw_times_shared;
  for (int i = 0; i < 20; i++) {
    // One that has just been woken stands still for a moment longer, and does not sleep, so it would not help.
    for (int k = 1; k < worker_count; k++) {
      uint64_t seen = __atomic_load_n(&rounds[k], __ATOMIC_RELAXED);
      while (__atomic_load_n(&rounds[k], __ATOMIC_RELAXED) == seen) {}
    }
    // Too large for what is left of any range.
    new_bytes(100000, 1);
    look_at_tree(tree, 3, 1);
  }
  if (tw_times_shared == before) wrong("nobody has helped to mark");
  now(1);
}

// Calls that take no time, one after the other, while the first thread collects all the time. So they begin and end at any moment of a stop. What each thread holds
// has to stay, and none of them may go on during a collection.
static void short_calls(struct worker *w) {
  if (!w->number) {
    wait_outside_for_step(1);
    for (int i = 0; i < 300; i++) collect();
    now(2);
    return;
  }
  tw_ref volatile mine = 0;
  static int there;
  if (__atomic_add_fetch(&there, 1, __ATOMIC_ACQ_REL) == 3) now(1);
  while (!is_done(2)) {
    make_into(&mine);
    for (int i = 0; i < 50; i++) {
      tw_outside_begin();
      tw_outside_end();
      look_at_it(mine);
    }
    tw_check();
  }
}

// The first one does the work of a program that waits, and the second one wants to come back from outside: after a step of each kind, one round after the
// other. It must not wait until all is done.
static enum tw_kind_of_step kind;
static bool wants_to_come_back;
static void lets_the_other_come(enum tw_kind_of_step step) {
  if (wants_to_come_back) wrong("it goes on although a thread wants to come back");
  if (step != kind) return;
  wants_to_come_back = true;
  now(3 * (int)kind + 2);
  while (!tw_threads_that_wait()) {}
}
static bool nothing_comes(void) { return false; }
static __attribute__((noinline)) tw_ref new_scattered_tree(int depth, uint8_t first) {
  for (int i = 0; i < 20; i++) new_bytes(100, 1);
  if (!depth) return new_bytes(40, first);
  tw_ref r = tw_allocate(offsetof(struct tw_values, at) + WIDE * sizeof(tw_ref), TW_HEADER(TW_VALUES, WIDE));
  memset(((struct tw_values *)r)->at, 0, WIDE * sizeof(tw_ref));
  for (int i = 0; i < WIDE; i++) {
    tw_ref v = new_scattered_tree(depth - 1, (uint8_t)(first * 5 + i));
    ((struct tw_values *)r)->at[i] = v;
  }
  return r;
}
static void someone_comes_back_in_idle_time(struct worker *w) {
  if (!w->number) {
    tw_while_idle = lets_the_other_come;
    for (int i = 0; i < TW_EMPTIES_STACKS; i++) {
      tw_ref volatile tree = new_scattered_tree(3, 1);
      wait_outside_for_step(3 * i + 1);
      kind = (enum tw_kind_of_step)i;
      wants_to_come_back = false;
      if (tw_tidy_heap(nothing_comes)) wrong("it goes on to the end although a thread wants to come back");
      if (!wants_to_come_back) wrong("there is no such step");
      look_at_tree(tree, 3, 1);
      wait_outside_for_step(3 * i + 3);
    }
    return;
  }
  tw_ref volatile mine = 0;
  make_into(&mine);
  for (int i = 0; i < TW_EMPTIES_STACKS; i++) {
    tw_outside_begin();
    now(3 * i + 1);
    wait_for_step(3 * i + 2);
    tw_outside_end();
    new_bytes(40, 7);
    look_at_it(mine);
    now(3 * i + 3);
  }
}

// Goes on when all are here. The sanitizer takes a lock between two threads for an order, and then what they do is no race for it. This has none, so
// what they do between two meetings has no order, even if one processor runs one thread after the other.
static void meet(void) {
  static int came;
  int before = __atomic_fetch_add(&came, 1, __ATOMIC_RELAXED);
  while (__atomic_load_n(&came, __ATOMIC_RELAXED) < (before / worker_count + 1) * worker_count) {}
}

// Each needs its first block at the same time. Without collections, since nobody stands still here.
static void both_take_a_block(struct worker *w) {
  meet();
  tw_ref volatile mine = 0;
  make_into(&mine);
  meet();
  look_at_it(mine);
}

// Two objects that two threads mark can have their bits in the same word.
static void both_set_bits(struct worker *w) {
  static int64_t word;
  meet();
  for (int i = w->number; i < 64; i += 2) twinkle_raw__set_bits((int64_t)&word, (int64_t)((uint64_t)1 << i));
  meet();
  if (__atomic_load_n(&word, __ATOMIC_RELAXED) != -1) wrong("a bit is lost");
}

// A thread that a C library has started, whose stack is not like ours: where ours have a state there is no memory. It looks like an
// overflow of one of ours to whoever only knows the two addresses.
static void *touch_nothing(void *at) {
  *(volatile int *)at = 1;
  return 0;
}
static void a_foreign_thread_faults(struct worker *w) {
  tw_handle_faults();
  size_t size = (size_t)1 << 20;
  char *from = mmap(0, 2 * TW_SPAN, PROT_NONE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
  char *range = (char *)(((uintptr_t)from + TW_SPAN - 1) & -TW_SPAN);
  if (from == MAP_FAILED || mprotect(range + size, size, PROT_READ | PROT_WRITE)) wrong("no memory for a stack");
  pthread_attr_t own;
  pthread_attr_init(&own);
  if (pthread_attr_setstack(&own, range + size, size)) wrong("the system does not take the stack");
  pthread_t other;
  if (pthread_create(&other, &own, touch_nothing, range + 4096 * 4)) wrong("the system gives no thread");
  pthread_join(other, 0);
}

// Both have an error, and the second one is in the middle of what it prints. The first one waits for the output, and must get it.
static void two_end_the_program(struct worker *w) {
  if (!w->number) {
    wait_outside_for_step(1);
    tw_die("the first error");
  }
  flockfile(stdout);
  w->thread.has_output = true;
  now(1);
  // A moment: that thread comes no further, so it cannot tell.
  while (!tw_ends_program(&workers[0].thread)) {}
  tw_die("the second error");
}

static const struct {
  const char *name;
  int threads;
  void (*work)(struct worker *);
  bool never_collects;
} cases[] = {
    {"runs", 2, someone_runs},
    {"each", 3, each_collects},
    {"outside", 2, someone_is_outside},
    {"registers", 2, someone_has_it_in_a_register},
    {"reads", 2, someone_reads_outside},
    {"back", 3, someone_comes_back},
    {"leaves", 2, someone_leaves},
    {"leaves_alone", 2, someone_leaves_alone},
    {"stack", 2, someone_changes_the_stack},
    {"turn", 2, a_turn_begins},
    {"ends", 2, someone_ends},
    {"marks", 5, all_mark},
    {"short", 4, short_calls},
    {"idle", 2, someone_comes_back_in_idle_time, .never_collects = true},
    {"blocks", 2, both_take_a_block, .never_collects = true},
    {"bits", 2, both_set_bits},
    {"foreign", 1, a_foreign_thread_faults},
    {"two_errors", 2, two_end_the_program},
};

// ── How fast ──────────────────────────────────────────────────────────────────────────────

static uint64_t objects;
static void make_many(struct worker *w) {
  tw_ref volatile held[1024] = {0};
  for (uint64_t i = 0; i < objects; i++) {
    tw_ref r = tw_allocate(32, TW_HEADER(TW_BYTES, 24));
    ((uint64_t *)r)[1] = i, ((uint64_t *)r)[2] = i, ((uint64_t *)r)[3] = i;
    held[i * 7 % 1024] = r;
    tw_check();
  }
}

struct tw_program with_tables(void (*run)(void), tw_ref (*run_task)(tw_ref)); // see without_main in check.py
int main(int argc, char **argv) {
  tw_program = with_tables(0, 0);
  for (size_t i = 0; argc == 2 && i < sizeof cases / sizeof *cases; i++) {
    if (cases[i].never_collects && !strcmp(argv[1], cases[i].name)) unsetenv("TW_GC_EVERY");
  }
  tw_start_heap();
  if (argc == 5 && !strcmp(argv[1], "random")) {
    first_seed = strtoull(argv[2], 0, 10), thread_count = atoi(argv[3]), random_steps = atoi(argv[4]);
    if (thread_count < 1 || thread_count > MOST_THREADS) wrong("so many threads are not possible");
    run_threads(thread_count, work_at_random);
  } else if (argc == 4 && !strcmp(argv[1], "speed")) {
    thread_count = atoi(argv[2]), objects = strtoull(argv[3], 0, 10);
    if (thread_count < 1 || thread_count > MOST_THREADS) wrong("so many threads are not possible");
    uint64_t before = tw_nanoseconds();
    run_threads(thread_count, make_many);
    printf("%llu\n", (unsigned long long)(tw_nanoseconds() - before));
  } else {
    bool found = false;
    for (size_t i = 0; argc == 2 && i < sizeof cases / sizeof *cases; i++) {
      if (strcmp(argv[1], cases[i].name)) continue;
      found = true;
      run_threads(cases[i].threads, cases[i].work);
    }
    if (!found) wrong("no such case");
  }
  if (tw_threads) wrong("a thread has ended and is still in the list");
  puts("right");
  fflush(stdout);
  tw_end_heap();
  return 0;
}
