// Memory for the objects of a program. Finding out what is alive is Twinkle: boot/collector, which
// the program's own C file contains. Here is what only C can do: reserve addresses, find the
// references that the program holds, and the way there from an allocation.
//
// These variables of the environment are for the program that runs:
//   TW_HEAP_MB=N         the most memory for objects. Otherwise half of what the machine or the container has
//   TW_GC_STATS=1        prints the number of collections and their time at the end
// and these find mistakes, with the collector:
//   TW_GC_EVERY=N        collects at every N-th allocation, so also at every one
//   TW_GC_EVERY=range    collects whenever a range for new objects is full
//   TW_GC_CHECK=1        in each collection, checks all objects that were made and all globals, and then writes
//                        over all memory that is free
//   TW_GC_MOVE=1         moves objects after each collection, and not only when there is no other way to get memory. New ones get a
//                        block of their own each time, so this needs more memory
// With TW_NEVER_FREE:
//   TW_TOUCH_MB=N        uses so much memory before the start, to measure without the time that the
//                        system takes for memory that is used for the first time
#include "twinkle_idle.h"
#include "twinkle_marking.h"
#include "twinkle_tests.h"

#ifndef TW_ALLOC_MALLOC

static size_t heap_size;

// More than this is moved to disk and back, or leaves nothing for other programs.
static size_t default_size(void) {
  uint64_t memory = tw_usable_memory();
  if (!memory) tw_trap("the system does not say how much memory it has: set TW_HEAP_MB");
#ifdef TW_COLLECTOR
  memory /= 2;
#endif
  // All that run at the same time may have as much as one program.
  return memory / tw_tests_at_once;
}

static void choose_size(void) {
  char *limit = getenv("TW_HEAP_MB");
  if (!limit) {
    heap_size = default_size();
    return;
  }
  char *end;
  long long mb = strtoll(limit, &end, 10);
  if (end == limit || *end || mb <= 0 || mb > 1 << 26) tw_trap("TW_HEAP_MB has to be a number of megabytes");
  heap_size = (size_t)mb << 20;
}

// What was in use after the last collection or move. For the message, which only comes after a move, and how large the object is that somebody wants. It can also be a
// large object that finds no place although much is free, and then only these numbers show it.
static size_t in_use, wanted;

_Noreturn void tw_out_of_memory(void) {
  char message[300], why[80] = "";
  if (tw_tests_at_once > 1 && !getenv("TW_HEAP_MB")) snprintf(why, sizeof why, ", its share while %u tests run at a time", tw_tests_at_once);
#ifdef TW_COLLECTOR
  snprintf(message, sizeof message, "out of memory: the program holds too much for %zu MB%s (TW_HEAP_MB sets another limit). "
           "%.1f MB are in use, and an object of %zu bytes finds no room", heap_size >> 20, why, (double)in_use / 0x1p20, wanted);
#else
  snprintf(message, sizeof message, "out of memory: the program used up %zu MB, and never frees any (TW_HEAP_MB sets another limit)",
           heap_size >> 20);
#endif
  tw_die(message);
}
#endif

#if defined(TW_ALLOC_MALLOC)

void tw_start_heap(void) {}
void tw_end_heap(void) {}
void tw_close_room(struct tw_thread *thread) {}
_Noreturn void tw_out_of_memory(void) { tw_die("out of memory (this program never frees any)"); }
// Only the program that shows errors has a range, and gets no second one.
void *tw_allocate_slowly(size_t size) { tw_report_plainly(); }

#elif defined(TW_NEVER_FREE)

static char *next_piece, *last_piece;

void tw_start_heap(void) {
  choose_size();
  next_piece = tw_reserve(heap_size);
  if (!next_piece) tw_trap("no address space for objects");
  last_piece = next_piece + heap_size;
  char *touch = getenv("TW_TOUCH_MB");
  if (touch) memset(next_piece, 1, (size_t)atoll(touch) << 20);
}
void tw_end_heap(void) {}
void tw_close_room(struct tw_thread *thread) {}

// Each thread takes a piece at a time.
void *tw_allocate_slowly(size_t size) {
  if (tw_ends_program(TW_STATE->room.thread)) tw_report_plainly();
  size_t piece = size > (size_t)1 << 20 ? size : (size_t)1 << 20;
  pthread_mutex_lock(&tw_heap_lock);
  size_t rest = (size_t)(last_piece - next_piece);
  if (size > rest) tw_out_of_memory();
  char *at = next_piece;
  next_piece += piece < rest ? piece : rest;
  char *end = next_piece;
  pthread_mutex_unlock(&tw_heap_lock);
  struct tw_room *room = &TW_STATE->room;
  room->next = at + size;
  room->limit = end;
  return at;
}

