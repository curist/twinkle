// What machine code of our own code generator needs of the runtime, and nobody else. The file that includes this has before it what
// `lines` in src/compiler/codegen/native/agreed.tw writes: the types that the headers need, and TW_AGREED, a list of all that the code can use.
#pragma once

#include "twinkle_host.h"
#include "twinkle_text.h"

TW_KEEP_CALLS_APART

// ── Arrays ────────────────────────────────────────────────────────────────────────────────

// The same as TW_ARRAY_FILLED and the others in twinkle.h, for elements that are only known by their size. src/compiler/codegen/native/arrays.tw
// calls them. An element comes as 64 bits, a reference as its address, which keeps the object alive like the reference itself.

static tw_ref allocate_slowly(int64_t size) { return tw_allocate_slowly((size_t)size); }

static tw_ref new_array(int64_t id, int64_t size, int32_t length) {
  if (TW_UNLIKELY(length < 0)) tw_trap("requested new array is too large");
  size_t bytes = sizeof(struct tw_object) + (size_t)length * (size_t)size;
  return tw_allocate((bytes + 7) & ~(size_t)7, TW_HEADER((uint32_t)id, length));
}
static char *elements_of(tw_ref array) { return (char *)array + sizeof(struct tw_object); }

static tw_ref new_array_filled(int64_t id, int64_t size, int64_t element, int32_t length) {
  tw_ref array = new_array(id, size, length);
  char *at = elements_of(array);
  if (!element) memset(at, 0, (size_t)length * (size_t)size);
  else if (size == 1) memset(at, (int)(element & 255), (size_t)length);
  else if (size == 4) for (int32_t i = 0; i < length; i++) ((int32_t *)at)[i] = (int32_t)element;
  else for (int32_t i = 0; i < length; i++) ((int64_t *)at)[i] = element;
  return array;
}

// `data` is the address of `all` bytes of the program.
static tw_ref new_array_from_data(int64_t id, int64_t size, int64_t all, int64_t data, int32_t from, int32_t length) {
  size_t bytes = (size_t)(uint32_t)length * (size_t)size;
  if (TW_UNLIKELY((uint32_t)from + bytes > (size_t)all)) tw_trap_data();
  tw_ref array = new_array(id, size, length);
  memcpy(elements_of(array), (const char *)data + (uint32_t)from, bytes);
  return array;
}

static void copy_array(int64_t size, tw_ref to, int32_t at_to, tw_ref from, int32_t at_from, int32_t length) {
  uint64_t i = (uint32_t)at_to, j = (uint32_t)at_from, n = (uint32_t)length;
  if (TW_UNLIKELY(i + n > (uint32_t)TW_LENGTH(to) || j + n > (uint32_t)TW_LENGTH(from))) tw_trap_bounds();
  memmove(elements_of(to) + i * (uint64_t)size, elements_of(from) + j * (uint64_t)size, n * (uint64_t)size);
}

// ── Traps that are a part of an operation in C ────────────────────────────────────────────

_Noreturn static void trap_unreachable(void) { tw_trap("unreachable"); }
_Noreturn static void trap_division(void) { tw_trap("divide by zero"); }
_Noreturn static void trap_rest(void) { tw_trap("remainder by zero"); }
_Noreturn static void trap_quotient(void) { tw_trap(TW_QUOTIENT_TOO_LARGE); }
_Noreturn static void trap_memory(void) { tw_trap("memory access out of bounds"); }
_Noreturn static void trap_to_int(void) { tw_trap("float unrepresentable in integer range"); }

// ── Checks ────────────────────────────────────────────────────────────────────────────────

