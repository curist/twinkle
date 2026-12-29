// Marking in Twinkle (boot/collector/mark.tw) against the same algorithm written by hand in C,
// in one program and on the same heaps. `collector_bench.py` builds it: PROGRAM is the C of a program with the collector,
// and CREATE and TRACE are the names of its functions there.
#define main unused_main
#include PROGRAM
#undef main
#include <time.h>

// ── The collector in C ────────────────────────────────────────────────────────────────────

typedef struct {
  uint64_t start, end;
  char *types;
  uint64_t mark;
  uint8_t *lines;
  uint32_t *blocks;
  uint64_t **stack, **top;
} Heap;

typedef struct {
  uint32_t size, element, references, offsets;
} Type;

#define MARK_BITS ((uint64_t)3 << 24)

static inline uint64_t **reach(uint64_t reference, uint64_t mark, uint64_t **top) {
  if (reference == 0 || (reference & 1)) return top;
  uint64_t *object = (uint64_t *)reference;
  uint64_t header = *object;
  if ((header & MARK_BITS) == mark) return top;
  *object = (header & ~MARK_BITS) | mark;
  *top = object;
  return top + 1;
}

static void trace(Heap *heap) {
  char *types = heap->types;
  uint64_t mark = heap->mark;
  uint64_t **bottom = heap->stack, **top = heap->top;
  uint8_t *lines = heap->lines - (heap->start >> 7);

  while (top > bottom) {
    uint64_t *object = *--top;
    uint64_t at = (uint64_t)object, header = *object, length = header >> 32;
    Type *type = (Type *)types + (header & 0xFFFFFF);

    uint8_t *last = lines + ((at + type->size + length * type->element - 1) >> 7);
    for (uint8_t *line = lines + (at >> 7); line <= last; line++) {
      *line = 1;
      // Without this, clang calls memset here, and nearly always for one byte. Small objects
      // then take 1.8 times as long. It does not do that for the C of Twinkle.
#ifndef WITH_MEMSET
      __asm__ volatile("");
#endif
    }

    if (type->element) {
      if (type->references) {
        for (uint64_t *slot = object + 1, *end = slot + length; slot < end; slot++) top = reach(*slot, mark, top);
      }
    } else {
      uint32_t *offset = (uint32_t *)(types + type->offsets), *end = offset + type->references;
      for (; offset < end; offset++) top = reach(*(uint64_t *)(at + *offset), mark, top);
    }
  }
  heap->top = top;
}

// What comes before, and is not measured.
static void begin(Heap *heap, uint64_t root) {
  heap->mark ^= MARK_BITS;
  memset(heap->lines, 0, (heap->end - heap->start) >> 7);
  heap->top = reach(root, heap->mark, heap->top);
}

static void trace_in_c(int64_t heap) { trace((Heap *)heap); }

// ── Heaps ─────────────────────────────────────────────────────────────────────────────────

enum { LEAF = 1, LINK, NODE, ARRAY, TYPES };

static int64_t types(void) {
  int64_t at = twinkle_raw__reserve(4096);
  Type *t = (Type *)at;
  uint32_t *offsets = (uint32_t *)(t + TYPES);
  uint32_t first = (uint32_t)((char *)offsets - (char *)t);
  offsets[0] = 8, offsets[1] = 24;
  t[LEAF] = (Type){16, 0, 0, 0};
  t[LINK] = (Type){16, 0, 1, first};
  t[NODE] = (Type){32, 0, 2, first};
  t[ARRAY] = (Type){8, 8, 1, 0};
  return at;
}

typedef struct {
  const char *name;
  int64_t heap;
  uint64_t root, objects, references;
} Case;

static uint64_t seed = 88172645463325252u;
static uint64_t next_random(void) {
  seed ^= seed << 13, seed ^= seed >> 7, seed ^= seed << 17;
  return seed;
}

// The places of `n` objects: one after the other, or in random order.
static uint64_t *places(int64_t heap, uint64_t n, uint64_t size, bool shuffled) {
  uint64_t *at = malloc(n * sizeof *at);
  for (uint64_t i = 0; i < n; i++) at[i] = ((Heap *)heap)->start + i * size;
  if (shuffled) {
    for (uint64_t i = n - 1; i > 0; i--) {
      uint64_t j = next_random() % (i + 1), other = at[i];
      at[i] = at[j], at[j] = other;
    }
  }
  return at;
}

// A balanced tree of `n` nodes. The marker meets the objects in the order of `at`.
static uint64_t tree(uint64_t **at, uint64_t n) {
  if (n == 0) return 0;
  uint64_t *node = (uint64_t *)*(*at)++;
  uint64_t in_second = (n - 1) / 2;
  node[0] = NODE;
  node[2] = 12345;
  node[3] = tree(at, n - 1 - in_second);
  node[1] = tree(at, in_second);
  return (uint64_t)node;
}

