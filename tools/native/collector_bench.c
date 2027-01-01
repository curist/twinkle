// Marking in Twinkle (boot/collector/mark.tw) against the same algorithm written by hand in C, and
// against marks in the header of each object, in one program and on the same heaps. `collector_bench.py` adds this file to the C files of a program with the collector. It
// puts the declarations of the functions before it, and HEAP_CREATE, MARK_TRACE and so on are their names.
#include "twinkle_system.h"

// ── The collector in C ────────────────────────────────────────────────────────────────────

#define LINE_BITS 4

// What the C needs of the state, which only boot/collector/heap.tw knows how to find.
typedef struct {
  uint64_t start, end;
  char *types;
  uint64_t *lines, *ranges, *starts, *marks;
  uint64_t **stack, **top;
  uint64_t *queue;
} Heap;
static Heap state_of(int64_t heap) {
  return (Heap){(uint64_t)HEAP_START(heap), (uint64_t)HEAP_END(heap), (char *)HEAP_TYPES(heap), (uint64_t *)HEAP_LINES(heap),
                (uint64_t *)HEAP_RANGES(heap), (uint64_t *)HEAP_STARTS(heap), (uint64_t *)HEAP_MARKS(heap),
                (uint64_t **)MARKER_FIRST(MARKER_OF(heap, 0)), (uint64_t **)MARKER_TOP(MARKER_OF(heap, 0)), (uint64_t *)MARKER_QUEUE(MARKER_OF(heap, 0))};
}

typedef struct {
  uint32_t size, element, references, offsets;
} Type;

// Where the marks are: in the table, as in Twinkle, or in the header of each object, with two
// values that alternate.
typedef enum { TABLE, HEADER } Marks;
#define MARK_BITS ((uint64_t)3 << 24)
static uint64_t mark_in_header = (uint64_t)1 << 24;

// Puts the object on the stack if it is new, without a jump.
TW_INLINE uint64_t **reach(Marks kind, uint64_t reference, uint64_t *marks, uint64_t mark, uint64_t **top) {
  static uint64_t none;
  *top = (uint64_t *)reference;
  uint64_t is_object = (reference != 0) & ~reference;
  if (kind == TABLE) {
    uint64_t *word = is_object ? marks + (reference >> 9) : &none, bits = *word;
    *word = bits | is_object << (reference >> 3 & 63);
    return top + (is_object & ~(bits >> (reference >> 3 & 63)));
  }
  uint64_t *object = is_object ? (uint64_t *)reference : &none, header = *object;
  *object = is_object ? (header & ~MARK_BITS) | mark : header;
  return top + (is_object & ((header & MARK_BITS) != mark));
}

TW_INLINE void trace(Marks kind, int64_t number) {
  Heap state = state_of(number), *heap = &state;
  char *types = heap->types;
  uint64_t mark = mark_in_header;
  uint64_t **bottom = heap->stack, **top = heap->top;
  uint64_t *lines = heap->lines - (heap->start >> (LINE_BITS + 6));
  uint64_t *marks = heap->marks - (heap->start >> 9);
  memset(heap->lines, 0, (heap->end - heap->start) >> (LINE_BITS + 3));
  memset(heap->ranges, 0, (heap->end - heap->start) >> (LINE_BITS + 3));

  uint64_t in_queue = (uint64_t)MARKER_QUEUE_LENGTH(), last_place = in_queue - 1;
  uint64_t entered = 0, left = 0;
  while (top > bottom || left < entered) {
    if (top > bottom && entered - left < in_queue) {
      uint64_t next = (uint64_t)*--top;
      __builtin_prefetch((void *)next);
      __builtin_prefetch(lines + (next >> (LINE_BITS + 6)));
      heap->queue[entered++ & last_place] = next;
      continue;
    }
    uint64_t at = heap->queue[left++ & last_place];
    uint64_t header = *(uint64_t *)at, length = header >> 32;
    Type *type = (Type *)types + (header & 0xFFFFFF);
    uint64_t size = type->size + length * type->element;
    uint64_t line = at >> LINE_BITS, last = (at + size - 1) >> LINE_BITS;
    if ((line & 63) + (last - line) < 64) {
      lines[line >> 6] |= (((uint64_t)2 << (last - line)) - 1) << (line & 63);
    } else if (size <= 32768) {
      for (; line <= last; line++) lines[line >> 6] |= (uint64_t)1 << (line & 63);
    }

    if (type->element) {
      if (type->references) {
        for (uint64_t *slot = (uint64_t *)at + 1, *end = slot + length; slot < end; slot++) top = reach(kind, *slot, marks, mark, top);
      }
    } else {
      uint32_t *offset = (uint32_t *)(types + type->offsets), *end = offset + type->references;
      for (; offset < end; offset++) top = reach(kind, *(uint64_t *)(at + *offset), marks, mark, top);
    }
  }
  MARKER_SET_TOP(MARKER_OF(number, 0), (int64_t)top);
  HEAP_SWAP_STARTS_AND_MARKS(number);
}