#else

// The state of the collector. Only boot/collector/heap.tw knows what is in it.
static int64_t heap;

// The first collection comes after so many bytes, and later ones never after less.
#ifndef TW_LEAST_ALLOWANCE
#define TW_LEAST_ALLOWANCE ((int64_t)32 << 20)
#endif

// The heap has so many times more addresses than memory, so that a large object finds enough of them in a
// row although objects seldom move. Unused ones cost nothing. The worst program for this way to choose a
// place needs about as many times more as the largest object has bits in its number of blocks.
#define ADDRESSES_PER_BYTE 16

static struct {
  uint64_t every;
  bool every_range, check, stats, move;
} options;

static struct {
  uint64_t collections, ns, longest_ns, most_used, moves, blocks_left;
  // While the program waited: how often all was done and how often work came first, what went back, and the longest time without a look for work.
  uint64_t tidied, ended_early, given_back, longest_step[TW_KINDS_OF_STEPS];
} stats;

// ── Room for new objects ──────────────────────────────────────────────────────────────────

// Where the end of the room is. With TW_GC_EVERY=N the program sees an empty one, so that each allocation comes here.
static char **limit_of(struct tw_room *room) { return options.every ? &room->thread->limit : &room->limit; }

// For the thread itself, or while it does not run.
void tw_close_room(struct tw_thread *thread) {
  struct tw_room *room = &thread->stack->room;
  tw_collector_close_ranges(heap, thread->in_collector, (int64_t)&room->next, (int64_t)limit_of(room));
  room->limit = room->next;
}

// ── What the program holds ────────────────────────────────────────────────────────────────

// After `trace`, only what is alive is known.
static bool is_marked(tw_ref r) { return tw_collector_is_sound_reference(heap, (int64_t)r); }
static void add_place(tw_ref *at) { tw_collector_add_root(heap, (int64_t)*at); }
static void add_words(char *from, char *to) { tw_collector_add_words(heap, (int64_t)from, (int64_t)to); }

// The stack of a thread that is outside. A call writes numbers there meanwhile, such as its answers. No reference changes, so any
// of the values does. Only the thread sanitizer has to be told, by reading them where it does not look.
#ifdef TW_TSAN
static __attribute__((noinline, no_sanitize("thread"))) void copy_words(volatile uint64_t *to, const volatile uint64_t *from, size_t count) {
  for (size_t i = 0; i < count; i++) to[i] = from[i];
}
static void add_words_outside(char *from, char *to) {
  size_t size = (size_t)(to - from);
  char *copy = malloc(size);
  if (!copy) tw_die("the system has no more memory");
  copy_words((uint64_t *)copy, (const uint64_t *)from, size / sizeof(uint64_t));
  add_words(copy, copy + size);
  free(copy);
}
#else
#define add_words_outside add_words
#endif

// All places of references that are not in objects, while all threads stand still. `weak` gets those that keep nothing alive, and
// `words` the stacks of tasks that wait. What the threads have on their stacks and in registers is not among these: there an
// address cannot be told from a number.
static void each_place(void (*place)(tw_ref *), void (*weak)(tw_ref *), void (*words)(char *, char *)) {
  tw_ref *const *globals = tw_program.globals;
  for (uint32_t i = 0, count = tw_program.global_count; i < count; i++) place(globals[i]);
  for (struct tw_thread *t = tw_threads; t; t = t->next) place(&t->stack->cells_in_update);
  tw_each_task_place(place, weak, words);
}
static void no_words(char *from, char *to) {}
static void no_place(tw_ref *at) {}

// ── Collections ───────────────────────────────────────────────────────────────────────────

