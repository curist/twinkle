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
//   TW_GC_FILL=1         after a collection, writes over all memory that is free
//   TW_GC_CHECK=1        in each collection, checks all objects that were made and all globals
// With TW_NEVER_FREE:
//   TW_TOUCH_MB=N        uses so much memory before the start, to measure without the time that the
//                        system takes for memory that is used for the first time
#include "twinkle_threads.h"

#ifndef TW_ALLOC_MALLOC

static size_t heap_size;

// More than this is moved to disk and back, or leaves nothing for other programs.
static size_t default_size(void) {
  uint64_t memory = tw_usable_memory();
  if (!memory) tw_trap("the system does not say how much memory it has: set TW_HEAP_MB");
#ifdef TW_COLLECTOR
  return memory / 2;
#else
  return memory;
#endif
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

_Noreturn void tw_out_of_memory(void) {
  char message[200];
#ifdef TW_COLLECTOR
  snprintf(message, sizeof message, "out of memory: the program holds too much for %zu MB (TW_HEAP_MB sets another limit)",
           heap_size >> 20);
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
_Noreturn void tw_out_of_memory(void) { tw_die("out of memory (this program never frees any)"); }
// Only the program that shows errors has a range, and gets no second one.
void *tw_allocate_slowly(size_t size) { tw_report_plainly(); }

#elif defined(TW_NEVER_FREE)

void tw_start_heap(void) {
  choose_size();
  struct tw_room *room = &TW_STATE->room;
  room->next = tw_reserve(heap_size);
  if (!room->next) tw_trap("no address space for objects");
  room->limit = room->next + heap_size;
  char *touch = getenv("TW_TOUCH_MB");
  if (touch) memset(room->next, 1, (size_t)atoll(touch) << 20);
}
void tw_end_heap(void) {}
void *tw_allocate_slowly(size_t size) {
  if (tw_report.message) tw_report_plainly();
  tw_out_of_memory();
}

#else

// The state of the collector. Only boot/collector/heap.tw knows what is in it.
static int64_t heap;

// The first collection comes after so many bytes, and later ones never after less.
#ifndef TW_LEAST_ALLOWANCE
#define TW_LEAST_ALLOWANCE ((int64_t)32 << 20)
#endif

// The heap has so many times more addresses than memory, so that a large object finds enough of them in a
// row although objects never move. Unused ones cost nothing. The worst program for this way to choose a
// place needs about as many times more as the largest object has bits in its number of blocks.
#define ADDRESSES_PER_BYTE 16

static struct {
  uint64_t every;
  bool every_range, fill, check, stats;
} options;

static struct {
  uint64_t collections, ns, longest_ns, most_used;
} stats;

// ── Room for new objects ──────────────────────────────────────────────────────────────────

// Where the end of the room is. With TW_GC_EVERY=N the program sees an empty one, so that each allocation comes here.
static char **limit_of(struct tw_room *room) { return options.every ? &room->thread->limit : &room->limit; }

static void close_ranges(void) {
  struct tw_room *room = &TW_STATE->room;
  tw_collector_close_ranges(room->thread->in_collector, (int64_t)&room->next, (int64_t)limit_of(room));
  room->limit = room->next;
}

// ── What the program holds ────────────────────────────────────────────────────────────────

// The stack from this frame to the start of the task that runs. Clang may keep only an address in the
// middle of an object, or the one behind it, which `add_words` knows.
static __attribute__((noinline)) void add_stack(void) {
  char *here = __builtin_frame_address(0);
  tw_collector_add_words(heap, (int64_t)here, (int64_t)TW_STATE);
}

// Registers that a function has to leave as they were can hold a reference of any caller. After
// this they are in the frame of this function, which `add_stack` looks at. All other registers were
// saved by whoever called the allocation.
static __attribute__((noinline)) void add_registers_and_stack(void) {
  uint64_t registers[TW_SAVED_REGISTERS];
  __asm__ volatile(TW_SAVE_REGISTERS : : "r"(registers) : "memory");
  add_stack();
  // The array is in use until here.
  __asm__ volatile("" : : "r"(registers) : "memory");
}

// After `trace`, only what is alive is known.
static bool is_marked(tw_ref r) { return tw_collector_is_sound_reference(heap, (int64_t)r); }
static void add_reference(tw_ref r) { tw_collector_add_root(heap, (int64_t)r); }
static void add_words(char *from, char *to) { tw_collector_add_words(heap, (int64_t)from, (int64_t)to); }

// ── Collections ───────────────────────────────────────────────────────────────────────────

_Noreturn static void mistake(const char *what, int64_t at) {
  tw_flush_output();
  fprintf(stderr, "error: collection %" PRIu64 " found a mistake: %s\n", stats.collections + 1, what);
  if (at) {
    uint64_t *words = (uint64_t *)at;
    uint32_t type = words[0] & 0xFFFFFF;
    fprintf(stderr, "  the object at %p, header %" PRIx64 ", %s\n", (void *)at, words[0],
            type < tw_type_count && tw_type_names[type] ? tw_type_names[type] : "no type of the program");
    for (int i = 1; i <= 8; i++) {
      fprintf(stderr, "  %3d  %016" PRIx64 "%s\n", 8 * i, words[i],
              tw_collector_is_sound_reference(heap, (int64_t)words[i]) ? "" : "  no reference");
    }
  }
  // Not 1, which is for an error of the program, so that nobody takes one for the other.
  tw_exit(70);
}

static void check_reference(tw_ref r) {
  if (!tw_collector_is_sound_reference(heap, (int64_t)r)) mistake("a task or a channel holds an object that was freed", 0);
}
static void check_no_words(char *from, char *to) {}

static void check_before(void) {
  tw_collector_know_new_objects(heap);
  int64_t broken = tw_collector_broken_object(heap, tw_type_count);
  if (broken) mistake("an object is not complete, or refers to one that was freed", broken);
  for (uint32_t i = 0; i < tw_global_count; i++) {
    if (!tw_collector_is_sound_reference(heap, (int64_t)*tw_globals[i])) {
      mistake("a global refers to an object that was freed", 0);
    }
  }
  tw_each_task_root(check_reference, check_no_words);
}

// Gives the bytes that are in use.
static __attribute__((noinline)) uint64_t collect(void) {
  uint64_t start = tw_nanoseconds();
  close_ranges();
  tw_collector_begin(heap);
  if (options.check) check_before();
  for (uint32_t i = 0; i < tw_global_count; i++) tw_collector_add_root(heap, (int64_t)*tw_globals[i]);
  add_registers_and_stack();
  tw_each_task_root(add_reference, add_words);
  tw_collector_trace(heap);
  tw_forget_failures(is_marked);
  if (options.check) {
    int64_t unknown = tw_collector_unknown_object(heap);
    if (unknown) mistake("something was marked that is no object", unknown);
  }
  uint64_t used = (uint64_t)tw_collector_sweep(heap);
  if (options.fill) tw_collector_fill_dead(heap);

  uint64_t ns = tw_nanoseconds() - start;
  stats.collections++;
  stats.ns += ns;
  if (ns > stats.longest_ns) stats.longest_ns = ns;
  if (used > stats.most_used) stats.most_used = used;
  return used;
}

// ── Allocation ────────────────────────────────────────────────────────────────────────────

static void *allocate(size_t size) {
  struct tw_room *room = &TW_STATE->room;
  return (void *)tw_collector_allocate(heap, room->thread->in_collector, (int64_t)&room->next, (int64_t)limit_of(room), (int64_t)size);
}

static void *allocate_and_count(size_t size) {
  static uint64_t allocations;
  struct tw_room *room = &TW_STATE->room;
  void *at = 0;
  if (++allocations % options.every) {
    if (size <= (size_t)(room->thread->limit - room->next)) {
      at = room->next;
      room->next += size;
    } else {
      at = allocate(size);
    }
  }
  if (!at) {
    collect();
    at = allocate(size);
  }
  room->limit = room->next;
  return at;
}

void *tw_allocate_slowly(size_t size) {
  // The renderer of the trace has used up its memory, and the one of the program is not for it.
  if (tw_report.message) tw_report_plainly();
  tw_need_room();
  if (TW_UNLIKELY(options.every)) return allocate_and_count(size);
  void *at = options.every_range ? 0 : allocate(size);
  if (!at) {
    collect();
    at = allocate(size);
  }
  return at;
}

// ── Start and end ─────────────────────────────────────────────────────────────────────────

static bool is_on(const char *name) {
  char *value = getenv(name);
  return value && *value && strcmp(value, "0");
}

void tw_start_heap(void) {
  choose_size();
  options.fill = is_on("TW_GC_FILL");
  options.check = is_on("TW_GC_CHECK");
  options.stats = is_on("TW_GC_STATS");
  if (is_on("TW_GC_EVERY")) {
    char *every = getenv("TW_GC_EVERY"), *end;
    options.every_range = !strcmp(every, "range");
    options.every = options.every_range ? 0 : strtoull(every, &end, 10);
    if (!options.every_range && (*end || !options.every)) tw_trap("TW_GC_EVERY has to be a number or `range`");
  }
  heap = tw_collector_create(ADDRESSES_PER_BYTE * (int64_t)heap_size, (int64_t)heap_size, (int64_t)tw_types, TW_LEAST_ALLOWANCE);
  TW_STATE->room.thread->in_collector = tw_collector_new_thread();
}

void tw_end_heap(void) {
  if (!options.stats) return;
  fprintf(stderr, "collections: %" PRIu64 ", all: %.1f ms, longest: %.2f ms, most in use after one: %.1f MB of %zu\n",
          stats.collections, (double)stats.ns / 1e6, (double)stats.longest_ns / 1e6,
          (double)stats.most_used / 0x1p20, heap_size >> 20);
}
#endif