#ifdef __aarch64__
// `tw_stop_here` for code that believes that a check changes no register. The collector finds the references of the code on the stack then.
void stop_here(void) __asm__("tw_stop_here_for_code");
__asm__(".p2align 2\ntw_stop_here_for_code:\n"
        "stp x29, x30, [sp, #-352]!\n mov x29, sp\n"
        "stp x0, x1, [sp, #16]\n stp x2, x3, [sp, #32]\n stp x4, x5, [sp, #48]\n stp x6, x7, [sp, #64]\n"
        "stp x8, x9, [sp, #80]\n stp x10, x11, [sp, #96]\n stp x12, x13, [sp, #112]\n stp x14, x15, [sp, #128]\n"
        "stp x16, x17, [sp, #144]\n"
        "stp d0, d1, [sp, #160]\n stp d2, d3, [sp, #176]\n stp d4, d5, [sp, #192]\n stp d6, d7, [sp, #208]\n"
        "stp d16, d17, [sp, #224]\n stp d18, d19, [sp, #240]\n stp d20, d21, [sp, #256]\n stp d22, d23, [sp, #272]\n"
        "stp d24, d25, [sp, #288]\n stp d26, d27, [sp, #304]\n stp d28, d29, [sp, #320]\n stp d30, d31, [sp, #336]\n"
#ifdef __APPLE__
        "bl _tw_stop_here\n"
#else
        "bl tw_stop_here\n"
#endif
        "ldp x0, x1, [sp, #16]\n ldp x2, x3, [sp, #32]\n ldp x4, x5, [sp, #48]\n ldp x6, x7, [sp, #64]\n"
        "ldp x8, x9, [sp, #80]\n ldp x10, x11, [sp, #96]\n ldp x12, x13, [sp, #112]\n ldp x14, x15, [sp, #128]\n"
        "ldp x16, x17, [sp, #144]\n"
        "ldp d0, d1, [sp, #160]\n ldp d2, d3, [sp, #176]\n ldp d4, d5, [sp, #192]\n ldp d6, d7, [sp, #208]\n"
        "ldp d16, d17, [sp, #224]\n ldp d18, d19, [sp, #240]\n ldp d20, d21, [sp, #256]\n ldp d22, d23, [sp, #272]\n"
        "ldp d24, d25, [sp, #288]\n ldp d26, d27, [sp, #304]\n ldp d28, d29, [sp, #320]\n ldp d30, d31, [sp, #336]\n"
        "ldp x29, x30, [sp], #352\n ret\n");

#else
// The x64 emitter keeps all live values in the frame at a check.
static void stop_here(void) { tw_stop_here(); }
#endif

// ── The list ──────────────────────────────────────────────────────────────────────────────

