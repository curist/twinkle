// The part of the runtime that is the same for all programs: linear memory, errors, start and end. The
// memory for objects is in twinkle_heap.c, and twinkle_scheduler.h says where stacks and tasks are.
#include "twinkle_threads.h"
#include "twinkle_tests.h"

#include <sys/mman.h>
#include <sys/random.h>
#include <unistd.h>

char *tw_memory;
uint64_t tw_memory_size;
int tw_argc;
char **tw_argv;
uint64_t tw_start_time;
bool tw_input_ended;
static uint64_t most_memory;
#ifdef TW_COUNT
uint64_t tw_allocations;
uint64_t tw_allocated;
#endif

#ifdef TW_CHECK_ENDS
#include "twinkle_end_check.h"
#else
#define tw_meet_at_end() ((void)0)
#define tw_check_first(is_first) ((void)0)
#endif

struct tw_thread *tw_ends;

#ifdef TW_CHECK_STOPS
void tw_check_ends(void) {
  if (!tw_ends_program(TW_STATE->room.thread)) tw_wrong("another thread ends the program already");
}
#endif

void tw_only_one_ends(void) {
  struct tw_thread *me = TW_STATE->room.thread, *nobody = 0;
  if (tw_ends_program(me)) return;
  tw_meet_at_end();
  if (__atomic_compare_exchange_n(&tw_ends, &nobody, me, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
    tw_check_first(true);
    // It may have any lock, and there are no collections and no turns any more. So its calls are ordinary ones from now on (twinkle_on_thread.h).
    me->loop = 0;
    tw_keep_output();
    return;
  }
  tw_check_first(false);
  // The program is about to end. This thread may have locks that others wait for. The one that ends it only needs the one of the output.
  tw_give_output();
#ifdef TW_CHECK_STOPS
  if (me->has_output) tw_wrong("a thread that never goes on has the lock of the output");
#endif
  for (;;) pause();
}

#if defined(__has_feature)
#if __has_feature(address_sanitizer)
// What clang's sanitizer has to know on Linux, where it checks more than on macOS. A program ends with objects still in use, which
// is no leak. And the message of an error can be in a function that never returns: its stack stays until the message is
// printed, but the sanitizer would use its variables again before that. ASAN_OPTIONS can change both.
const char *__asan_default_options(void);
__attribute__((used, visibility("default"))) const char *__asan_default_options(void) {
  return "detect_leaks=0:detect_stack_use_after_return=0";
}
#endif
#endif

_Noreturn void tw_exit(int code) {
  tw_reaches_outside("the end");
  tw_only_one_ends();
  tw_check_ends();
  tw_flush_output();
#ifdef TW_COUNT
  tw_say("allocations: %" PRIu64 ", bytes: %" PRIu64 "\n", tw_allocations, tw_allocated);
#endif
  tw_end_heap();
  tw_end_tasks();
  fflush(stderr);
  _exit(code & 255);
}

// ── Errors ────────────────────────────────────────────────────────────────────────────────

_Noreturn void tw_trap_null(void) { tw_trap("dereferencing a null pointer"); }
_Noreturn void tw_trap_bounds(void) { tw_trap("array element access out of bounds"); }
_Noreturn void tw_trap_cast(void) { tw_trap("illegal cast"); }
_Noreturn void tw_trap_data(void) { tw_trap("data segment out of bounds"); }

_Noreturn void tw_die(const char *message) { tw_die_with(message, strlen(message)); }

_Noreturn void tw_die_with(const char *message, size_t length) {
  struct tw_trace trace;
  tw_trace_calls(&trace, __builtin_frame_address(0), TW_STATE);
  tw_trace_task_of_call(&trace);
  tw_end_with(message, length, &trace);
}

#ifdef TW_DEBUG
void tw_check_object(tw_ref r, uint32_t first, uint32_t last) {
  if (r && !tw_is_i31(r) && !((uintptr_t)r & 7) && TW_TYPE(r) < tw_program.type_count && tw_in(r, first, last)
      && !(r->header >> 24 & 255)) return;
  tw_flush_output();
  if (!r || (uintptr_t)r & 7) {
    tw_say("bad reference %p in place of a %s\n", (void *)r, tw_program.type_names[first]);
  } else {
    tw_say("object with header %" PRIx64 " in place of a %s\n", r->header, tw_program.type_names[first]);
  }
  abort();
}
#endif

int32_t tw_memory_grow(int32_t pages) {
  uint64_t before = tw_memory_size >> 16;
  if (before + (uint32_t)pages > most_memory) return -1;
  TW_PUBLISH(tw_memory_size, tw_memory_size + ((uint64_t)(uint32_t)pages << 16));
  return (int32_t)before;
}

void tw_random_bytes(void *to, size_t size) {
  // From the system in larger pieces, because each call of it takes long.
  struct tw_thread *me = TW_STATE->room.thread;
  tw_need_room();
  if (size > sizeof me->random) tw_die("internal: too many random bytes at once");
  if (me->random_left < size) {
#ifdef TW_COUNTING
    // Any numbers that are the same each time. The hashes of dicts use them, and with that their trees.
    for (size_t i = 0; i < sizeof me->random; i++) me->random[i] = (char)(i * 167 + 13 + i / 7);
#else
    if (getentropy(me->random, sizeof me->random)) tw_trap("the system has no random numbers");
#endif
    me->random_left = sizeof me->random;
  }
  me->random_left -= (uint32_t)size;
  char *at = me->random + me->random_left;
  memcpy(to, at, size);
  memset(at, 0, size);
}

// When a program crashes, Linux can write its memory for a debugger, and Ubuntu does so unless it is told not to. All that is
// only reserved counts as zeros there, a second or more for each GB, and a program has many. What is mapped anew has to be left
// out anew.
void tw_leave_out_of_dumps(void *at, size_t size) {
#ifdef MADV_DONTDUMP
  madvise(at, size, MADV_DONTDUMP);
#else
  (void)at, (void)size;
#endif
}

char *tw_reserve(size_t size) {
  void *p = mmap(0, size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
  if (p == MAP_FAILED) return 0;
  tw_leave_out_of_dumps(p, size);
  return p;
}

int64_t twinkle_raw__reserve(int64_t n) {
  char *at = tw_reserve((size_t)n);
  if (!at) tw_die("no address space for the collector (a smaller TW_HEAP_MB needs less)");
  return (int64_t)at;
}

// Fresh memory in the same place does the same on every system, while the ways to say that some is not
// needed any more differ. Only whole pages can go back. No system has pages larger than a block of the
// collector but Linux on some machines with arm64, where the rest of a page keeps its memory.
void twinkle_raw__give_back(int64_t at, int64_t size) {
  int64_t page = sysconf(_SC_PAGESIZE), end = at + size;
  int64_t first = (at + page - 1) & -page, last = end & -page;
  if (first >= last) {
    memset((void *)at, 0, (size_t)size);
    return;
  }
  memset((void *)at, 0, (size_t)(first - at));
  memset((void *)last, 0, (size_t)(end - last));
  if (mmap((void *)first, (size_t)(last - first), PROT_READ | PROT_WRITE,
           MAP_PRIVATE | MAP_ANON | MAP_NORESERVE | MAP_FIXED, -1, 0) == MAP_FAILED) {
    tw_die("the system does not take memory back");
  }
  tw_leave_out_of_dumps((void *)first, (size_t)(last - first));
}

_Noreturn void twinkle_raw__stop(int64_t reason) {
  // See the end of boot/collector/heap.tw.
  if (reason == 1) tw_out_of_memory();
  if (reason == 2) tw_die("internal: the collector found something that is no object");
  if (reason == 3) tw_die("no place for a large object between the others, although there is memory (TW_HEAP_MB sets another limit)");
  char message[80];
  snprintf(message, sizeof message, "the collector stopped, reason %" PRId64, reason);
  tw_die(message);
}

// What the collector does in place of boot/compiler/codegen/runtime/int_overflow.tw, which needs the heap. As there, the first two
// get the result and the right operand. Like all that stops the collector they end the program with `tw_die`, which needs none of the locks
// that this thread may have.
#define STOPS_COLLECTOR(name, operator, left)                                                  \
  _Noreturn void tw_collector_##name##_does_not_fit(int64_t a, int64_t b) {                    \
    char message[120];                                                                         \
    snprintf(message, sizeof message, "internal: the collector calculated %" PRId64 " " operator " %" PRId64 ", which does not fit 64 bits", \
             left, b);                                                                         \
    tw_die(message);                                                                           \
  }
STOPS_COLLECTOR(add, "+", TW_SUB64(a, b))
STOPS_COLLECTOR(sub, "-", TW_ADD64(a, b))
STOPS_COLLECTOR(mul, "*", a)

struct tw_program tw_program;

static void prepare(void) {
  tw_start_output();
  tw_start_heap();
  if (tw_program.most_pages) {
    tw_memory = tw_reserve((size_t)1 << 32);
    if (!tw_memory) tw_die("no address space for the linear memory");
    most_memory = tw_program.most_pages;
    tw_memory_size = (uint64_t)tw_program.first_pages << 16;
  }
  tw_program_runs = true;
}

_Noreturn void tw_main(int argc, char **argv, const struct tw_program *program) {
  tw_program = *program;
  tw_argc = argc;
  tw_argv = argv;
  tw_start_time = tw_nanoseconds();
  if (tw_program.start != TW_IS_NO_TEST) tw_begin_as_test();
  tw_run(prepare, tw_program.run, tw_program.run_task);
}
