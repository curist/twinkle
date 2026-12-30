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
//   TW_GC_WORK_MB=N      with TW_GC_EVERY=N: once the collections have gone through so much memory, there
//                        are half as many from then on, and so on. So a program with a large heap ends
//                        in a time that depends on the program, and not on its size times its length
//   TW_GC_FILL=1         after a collection, writes over all memory that is free
//   TW_GC_CHECK=1        in each collection, checks all objects that were made and all globals
// With TW_NEVER_FREE:
//   TW_TOUCH_MB=N        uses so much memory before the start, to measure without the time that the
//                        system takes for memory that is used for the first time
#include "twinkle.h"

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
  struct tw_ranges *ranges = &TW_STATE->ranges;
  ranges->next = tw_reserve(heap_size);
  if (!ranges->next) tw_trap("no address space for objects");
  ranges->limit = ranges->next + heap_size;
  char *touch = getenv("TW_TOUCH_MB");
  if (touch) memset(ranges->next, 1, (size_t)atoll(touch) << 20);
}
void tw_end_heap(void) {}
void *tw_allocate_slowly(size_t size) {
  if (tw_report.message) tw_report_plainly();
  tw_out_of_memory();
}

#else

// boot/collector/program.tw. An address is an `Int` there.
void tw_collector_create(int64_t heap, int64_t addresses, int64_t most_memory, int64_t types, int64_t least_allowance);
int64_t tw_collector_allocate(int64_t heap, int64_t size);
void tw_collector_begin(int64_t heap);
void tw_collector_add_root(int64_t heap, int64_t reference);
void tw_collector_add_words(int64_t heap, int64_t from, int64_t to);
void tw_collector_trace(int64_t heap);
int64_t tw_collector_sweep(int64_t heap);
void tw_collector_know_new_objects(int64_t heap);
int32_t tw_collector_is_sound_reference(int64_t heap, int64_t reference);
int64_t tw_collector_broken_object(int64_t heap, int64_t type_count);
int64_t tw_collector_unknown_object(int64_t heap);
void tw_collector_fill_dead(int64_t heap);

// The state of the collector, see boot/collector/heap.tw. Its first word says where the ranges are of whoever makes an object.
static struct {
  struct tw_ranges *ranges;
  uint64_t rest[37];
} heap;
#define HEAP ((int64_t)&heap)

// The first collection comes after so many bytes, and later ones never after less.
#ifndef TW_LEAST_ALLOWANCE
#define TW_LEAST_ALLOWANCE ((int64_t)32 << 20)
#endif

// The heap has so many times more addresses than memory, so that a large object finds enough of them in a
// row although objects never move. Unused ones cost nothing. The worst program for this way to choose a
// place needs about as many times more as the largest object has bits in its number of blocks.
#define ADDRESSES_PER_BYTE 16

static struct {
  uint64_t every, work;
  bool every_range, fill, check, stats;
} options;

static struct {
  uint64_t collections, ns, longest_ns, most_used;
} stats;

// ── What the program holds ────────────────────────────────────────────────────────────────