_Noreturn static void mistake(const char *what, int64_t at) {
  tw_only_one_ends();
  tw_flush_output();
  fprintf(stderr, "error: collection %" PRIu64 " found a mistake: %s\n", stats.collections + 1, what);
  if (at) {
    uint64_t *words = (uint64_t *)at;
    uint32_t type = words[0] & 0xFFFFFF;
    fprintf(stderr, "  the object at %p, header %" PRIx64 ", %s\n", (void *)at, words[0],
            type < tw_program.type_count && tw_program.type_names[type] ? tw_program.type_names[type] : "no type of the program");
    for (int i = 1; i <= 8; i++) {
      fprintf(stderr, "  %3d  %016" PRIx64 "%s\n", 8 * i, words[i],
              tw_collector_is_sound_reference(heap, (int64_t)words[i]) ? "" : "  no reference");
    }
  }
  // Not 1, which is for an error of the program, so that nobody takes one for the other.
  tw_exit(70);
}

static void check_place(tw_ref *at) {
  if (!tw_collector_is_sound_reference(heap, (int64_t)*at)) mistake("a global or a task refers to an object that was freed", 0);
}

static void check_before(void) {
  for (const struct tw_thread *t = tw_threads; t; t = t->next) {
    if (t->stack->room.next || *limit_of(&t->stack->room)) mistake("a thread could go on in the room that it had before", 0);
  }
  tw_collector_know_new_objects(heap);
  int64_t broken = tw_collector_broken_object(heap);
  if (broken) mistake("an object is not complete, or refers to one that was freed", broken);
  each_place(check_place, no_place, no_words);
}

// For tests that look for places which `each_place` does not have.
#ifdef TW_SEARCH
#define TW_SEARCHES_HERE
#include "forgotten_places.h"
#else
static void search_for_places(void) {}
static void say_what_was_searched(void) {}
#endif

// While all other threads stand still. Clang may keep only an address in the middle of an object on a stack, or the one
// behind it, which `add_words` knows. All registers that a function may change were saved by its callers.
//
// As a part of its caller, it would have most registers saved on the stack by chance, and no test would miss `registers`.
//
// With `goes_on` it can end while it marks, and returns false. Then it is as if there had been none.
static __attribute__((noinline)) bool collect(bool (*goes_on)(void)) {
  uint64_t start = tw_nanoseconds();
  for (struct tw_thread *t = tw_threads; t; t = t->next) tw_close_room(t);
  tw_collector_begin(heap);
  if (options.check) check_before();
  for (struct tw_thread *t = tw_threads; t; t = t->next) {
    add_words((char *)&t->reads, (char *)(&t->reads + 1));
    // In a call they are on the stack of the task, and what is here is from an earlier stop.
    if (!t->call.of) add_words((char *)t->registers, (char *)(t->registers + TW_SAVED_REGISTERS));
    (tw_is_outside(t) ? add_words_outside : add_words)(t->place, (char *)t->stack);
  }
  each_place(add_place, no_place, add_words);
  if (!goes_on) tw_mark(heap);
  else if (!tw_mark_in_steps(heap, goes_on)) return false;
  tw_forget_failures(is_marked);
  if (options.check) {
    if (tw_collector_left_over(heap)) mistake("an object was found, and nobody looked at it", 0);
    int64_t unknown = tw_collector_unknown_object(heap);
    if (unknown) mistake("something was marked that is no object", unknown);
  }
  search_for_places();
  uint64_t used = (uint64_t)tw_collector_sweep(heap);
  in_use = (size_t)used;
  if (options.check) tw_collector_fill_dead(heap);

  uint64_t ns = tw_nanoseconds() - start;
  stats.collections++;
  stats.ns += ns;
  if (ns > stats.longest_ns) stats.longest_ns = ns;
  if (used > stats.most_used) stats.most_used = used;
  return true;
}

// Right after `collect`, while the others still stand: only then is it known what is on their stacks, and everything on it stays. See
// boot/collector/move.tw.
static void change_place(tw_ref *at) { *at = (tw_ref)tw_collector_new_place(heap, (int64_t)*at); }
// What was chosen, when all places that refer to it are known, one part after the other. With `goes_on` it can end after each. Returns false then.
static bool move_parts(bool (*goes_on)(void)) {
  bool all = true;
  tw_check_stopped();
  stats.moves++;
  while (all && tw_collector_next_part(heap)) {
    stats.blocks_left += (uint64_t)tw_collector_move(heap);
    each_place(change_place, change_place, no_words);
    tw_collector_end_move(heap);
    if (goes_on) all = goes_on();
  }
  in_use = (size_t)tw_collector_sweep(heap);
  if (options.check) {
    tw_collector_fill_dead(heap);
    int64_t broken = tw_collector_broken_object(heap);
    if (broken) mistake("an object is not complete after a move, or refers to the old place of another one", broken);
    each_place(check_place, check_place, no_words);
  }
  return all;
}
static __attribute__((noinline)) void move_objects(void) {
  uint64_t start = tw_nanoseconds();
  tw_collector_begin_move(heap);
  while (tw_collector_look_at_blocks(heap, INT32_MAX)) {}
  tw_collector_choose(heap, INT64_MAX);
  while (tw_collector_find_places(heap, INT64_MAX)) {}
  move_parts(0);
  uint64_t ns = tw_nanoseconds() - start;
  stats.ns += ns;
  if (ns > stats.longest_ns) stats.longest_ns = ns;
}

