// What allocation costs with the collector in boot/collector, and how much memory it leaves
// unused: a program that keeps some objects, and replaces one of them at random each time it makes a
// new one. `collector_bench.py` adds this file to the C files of a program with the collector. It puts
// the declarations of the functions before it, and their names are macros as well.
#include <time.h>

static int64_t heap, thread;
static struct tw_room room;

static void start_heap(int64_t types, int64_t allowance) {
  room = (struct tw_room){0};
  heap = HEAP_CREATE((int64_t)8 << 30, (int64_t)8 << 30, types, allowance);
  thread = HEAP_NEW_THREAD();
  HEAP_USE_RANGE(thread, (int64_t)&room.next, (int64_t)&room.limit);
}
static int64_t take(int64_t size) {
  int64_t own = ALLOCATE_FROM_OWN(heap, thread, size);
  return own ? own : ALLOCATE_ALLOCATE(heap, thread, size);
}

enum { LEAF = 1, ARRAY, BYTES, TYPES };

static uint64_t clock_ns(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }

// What one look at the clock costs, which is about as much as a call of the slow path.
static double clock_cost(void) {
  uint64_t before = clock_ns();
  for (int i = 0; i < 1000000; i++) clock_ns();
  return (double)(clock_ns() - before) / 1e6;
}

static uint64_t seed = 88172645463325252u;
static uint64_t next_random(void) {
  seed ^= seed << 13, seed ^= seed >> 7, seed ^= seed << 17;
  return seed;
}

// ── The program ───────────────────────────────────────────────────────────────────────────

static uint64_t slow_calls, slow_ns, collections, collect_ns;
static uint64_t used;
static uint64_t *kept;

__attribute__((noinline)) static char *allocate_slowly(int64_t size) {
  uint64_t before = clock_ns();
  int64_t at = take(size);
  slow_ns += clock_ns() - before, slow_calls++;
  if (!at) {
    before = clock_ns();
    ALLOCATE_CLOSE_RANGES(heap, thread);
    MARK_BEGIN(heap);
    MARK_ADD_ROOT(heap, (int64_t)kept);
    MARK_TRACE(heap);
    used = (uint64_t)SWEEP_SWEEP(heap);
    collect_ns += clock_ns() - before, collections++;
    at = take(size);
  }
  return (char *)at;
}

TW_INLINE uint64_t *allocate(size_t size, uint64_t header) {
  char *at = room.next;
  if (TW_LIKELY(size <= (size_t)(room.limit - at))) room.next = at + size;
  else at = allocate_slowly((int64_t)size);
  *(uint64_t *)at = header;
  return (uint64_t *)at;
}

// Prints what the program did, without the time for the clocks.
static void print(const char *name, uint64_t objects, uint64_t allocated, uint64_t ns, uint64_t alive) {
  double clocks = clock_cost() * (double)slow_calls;
  printf("%s\t%llu\t%llu\t%.0f\t%llu\t%.0f\t%llu\t%llu\t%llu\t%llu\t%llu\n", name, objects, allocated, (double)ns - 2 * clocks,
         slow_calls, (double)slow_ns - clocks, collections, collect_ns, alive, used, (unsigned long long)(HEAP_END(heap) - HEAP_START(heap)));
}

typedef struct {
  const char *name;
  // Of a thousand objects: medium ones from 256 bytes to 4 KB, those up to a block, and large ones
  // up to 300 KB. The others have 16 to 80 bytes.
  int medium, up_to_block, large;
  uint64_t alive;
} Mix;

static size_t random_size(const Mix *m) {
  int kind = (int)(next_random() % 1000);
  if (kind < m->large) return 32776 + next_random() % (270000 / 8) * 8;
  kind -= m->large;
  if (kind < m->up_to_block) return 4096 + next_random() % ((32768 - 4096) / 8 + 1) * 8;
  kind -= m->up_to_block;
  if (kind < m->medium) return 256 + next_random() % (3840 / 8) * 8;
  return 16 + next_random() % 9 * 8;
}