// The stack from this frame to the start of the task that runs. Clang may keep only an address in the
// middle of an object, or the one behind it, which `add_words` knows.
static __attribute__((noinline)) void add_stack(void) {
  char *here = __builtin_frame_address(0);
  tw_collector_add_words(HEAP, (int64_t)here, (int64_t)TW_STATE);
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
static bool is_marked(tw_ref r) { return tw_collector_is_sound_reference(HEAP, (int64_t)r); }
static void add_reference(tw_ref r) { tw_collector_add_root(HEAP, (int64_t)r); }
static void add_words(char *from, char *to) { tw_collector_add_words(HEAP, (int64_t)from, (int64_t)to); }

// ── Collections ───────────────────────────────────────────────────────────────────────────

_Noreturn static void mistake(const char *what, int64_t at) {
  fflush(stdout);
  fprintf(stderr, "error: collection %" PRIu64 " found a mistake: %s\n", stats.collections + 1, what);
  if (at) {
    uint64_t *words = (uint64_t *)at;
    uint32_t type = words[0] & 0xFFFFFF;
    fprintf(stderr, "  the object at %p, header %" PRIx64 ", %s\n", (void *)at, words[0],
            type < tw_type_count && tw_type_names[type] ? tw_type_names[type] : "no type of the program");
    for (int i = 1; i <= 8; i++) {
      fprintf(stderr, "  %3d  %016" PRIx64 "%s\n", 8 * i, words[i],
              tw_collector_is_sound_reference(HEAP, (int64_t)words[i]) ? "" : "  no reference");
    }
  }
  // Not 1, which is for an error of the program, so that nobody takes one for the other.
  tw_exit(70);
}

static void check_reference(tw_ref r) {
  if (!tw_collector_is_sound_reference(HEAP, (int64_t)r)) mistake("a task or a channel holds an object that was freed", 0);
}
static void check_no_words(char *from, char *to) {}

static void check_before(void) {
  tw_collector_know_new_objects(HEAP);
  int64_t broken = tw_collector_broken_object(HEAP, tw_type_count);
  if (broken) mistake("an object is not complete, or refers to one that was freed", broken);
  for (uint32_t i = 0; i < tw_global_count; i++) {
    if (!tw_collector_is_sound_reference(HEAP, (int64_t)*tw_globals[i])) {
      mistake("a global refers to an object that was freed", 0);
    }
  }
  tw_each_task_root(check_reference, check_no_words);
}

// Gives the bytes that are in use.
static __attribute__((noinline)) uint64_t collect(void) {
  uint64_t start = tw_nanoseconds();
  tw_collector_begin(HEAP);
  if (options.check) check_before();
  for (uint32_t i = 0; i < tw_global_count; i++) tw_collector_add_root(HEAP, (int64_t)*tw_globals[i]);
  add_registers_and_stack();
  tw_each_task_root(add_reference, add_words);
  tw_collector_trace(HEAP);
  tw_forget_failures(is_marked);
  if (options.check) {
    int64_t unknown = tw_collector_unknown_object(HEAP);
    if (unknown) mistake("something was marked that is no object", unknown);
  }
  uint64_t used = (uint64_t)tw_collector_sweep(HEAP);
  if (options.fill) tw_collector_fill_dead(HEAP);

  uint64_t ns = tw_nanoseconds() - start;
  stats.collections++;
  stats.ns += ns;
  if (ns > stats.longest_ns) stats.longest_ns = ns;
  if (used > stats.most_used) stats.most_used = used;
  return used;
}

// ── Allocation ────────────────────────────────────────────────────────────────────────────

static void *allocate_from_range(size_t size) {
  char *p = heap.ranges->next;
  if (size > (size_t)(heap.ranges->limit - p)) return 0;
  heap.ranges->next = p + size;
  return p;
}

// With TW_GC_EVERY=N, the program sees an empty range, so that each allocation comes here. This is
// where the range really ends.
static char *limit_of_range;
static uint64_t allocations, work;

static void *allocate_and_count(size_t size) {
  heap.ranges->limit = limit_of_range;
  void *at = 0;
  if (++allocations % options.every) {
    at = allocate_from_range(size);
    if (!at) at = (void *)tw_collector_allocate(HEAP, (int64_t)size);
  }
  if (!at) {
    // Even without any objects a collection has something to do.
    work += collect() + (64 << 10);
    if (options.work && work > options.work) {
      options.every *= 2;
      work = 0;
    }
    at = (void *)tw_collector_allocate(HEAP, (int64_t)size);
  }
  limit_of_range = heap.ranges->limit;
  heap.ranges->limit = heap.ranges->next;
  return at;
}

void *tw_allocate_slowly(size_t size) {
  // The renderer of the trace has used up its memory, and the one of the program is not for it.
  if (tw_report.message) tw_report_plainly();
  tw_need_room();
  heap.ranges = &TW_STATE->ranges;
  if (TW_UNLIKELY(options.every)) return allocate_and_count(size);
  void *at = options.every_range ? 0 : (void *)tw_collector_allocate(HEAP, (int64_t)size);
  if (!at) {
    collect();
    at = (void *)tw_collector_allocate(HEAP, (int64_t)size);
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
  if (is_on("TW_GC_WORK_MB")) {
    char *text = getenv("TW_GC_WORK_MB"), *end;
    options.work = strtoull(text, &end, 10) << 20;
    if (*end || !options.work) tw_trap("TW_GC_WORK_MB has to be a number of megabytes");
  }
  _Static_assert(sizeof heap == 8 * 38, "the size that boot/collector/heap.tw says");
  tw_collector_create(HEAP, ADDRESSES_PER_BYTE * (int64_t)heap_size, (int64_t)heap_size, (int64_t)tw_types, TW_LEAST_ALLOWANCE);
}

void tw_end_heap(void) {
  if (!options.stats) return;
  fprintf(stderr, "collections: %" PRIu64 ", all: %.1f ms, longest: %.2f ms, most in use after one: %.1f MB of %zu\n",
          stats.collections, (double)stats.ns / 1e6, (double)stats.longest_ns / 1e6,
          (double)stats.most_used / 0x1p20, heap_size >> 20);
}
#endif