static Case small_objects(const char *name, uint64_t n, bool shuffled) {
  int64_t heap = CREATE((int64_t)n * 32, types());
  uint64_t *at = places(heap, n, 32, shuffled), *rest = at;
  uint64_t root = tree(&rest, n);
  free(at);
  return (Case){name, heap, root, n, 2 * n};
}

static Case chain(const char *name, uint64_t n, bool shuffled) {
  int64_t heap = CREATE((int64_t)n * 16, types());
  uint64_t *at = places(heap, n, 16, shuffled);
  for (uint64_t i = 0; i < n; i++) {
    uint64_t *link = (uint64_t *)at[i];
    link[0] = LINK, link[1] = i + 1 < n ? at[i + 1] : 0;
  }
  uint64_t root = at[0];
  free(at);
  return (Case){name, heap, root, n, n};
}

// An array of `arrays` arrays that lead to `length` places each, all in the same `leaves` objects.
static Case large_arrays(const char *name, uint64_t arrays, uint64_t length, uint64_t leaves) {
  uint64_t size = 8 + 8 * length;
  int64_t heap = CREATE((int64_t)(leaves * 16 + arrays * size + 8 + 8 * arrays), types());
  uint64_t *leaf = places(heap, leaves, 16, false);
  for (uint64_t i = 0; i < leaves; i++) *(uint64_t *)leaf[i] = LEAF;
  uint64_t first = leaf[leaves - 1] + 16, *root = (uint64_t *)(first + arrays * size);
  root[0] = ARRAY | arrays << 32;
  for (uint64_t a = 0; a < arrays; a++) {
    uint64_t *array = (uint64_t *)(first + a * size);
    array[0] = ARRAY | length << 32;
    root[1 + a] = (uint64_t)array;
    // Numbers in between, as in generic containers.
    for (uint64_t i = 0; i < length; i++) array[1 + i] = i % 8 == 7 ? i << 1 | 1 : leaf[(a * length + i) % leaves];
  }
  free(leaf);
  return (Case){name, heap, (uint64_t)root, leaves + arrays + 1, arrays * length + arrays};
}

// ── Measuring ─────────────────────────────────────────────────────────────────────────────

// Nanoseconds for marking the heap `times` times.
static double measure(Case *c, void (*volatile marker)(int64_t), int times) {
  uint64_t sum = 0;
  for (int i = 0; i < times; i++) {
    begin((Heap *)c->heap, c->root);
    uint64_t before = clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
    marker(c->heap);
    sum += clock_gettime_nsec_np(CLOCK_UPTIME_RAW) - before;
  }
  return (double)sum / times;
}

// Every line and object that is marked, so that both do the same work.
static uint64_t outcome(Case *c, void (*marker)(int64_t), uint64_t size) {
  Heap *h = (Heap *)c->heap;
  measure(c, marker, 1);
  uint64_t hash = 0;
  for (uint64_t i = 0; i < (h->end - h->start) >> 7; i++) hash = hash * 31 + h->lines[i];
  for (uint64_t at = h->start; at < h->end; at += size) hash = hash * 31 + ((*(uint64_t *)at & MARK_BITS) == h->mark);
  return hash;
}

int main(int argc, char **argv) {
  int rounds = argc > 1 ? atoi(argv[1]) : 15;
  Case cases[] = {
      small_objects("small objects in order, in cache", 4000, false),
      small_objects("small objects in random order, in cache", 4000, true),
      small_objects("small objects in order", 3000000, false),
      small_objects("small objects in random order", 3000000, true),
      chain("chain in order", 5000000, false),
      chain("chain in random order", 2000000, true),
      large_arrays("large arrays, in cache", 4, 4000, 4000),
      large_arrays("large arrays", 40, 200000, 4000000),
  };
  for (size_t i = 0; i < sizeof cases / sizeof *cases; i++) {
    Case *c = &cases[i];
    // The mark is another one each time, and both start with the same one here.
    uint64_t a = outcome(c, TRACE, 8), skipped = outcome(c, TRACE, 8);
    (void)skipped;
    uint64_t b = outcome(c, trace_in_c, 8);
    if (a != b) tw_trap("the two do not mark the same");
    int times = 1 + (int)(4000000 / (c->references + c->objects));
    for (int r = 0; r < rounds; r++) {
      double twinkle, in_c;
      if (r & 1) {
        in_c = measure(c, trace_in_c, times), twinkle = measure(c, TRACE, times);
      } else {
        twinkle = measure(c, TRACE, times), in_c = measure(c, trace_in_c, times);
      }
      printf("%s\t%llu\t%llu\t%f\t%f\n", c->name, c->objects, c->references, twinkle, in_c);
    }
  }
  return 0;
}