// ── Allocation ────────────────────────────────────────────────────────────────────────────

// Null if there has to be a collection first. For those who have the lock.
static void *allocate_locked(size_t size) {
  wanted = size;
  struct tw_room *room = &TW_STATE->room;
  return (void *)tw_collector_allocate(heap, room->thread->in_collector, (int64_t)&room->next, (int64_t)limit_of(room), (int64_t)size);
}

// The same for whoever has no lock.
static void *allocate(size_t size) {
  struct tw_room *room = &TW_STATE->room;
  void *own = (void *)tw_collector_allocate_own(heap, room->thread->in_collector, (int64_t)&room->next, (int64_t)limit_of(room), (int64_t)size);
  if (TW_LIKELY(own)) return own;
  pthread_mutex_lock(&tw_heap_lock);
  tw_check_asked();
  void *at = allocate_locked(size);
  pthread_mutex_unlock(&tw_heap_lock);
  return at;
}

// Null if another thread collected in the meantime, so that there is room again. Otherwise this one gets its room before the
// others go on: they could take all of it, again and again.
static void *collect_and_allocate(size_t size) {
  if (!tw_stop_others()) return 0;
  collect(0);
  if (TW_UNLIKELY(options.move)) {
    move_objects();
    tw_collector_avoid_holes(heap);
  }
  void *at = allocate_locked(size);
  if (TW_UNLIKELY(!at)) {
    move_objects();
    at = allocate_locked(size);
  }
  tw_go_on();
  return at;
}

static void *allocate_and_count(size_t size) {
  static uint64_t allocations;
  struct tw_room *room = &TW_STATE->room;
  bool now = __atomic_add_fetch(&allocations, 1, __ATOMIC_RELAXED) % options.every == 0;
  void *at = 0;
  if (!now && size <= (size_t)(room->thread->limit - room->next)) {
    at = room->next;
    room->next += size;
  } else if (!now) {
    at = allocate(size);
  }
  while (!at && !(at = collect_and_allocate(size))) at = allocate(size);
  room->limit = room->next;
  return at;
}

void *tw_allocate_slowly(size_t size) {
  // The renderer of the trace has used up its memory, and the one of the program is not for it.
  if (TW_UNLIKELY(tw_ends_program(TW_STATE->room.thread))) tw_report_plainly();
  tw_need_room();
  if (TW_UNLIKELY(__atomic_load_n(&TW_STATE->asked, __ATOMIC_RELAXED) & TW_STAND_STILL)) tw_stand_still();
  if (TW_UNLIKELY(options.every)) return allocate_and_count(size);
  void *at = options.every_range ? 0 : allocate(size);
  while (TW_UNLIKELY(!at) && !(at = collect_and_allocate(size))) at = allocate(size);
  return at;
}

// ── While the program waits ───────────────────────────────────────────────────────────────

// The lock is free all the time, so whoever comes back from outside sleeps, since the others are stopped, and can be seen here.
static bool (*work_has_come)(void);
static uint64_t last_look;
static bool looks(enum tw_kind_of_step step) {
  uint64_t took = tw_nanoseconds() - last_look;
  if (took > stats.longest_step[step]) stats.longest_step[step] = took;
#ifdef TW_CHECK_STOPS
  if (tw_while_idle) tw_while_idle(step);
#endif
  pthread_mutex_lock(&tw_heap_lock);
  bool somebody_waits = tw_asleep;
  tw_unlock_heap();
  bool goes_on = !somebody_waits && !work_has_come();
  last_look = tw_nanoseconds();
  return goes_on;
}
static bool goes_on_marking(void) { return looks(TW_MARKS); }
static bool goes_on_moving(void) { return looks(TW_MOVES); }