// Clang refuses it here if a function has other types than the code believes, or is called in another way.
#define TW_SAME_FUNCTION(name, convention, result, parameters) \
  _Static_assert(__builtin_types_compatible_p(__typeof__(&name), result (convention *)parameters), "the compiler calls " #name " in another way");
#define TW_SAME_OUTSIDE(name, convention, result, parameters, ...) TW_SAME_FUNCTION(name, convention, result, parameters)
#define TW_SAME_VARIABLE(name) _Static_assert(sizeof name == 8, "the compiler reads 8 bytes of " #name);
// A program that tests the code can have functions of its own behind these.
#ifndef TW_FOR_TESTS
#define TW_FOR_TESTS(FUNCTION, OUTSIDE, VARIABLE)
#endif
TW_AGREED(TW_SAME_FUNCTION, TW_SAME_OUTSIDE, TW_SAME_VARIABLE)
TW_FOR_TESTS(TW_SAME_FUNCTION, TW_SAME_OUTSIDE, TW_SAME_VARIABLE)

// ── Programs from memory ──────────────────────────────────────────────────────────────────

// What src/compiler/codegen/native/image.tw writes: this head, then the parts that it names, each one at a multiple of 8 bytes and in the order in
// which the checks below have them.
#define TW_FIELD_OF_IMAGE(name) uint64_t name;
struct tw_image {
  char agreed[sizeof TW_FINGERPRINT - 1];
  TW_HEAD_OF_IMAGE(TW_FIELD_OF_IMAGE)
};
struct tw_type_of_image {
  TW_TYPE_OF_IMAGE(TW_FIELD_OF_IMAGE)
};
#define TW_PART_OF_IMAGE(image, T, part) ((const T *)((const char *)(image) + (image)->part##_at))
#define TW_COUNT_IN_IMAGE(image, T, part) ((image)->part##_size / sizeof(T))

// As image.tw has them.
enum { TW_ARM64 = 1, TW_X64 = 2, TW_MACOS = 1, TW_LINUX = 2 };
#ifdef __aarch64__
#define TW_THIS_CPU TW_ARM64
#else
#define TW_THIS_CPU TW_X64
#endif
#ifdef __APPLE__
#define TW_THIS_SYSTEM TW_MACOS
#else
#define TW_THIS_SYSTEM TW_LINUX
#endif

// Variables are on pages of their own, whatever the size of a page is.
#define TW_PAGE_OF_IMAGE 0x10000
#define TW_NOWHERE UINT64_MAX

// Whether `size` bytes at `at` are between `from` and `end`.
static bool tw_is_within(uint64_t at, uint64_t size, uint64_t from, uint64_t end) { return at >= from && at <= end && size <= end - at; }

// The address of everything that the code can use, by its number in an image.
#define TW_ADDRESS_OF_FUNCTION(name, ...) (void *)name,
#define TW_ADDRESS_OF_VARIABLE(name) (void *)&name,
static void *const tw_addresses_of_runtime[] = {TW_AGREED(TW_ADDRESS_OF_FUNCTION, TW_ADDRESS_OF_FUNCTION, TW_ADDRESS_OF_VARIABLE)
                                                    TW_FOR_TESTS(TW_ADDRESS_OF_FUNCTION, TW_ADDRESS_OF_FUNCTION, TW_ADDRESS_OF_VARIABLE)};

// The same for a program with tests, which splits before it reaches outside for the first time. Code from the C backend does it with TW_OUTSIDE_CALL. Here the
// code is the same for all programs, and only calls something else.
#define TW_NOTHING(...)
#define TW_SPLITS_FIRST(name, convention, result, types, parameters, arguments) \
  static result tw_first_split_##name parameters { \
    tw_reaches_outside(#name); \
    return name arguments; \
  }
TW_AGREED(TW_NOTHING, TW_SPLITS_FIRST, TW_NOTHING)
#define TW_ADDRESS_FOR_TESTS(name, ...) (void *)tw_first_split_##name,
static void *const tw_addresses_for_tests[] = {TW_AGREED(TW_ADDRESS_OF_FUNCTION, TW_ADDRESS_FOR_TESTS, TW_ADDRESS_OF_VARIABLE)
                                                   TW_FOR_TESTS(TW_ADDRESS_OF_FUNCTION, TW_ADDRESS_OF_FUNCTION, TW_ADDRESS_OF_VARIABLE)};

static const char *tw_problem_of_types(const struct tw_image *p) {
  const struct tw_type_of_image *types = TW_PART_OF_IMAGE(p, struct tw_type_of_image, types);
  const uint64_t *references = TW_PART_OF_IMAGE(p, uint64_t, references);
  uint64_t count = TW_COUNT_IN_IMAGE(p, struct tw_type_of_image, types), reference_count = TW_COUNT_IN_IMAGE(p, uint64_t, references);
  // An id has 24 bits in the header of an object.
  if (p->type_count < TW_FIRST_OF_PROGRAM || p->type_count > 1 << 24) return "the number of types";
  if (count && (!p->names_size || TW_PART_OF_IMAGE(p, char, names)[p->names_size - 1])) return "the names of types";
  uint64_t next = TW_FIRST_OF_PROGRAM, next_reference = 0;
  for (uint64_t i = 0; i < count; i++) {
    const struct tw_type_of_image *t = &types[i];
    if (t->id < next || t->id >= p->type_count) return "the id of a type";
    next = t->id + 1;
    if (t->name >= p->names_size) return "the name of a type";
    if (t->element) {
      if (t->size != sizeof(struct tw_object)) return "the size of an array";
      if (t->element != 1 && t->element != 4 && t->element != 8) return "the size of an element";
      if (t->references > 1 || (t->references && t->element != sizeof(tw_ref))) return "the references of an array";
      continue;
    }
    if (t->size < sizeof(struct tw_object) || t->size % 8 || t->size > 1 << 20) return "the size of a record";
    // Those of the next record come next, so that there is room for all of them.
    if (t->first != next_reference || !tw_is_within(t->first, t->references, 0, reference_count)) return "the references of a record";
    next_reference += t->references;
    for (uint64_t j = t->first; j < t->first + t->references; j++) {
      if (references[j] % 8 || !tw_is_within(references[j], sizeof(tw_ref), sizeof(struct tw_object), t->size)) return "where a reference is";
    }
  }
  return 0;
}

// What is wrong with an image of `size` bytes, or 0. Nothing behind its end is read, and everything that the runtime later takes from it is checked here.
// Only that the instructions are right, and what the tables for stack traces say, is not.
static const char *tw_problem_of_image(const struct tw_image *p, uint64_t size) {
  if (size < sizeof *p) return "its length";
  if (memcmp(p->agreed, TW_FINGERPRINT, sizeof p->agreed)) return "what it was made for";
  if (p->cpu != TW_THIS_CPU || p->system != TW_THIS_SYSTEM) return "its processor or system";
  // All distances are below 4 GB, so that no sum runs over. The file can have a few bytes more.
  if (p->length > size || p->length > UINT32_MAX || p->length < sizeof *p) return "its length";
  uint64_t behind = sizeof *p;
#define TW_CHECK_PART(part, unit)                                                                \
  if (p->part##_at % 8 || p->part##_size % (unit) || !tw_is_within(p->part##_at, p->part##_size, behind, p->length)) return "the place of its " #part; \
  behind = p->part##_at + p->part##_size;
  TW_CHECK_PART(types, sizeof(struct tw_type_of_image))
  TW_CHECK_PART(references, 8)
  TW_CHECK_PART(names, 1)
  TW_CHECK_PART(globals, 8)
  TW_CHECK_PART(calls, 8)
  TW_CHECK_PART(runtime, 8)
  TW_CHECK_PART(code, 1)
  const char *problem = tw_problem_of_types(p);
  if (problem) return problem;

  uint64_t end = p->variables + p->variables_size;
  if (p->variables % TW_PAGE_OF_IMAGE || p->variables < p->code_size || p->variables > UINT32_MAX || p->variables_size > UINT32_MAX) return "the place of its variables";
  if (p->addresses % 8 || p->addresses < p->variables || p->addresses > end || end - p->addresses != p->runtime_size) return "the place of its addresses";
  const uint64_t *runtime = TW_PART_OF_IMAGE(p, uint64_t, runtime), *globals = TW_PART_OF_IMAGE(p, uint64_t, globals), *calls = TW_PART_OF_IMAGE(p, uint64_t, calls);
  for (uint64_t i = 0; i < p->runtime_size / 8; i++) {
    if (runtime[i] >= sizeof tw_addresses_of_runtime / sizeof *tw_addresses_of_runtime) return "the number of a function";
  }
  for (uint64_t i = 0; i < p->globals_size / 8; i++) {
    if (globals[i] % 8 || !tw_is_within(globals[i], sizeof(tw_ref), p->variables, p->addresses)) return "the place of a global";
  }
  // A table begins with its size.
  for (uint64_t i = 0; i < p->calls_size / 8; i++) {
    uint32_t bytes;
    if (!tw_is_within(calls[i], sizeof bytes, 0, p->code_size)) return "the place of a table of calls";
    memcpy(&bytes, TW_PART_OF_IMAGE(p, char, code) + calls[i], sizeof bytes);
    if (!tw_is_within(calls[i], bytes, 0, p->code_size)) return "the size of a table of calls";
  }
  if (!tw_is_within(p->positions, p->positions_size, 0, p->code_size)) return "the place of its positions";
  if (p->start % 4 || !tw_is_within(p->start, 4, 0, p->code_size)) return "where it starts";
  if (p->runs_task != TW_NOWHERE && (p->runs_task % 4 || !tw_is_within(p->runs_task, 4, 0, p->code_size))) return "how its tasks run";
  if (p->first_pages > p->most_pages || p->most_pages > 1 << 16) return "its linear memory";
  if (p->kind > TW_HAS_TEST_BLOCKS || p->test_blocks > INT32_MAX || (p->kind == TW_HAS_TEST_BLOCKS) != (p->test_blocks > 0)) return "its tests";
  return 0;
}

struct tw_loaded {
  struct tw_program program;
  char *code;
  size_t code_size;
  // What `program` leads to, and nothing else does.
  const unsigned char **call_tables;
  char *names;
  // So much as was asked for, in memory for code on pages of its own behind the variables.
  char *room;
};

_Noreturn static void tw_refuse_image(const char *what) {
  tw_say("error: internal: the program cannot run from memory: %s\n", what);
  exit(1);
}

static void tw_add_type_of_runtime(struct tw_type *types, const char **names, uint32_t id, struct tw_type type, const uint32_t *references, uint32_t *free, const char *name) {
  if (!type.element) {
    type.offsets = (uint32_t)((char *)free - (char *)types);
    for (uint32_t i = 0; i < type.references; i++) free[i] = references[i];
  }
  types[id] = type, names[id] = name;
}

// The tables that the runtime wants: with addresses in place of distances, and with its own types. They stay until the program ends.
static void tw_tables_of_image(const struct tw_image *p, struct tw_loaded *to) {
  size_t count = p->type_count, more = TW_COUNT_IN_IMAGE(p, uint64_t, references), globals = p->globals_size / 8, calls = p->calls_size / 8;
#define TW_ADD_REFERENCES(id, T, ...) +sizeof((uint32_t[]){__VA_ARGS__}) / sizeof(uint32_t)
#define TW_ADD_NO_REFERENCES(id, T)
  more += 0 TW_TYPES_OF_RUNTIME(TW_ADD_REFERENCES, TW_ADD_NO_REFERENCES);
  struct tw_type *types = calloc(1, count * sizeof *types + more * sizeof(uint32_t));
  const char **type_names = calloc(count, sizeof *type_names);
  char *names = malloc(p->names_size + 1);
  tw_ref **global_places = calloc(globals + 1, sizeof *global_places);
  const unsigned char **call_tables = calloc(calls + 1, sizeof *call_tables);
  if (!types || !type_names || !names || !global_places || !call_tables) tw_refuse_image("the system has no more memory");

  uint32_t *offsets = (uint32_t *)(types + count);
  type_names[TW_NO_TYPE] = "nothing";
#define TW_ADD_RECORD(id, T, ...)                                                                \
  {                                                                                              \
    const uint32_t references[] = {__VA_ARGS__};                                                 \
    uint32_t n = sizeof references / sizeof *references;                                         \
    tw_add_type_of_runtime(types, type_names, id, (struct tw_type){.size = sizeof(struct T), .references = n}, references, offsets, #T); \
    offsets += n;                                                                                \
  }
#define TW_ADD_ARRAY(id, T)                                                                      \
  tw_add_type_of_runtime(types, type_names, id,                                                  \
                         (struct tw_type){.size = sizeof(struct T), .element = sizeof(((struct T *)0)->at[0]), \
                                          .references = _Generic(((struct T *)0)->at[0], tw_ref: 1, default: 0)}, 0, 0, #T);
  TW_TYPES_OF_RUNTIME(TW_ADD_RECORD, TW_ADD_ARRAY)

  memcpy(names, TW_PART_OF_IMAGE(p, char, names), p->names_size);
  const struct tw_type_of_image *t = TW_PART_OF_IMAGE(p, struct tw_type_of_image, types);
  const uint64_t *references = TW_PART_OF_IMAGE(p, uint64_t, references);
  for (size_t i = 0; i < p->types_size / sizeof *t; i++) {
    types[t[i].id] = (struct tw_type){.size = (uint32_t)t[i].size, .element = (uint32_t)t[i].element, .references = (uint32_t)t[i].references};
    type_names[t[i].id] = names + t[i].name;
    if (t[i].element) continue;
    types[t[i].id].offsets = (uint32_t)((char *)offsets - (char *)types);
    for (uint64_t j = 0; j < t[i].references; j++) *offsets++ = (uint32_t)references[t[i].first + j];
  }
  for (size_t i = 0; i < globals; i++) global_places[i] = (tw_ref *)(to->code + TW_PART_OF_IMAGE(p, uint64_t, globals)[i]);
  for (size_t i = 0; i < calls; i++) call_tables[i] = (const unsigned char *)to->code + TW_PART_OF_IMAGE(p, uint64_t, calls)[i];
  to->call_tables = call_tables, to->names = names;
  to->program = (struct tw_program){
      .run = (void (*)(void))(void *)(to->code + p->start),
      .run_task = p->runs_task == TW_NOWHERE ? 0 : (tw_ref (*)(tw_ref))(void *)(to->code + p->runs_task),
      .first_pages = (uint32_t)p->first_pages,
      .most_pages = (uint32_t)p->most_pages,
      .start = (enum tw_start)p->kind,
      .test_blocks = (int64_t)p->test_blocks,
      .type_names = type_names,
      .types = types,
      .type_count = (uint32_t)count,
      .global_count = (uint32_t)globals,
      .globals = global_places,
      // Without positions nobody could read them.
      .call_tables = p->positions_size ? call_tables : 0,
      .positions = to->code + p->positions,
      .positions_size = p->positions_size,
  };
}

#if TW_RUNS_IMAGES
#ifdef __APPLE__
#include <libkern/OSCacheControl.h>
#include <pthread.h>
#include <sys/mman.h>

// Whether a thread may run code or write it is in a register, and `fork` does not give the child what is there now, but what the system kept when it last
// took the processor from the thread. That can be from a time when the code was open, and then the child dies at its first step in the code. So every
// child closes it again, before `fork` returns there.
static void tw_close_code(void) { pthread_jit_write_protect_np(1); }

static void tw_open_code(void) {
  static bool children_close;
  if (!children_close && pthread_atfork(0, 0, tw_close_code)) tw_refuse_image("the system cannot prepare child processes for it");
  children_close = true;
  pthread_jit_write_protect_np(0);
}

#else
#include <sys/mman.h>
#endif

// Puts an image without a problem into memory. The code can be written until `tw_seal_code`, and nothing of it runs before. No other thread may be there.
static void tw_load_image(const struct tw_image *p, size_t room, struct tw_loaded *to) {
  size_t end = (p->variables + p->variables_size + TW_PAGE_OF_IMAGE - 1) / TW_PAGE_OF_IMAGE * TW_PAGE_OF_IMAGE;
#ifdef __APPLE__
  char *code = mmap(0, end + room, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANON | MAP_JIT, -1, 0);
#else
  char *code = mmap(0, end + room, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
#endif
  if (code == MAP_FAILED) tw_refuse_image("the system gives no memory for code");
#ifdef __APPLE__
  // Who runs memory for code cannot write it, so the variables get ordinary memory.
  if (end > p->variables && mmap(code + p->variables, end - p->variables, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_FIXED, -1, 0) == MAP_FAILED) {
    tw_refuse_image("the system gives no memory for variables");
  }
  tw_open_code();
#endif
  memcpy(code, TW_PART_OF_IMAGE(p, char, code), p->code_size);
  void **addresses = (void **)(code + p->addresses);
  const uint64_t *numbers = TW_PART_OF_IMAGE(p, uint64_t, runtime);
  void *const *of_runtime = p->kind == TW_IS_NO_TEST ? tw_addresses_of_runtime : tw_addresses_for_tests;
  for (uint64_t i = 0; i < p->runtime_size / 8; i++) addresses[i] = of_runtime[numbers[i]];
  to->code = code, to->code_size = p->code_size, to->room = code + end;
  tw_tables_of_image(p, to);
}

static void tw_seal_code(const struct tw_loaded *loaded) {
#ifdef __APPLE__
  tw_close_code();
  sys_icache_invalidate(loaded->code, loaded->code_size);
#else
  // Variables start on a separate page and stay writable. Flush instructions written through the data cache on arm64.
  __builtin___clear_cache(loaded->code, (char *)loaded->code + loaded->code_size);
  if (mprotect(loaded->code, loaded->code_size, PROT_READ | PROT_EXEC)) tw_refuse_image("the system cannot make the code executable");
#endif
}
#endif

TW_KEEP_CALLS_APART_END