static uint64_t size_of(uint64_t *object) { return 8 + (*object >> 32); }

// Only the first bytes are written, since most of the time would go into that otherwise.
static uint64_t *new_object(size_t size) {
  uint64_t *object = allocate(size, BYTES | (uint64_t)(size - 8) << 32);
  object[1] = size;
  return object;
}

static void run(const Mix *m) {
  int64_t types = twinkle_raw__reserve(4096);
  uint32_t(*t)[4] = (uint32_t(*)[4])types;
  memcpy(t[LEAF], (uint32_t[4]){32, 0, 0, 0}, 16);
  memcpy(t[ARRAY], (uint32_t[4]){8, 8, 1, 0}, 16);
  memcpy(t[BYTES], (uint32_t[4]){8, 1, 0, 0}, 16);
  start_heap(types, 16 << 20);
  slow_calls = slow_ns = collections = collect_ns = 0;

  double mean = 0;
  for (int i = 0; i < 10000; i++) mean += (double)random_size(m) / 10000;
  uint64_t count = (uint64_t)((double)m->alive / mean) + 1;
  kept = 0;
  uint64_t *array = allocate(8 + 8 * count, ARRAY | count << 32);
  memset(array + 1, 0, 8 * count);
  kept = array;
  uint64_t alive = 0, allocated = 0, objects = 0, before = clock_ns();
  for (uint64_t i = 0; i < count; i++) array[1 + i] = (uint64_t)new_object(random_size(m));

  while (allocated < 20 * m->alive || collections < 5) {
    size_t size = random_size(m);
    array[1 + next_random() % count] = (uint64_t)new_object(size);
    allocated += size, objects++;
  }
  uint64_t ns = clock_ns() - before;

  // Now everything that is dead goes.
  ALLOCATE_CLOSE_RANGES(heap, thread);
  MARK_BEGIN(heap), MARK_ADD_ROOT(heap, (int64_t)kept), MARK_TRACE(heap), used = (uint64_t)SWEEP_SWEEP(heap);
  for (uint64_t i = 0; i < count; i++) alive += size_of((uint64_t *)array[1 + i]);
  alive += 8 + 8 * count;
  print(m->name, objects, allocated, ns, alive);
}

// Small objects that all die at once.
static void run_dying(const char *name, uint64_t allowance) {
  int64_t types = twinkle_raw__reserve(4096);
  memcpy((char *)types + 16 * LEAF, (uint32_t[4]){32, 0, 0, 0}, 16);
  start_heap(types, (int64_t)allowance);
  kept = 0, used = 0;
  uint64_t objects = 100000000;
  slow_calls = slow_ns = collections = collect_ns = 0;
  uint64_t before = clock_ns();
  for (uint64_t i = 0; i < objects; i++) {
    uint64_t *object = allocate(32, LEAF);
    object[1] = i, object[2] = i, object[3] = i;
  }
  uint64_t ns = clock_ns() - before;
  print(name, objects, objects * 32, ns, 0);
}

int main(void) {
  const uint64_t mb = 1 << 20;
  // As long as nothing is freed, all memory is fresh from the system.
  run_dying("all die, never freed", 8192 * mb);
  run_dying("all die, 16 MB between collections", 16 * mb);
  run_dying("all die, 2 MB between collections", 2 * mb);
  Mix mixes[] = {
      {"small", 0, 0, 0, 64 * mb},
      {"small, 1% medium", 10, 0, 0, 64 * mb},
      {"small, 5% medium", 50, 0, 0, 64 * mb},
      {"small, 1% up to a block", 0, 10, 0, 64 * mb},
      {"4 KB to a block", 0, 1000, 0, 64 * mb},
      {"small, 0.1% large", 0, 0, 1, 64 * mb},
      {"all kinds", 50, 10, 1, 64 * mb},
      {"large", 0, 0, 1000, 256 * mb},
      {"all kinds, 1 GB", 50, 10, 1, 1024 * mb},
  };
  for (size_t i = 0; i < sizeof mixes / sizeof *mixes; i++) run(&mixes[i]);
  return 0;
}