static bool tidy_blocks(void) {
  // Once is not enough, since not all holes can be chosen. But it is a pass over all objects, so it has to win something. What `choose` says is only
  // a hope, since objects can also go to empty blocks. So it goes on while the last pass has really won that.
  int64_t least = (int64_t)in_use / 16;
  for (int64_t won = INT64_MAX; won > least;) {
    int64_t empty = tw_collector_empty_memory(heap);
    tw_collector_begin_move(heap);
    for (bool more = true; more;) {
      more = tw_collector_look_at_blocks(heap, TW_LOOKED_AT_AT_ONCE);
      if (!looks(TW_CHOOSES)) return false;
    }
    if (tw_collector_choose(heap, TW_MOVED_AT_ONCE) <= least) break;
    for (bool more = true; more;) {
      more = tw_collector_find_places(heap, TW_IN_ONE_STEP);
      if (!looks(TW_FINDS_PLACES)) return false;
    }
    if (!move_parts(goes_on_moving)) return false;
    won = tw_collector_empty_memory(heap) - empty;
  }
  // Last, because objects also move into empty blocks, and medium ones often find no other place.
  for (int64_t size; (size = tw_collector_give_back_some(heap, TW_GIVEN_BACK_AT_ONCE));) {
    stats.given_back += (uint64_t)size;
    if (!looks(TW_GIVES_BACK)) return false;
  }
  return true;
}

bool tw_tidy_heap(bool (*work)(void)) {
  if (!tw_stop_others()) return false;
  tw_unlock_heap();
  work_has_come = work;
  last_look = tw_nanoseconds();
  bool done = collect(goes_on_marking) && tidy_blocks();
  *(done ? &stats.tidied : &stats.ended_early) += 1;
  pthread_mutex_lock(&tw_heap_lock);
  tw_go_on();
  return done;
}

struct tw_heap_size tw_heap_size(void) {
  pthread_mutex_lock(&tw_heap_lock);
  struct tw_heap_size size = {.memory = (size_t)tw_collector_memory(heap), .in_use = in_use};
  pthread_mutex_unlock(&tw_heap_lock);
  return size;
}

// ── Start and end ─────────────────────────────────────────────────────────────────────────

static bool is_on(const char *name) {
  char *value = getenv(name);
  return value && *value && strcmp(value, "0");
}

void tw_start_heap(void) {
  choose_size();
  options.check = is_on("TW_GC_CHECK");
  options.stats = is_on("TW_GC_STATS");
  options.move = is_on("TW_GC_MOVE");
  if (is_on("TW_GC_EVERY")) {
    char *every = getenv("TW_GC_EVERY"), *end;
    options.every_range = !strcmp(every, "range");
    options.every = options.every_range ? 0 : strtoull(every, &end, 10);
    if (!options.every_range && (*end || !options.every)) tw_trap("TW_GC_EVERY has to be a number or `range`");
  }
  heap = tw_collector_create(ADDRESSES_PER_BYTE * (int64_t)heap_size, (int64_t)heap_size, (int64_t)tw_program.types, tw_program.type_count, TW_LEAST_ALLOWANCE);
}

void tw_end_heap(void) {
  say_what_was_searched();
  if (!options.stats) return;
  fprintf(stderr, "collections: %" PRIu64 ", all: %.1f ms, longest: %.2f ms, most in use after one: %.1f MB of %zu, work was shared: %" PRIu64 " times, objects moved: %" PRIu64 " times and left %" PRIu64 " blocks\n",
          stats.collections, (double)stats.ns / 1e6, (double)stats.longest_ns / 1e6,
          (double)stats.most_used / 0x1p20, heap_size >> 20, tw_times_shared, stats.moves, stats.blocks_left);
  fprintf(stderr, "while it waited: tidied %" PRIu64 " times, ended early %" PRIu64 " times, given back: %.1f MB, longest step to mark: %.2f ms, to choose: %.2f ms, to find places: %.2f ms, to move: %.2f ms, to give back: %.2f ms\n",
          stats.tidied, stats.ended_early, (double)stats.given_back / 0x1p20, (double)stats.longest_step[TW_MARKS] / 1e6, (double)stats.longest_step[TW_CHOOSES] / 1e6,
          (double)stats.longest_step[TW_FINDS_PLACES] / 1e6, (double)stats.longest_step[TW_MOVES] / 1e6, (double)stats.longest_step[TW_GIVES_BACK] / 1e6);
}
#endif