static void trace_with_table(int64_t heap) { trace(TABLE, heap); }
static void trace_with_header(int64_t heap) { trace(HEADER, heap); }

// What comes before, and is not measured.
static void begin(int64_t number, uint64_t root, bool in_header) {
  Heap state = state_of(number), *heap = &state;
  if (in_header) mark_in_header ^= MARK_BITS;
  memset(heap->marks, 0, (heap->end - heap->start) >> 6);
  heap->marks[(root - heap->start) >> 9] |= (uint64_t)1 << (root >> 3 & 63);
  *(uint64_t *)root = (*(uint64_t *)root & ~MARK_BITS) | mark_in_header;
  *heap->top = (uint64_t *)root;
  MARKER_SET_TOP(MARKER_OF(number, 0), (int64_t)(heap->top + 1));
}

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

// A heap that is in use up to its end, as if everything had been allocated.
static int64_t new_heap(uint64_t size) {
  int64_t heap = HEAP_CREATE((int64_t)size, (int64_t)size, types(), TYPES, 1);
  HEAP_SET_END(heap, HEAP_RESERVED_END(heap));
  HEAP_SET_MEMORY(heap, HEAP_MOST_MEMORY(heap));
  return heap;
}

// The places of `n` objects: one after the other, or in random order.
static uint64_t *places(int64_t heap, uint64_t n, uint64_t size, bool shuffled) {
  uint64_t *at = malloc(n * sizeof *at);
  for (uint64_t i = 0; i < n; i++) at[i] = (uint64_t)HEAP_START(heap) + i * size;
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
  int64_t heap = new_heap(n * 32);
  uint64_t *at = places(heap, n, 32, shuffled), *rest = at;
  uint64_t root = tree(&rest, n);
  free(at);
  return (Case){name, heap, root, n, 2 * n};
}

static Case chain(const char *name, uint64_t n, bool shuffled) {
  int64_t heap = new_heap(n * 16);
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
  int64_t heap = new_heap(leaves * 16 + arrays * size + 8 + 8 * arrays);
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
  // Every eighth leaf has only numbers in its places.
  return (Case){name, heap, (uint64_t)root, leaves / 8 * 7 + arrays + 1, arrays * length + arrays};
}

// ── Measuring ─────────────────────────────────────────────────────────────────────────────

// Nanoseconds for marking the heap `times` times.
static double measure(Case *c, void (*volatile marker)(int64_t), int times) {
  uint64_t sum = 0;
  for (int i = 0; i < times; i++) {
    begin(c->heap, c->root, marker == trace_with_header);
    uint64_t before = tw_nanoseconds();
    marker(c->heap);
    sum += tw_nanoseconds() - before;
  }
  return (double)sum / times;
}

// Every line and object that is marked, so that all do the same work. The marks in headers are
// compared through the number of objects.
static uint64_t outcome(Case *c, void (*marker)(int64_t), bool in_header) {
  measure(c, marker, 1);
  Heap state = state_of(c->heap), *h = &state;
  uint64_t hash = 0, marked = 0;
  for (uint64_t i = 0; i < (h->end - h->start) >> (LINE_BITS + 6); i++) hash = hash * 31 + h->lines[i];
  if (in_header) {
    for (uint64_t at = h->start; at < h->end; at += 8) marked += (*(uint64_t *)at & MARK_BITS) == mark_in_header;
  } else {
    for (uint64_t i = 0; i < (h->end - h->start) >> 9; i++) marked += (uint64_t)__builtin_popcountll(h->starts[i]);
  }
  if (marked < c->objects || (!in_header && marked > c->objects)) tw_trap("not all objects are marked");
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
  void (*markers[])(int64_t) = {MARK_TRACE, trace_with_table, trace_with_header};
  for (size_t i = 0; i < sizeof cases / sizeof *cases; i++) {
    Case *c = &cases[i];
    uint64_t expected = outcome(c, MARK_TRACE, false);
    if (outcome(c, trace_with_table, false) != expected || outcome(c, trace_with_header, true) != expected) {
      tw_trap("not all mark the same");
    }
    int times = 1 + (int)(4000000 / (c->references + c->objects));
    for (int r = 0; r < rounds; r++) {
      double ns[3];
      for (int k = 0; k < 3; k++) ns[(r + k) % 3] = measure(c, markers[(r + k) % 3], times);
      printf("%s\t%llu\t%llu\t%f\t%f\t%f\n", c->name, c->objects, c->references, ns[0], ns[1], ns[2]);
    }
  }
  return 0;
}
