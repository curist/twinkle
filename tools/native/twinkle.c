// The part of the runtime that is the same for all programs: stack, linear memory, errors, start and
// end. The memory for objects is in twinkle_heap.c.
#include "twinkle.h"

#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <sys/mman.h>
#include <sys/random.h>
#include <unistd.h>

#if defined(__has_feature)
#if __has_feature(address_sanitizer)
#define TW_ASAN
#endif
#endif

// Address space costs nothing until it is touched. V8 gives a program 128 MB, and frames are
// larger without optimization.
#define STACK_SIZE ((size_t)1 << 30)
#define ALTERNATE_STACK_SIZE ((size_t)64 << 10)
// Memory below the stack that cannot be touched. It is larger than any frame, so that no function steps
// over it, and a multiple of the page size of every system.
#define GUARD_SIZE ((size_t)16 << 20)

char *tw_memory;
uint64_t tw_memory_size;
int tw_argc;
char **tw_argv;
uint64_t tw_start_time;
char *tw_open_file;
size_t tw_open_size;
bool tw_input_ended;
static uint64_t most_memory;
static char *stack;
char *tw_stack_end;
static void (*program)(void);
#ifdef TW_COUNT
uint64_t tw_allocations;
uint64_t tw_allocated;
#endif

_Noreturn void tw_exit(int code) {
  fflush(stdout);
#ifdef TW_COUNT
  fprintf(stderr, "allocations: %" PRIu64 ", bytes: %" PRIu64 "\n", tw_allocations, tw_allocated);
#endif
  tw_end_heap();
  fflush(stderr);
  _exit(code & 255);
}

_Noreturn void tw_trap(const char *message) { tw_fail(message, strlen(message)); }

_Noreturn void tw_fail(const char *message, size_t length) {
  fflush(stdout);
  fputs("error: ", stderr);
  fwrite(message, 1, length, stderr);
  putc('\n', stderr);
#ifdef TW_DEBUG_ABORT
  abort();
#endif
  tw_exit(1);
}

#ifdef TW_DEBUG
void tw_check_object(tw_ref r, uint32_t first, uint32_t last) {
  if (r && !tw_is_i31(r) && !((uintptr_t)r & 7) && TW_TYPE(r) < tw_type_count && tw_in(r, first, last)
      && !(r->header >> 24 & 255)) return;
  fflush(stdout);
  if (!r || (uintptr_t)r & 7) {
    fprintf(stderr, "bad reference %p in place of a %s\n", (void *)r, tw_type_names[first]);
  } else {
    fprintf(stderr, "object with header %" PRIx64 " in place of a %s\n", r->header, tw_type_names[first]);
  }
  abort();
}
#endif

int32_t tw_memory_grow(int32_t pages) {
  uint64_t before = tw_memory_size >> 16;
  if (before + (uint32_t)pages > most_memory) return -1;
  tw_memory_size += (uint64_t)(uint32_t)pages << 16;
  return (int32_t)before;
}

void tw_random_bytes(void *to, size_t size) {
  // From the system in larger pieces, because each call of it takes long.
  static char ready[256];
  static size_t left;
  if (size > sizeof ready) tw_trap("internal: too many random bytes at once");
  if (left < size) {
    if (getentropy(ready, sizeof ready)) tw_trap("the system has no random numbers");
    left = sizeof ready;
  }
  left -= size;
  memcpy(to, ready + left, size);
  memset(ready + left, 0, size);
}

char *tw_reserve(size_t size) {
  void *p = mmap(0, size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
  return p == MAP_FAILED ? 0 : p;
}

int64_t twinkle_raw__reserve(int64_t n) {
  char *at = tw_reserve((size_t)n);
  if (!at) tw_trap("no address space for the collector (a smaller TW_HEAP_MB needs less)");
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
    tw_trap("the system does not take memory back");
  }
}

_Noreturn void twinkle_raw__stop(int64_t reason) {
  // See the end of boot/collector/heap.tw.
  if (reason == 1) tw_out_of_memory();
  if (reason == 2) tw_trap("internal: the collector found something that is no object");
  if (reason == 3) tw_trap("no place for a large object between the others, although there is memory (TW_HEAP_MB sets another limit)");
  fflush(stdout);
  fprintf(stderr, "error: the collector stopped, reason %" PRId64 "\n", reason);
  tw_exit(1);
}

static void on_fault(int signal, siginfo_t *info, void *context) {
  char *at = info->si_addr;
  // Nothing here may allocate or take a lock that the program can hold.
  static const char overflow[] = "error: stack overflow\n";
  static const char other[] = "error: the program touched memory that it does not have\n";
  if (at >= stack - GUARD_SIZE && at < stack) {
    fflush(stdout);
    write(2, overflow, sizeof overflow - 1);
    _exit(1);
  }
  write(2, other, sizeof other - 1);
  // Runs into the same fault again, now without this handler.
  sigaction(signal, &(struct sigaction){.sa_handler = SIG_DFL}, 0);
}

static void *run(void *_) {
#ifndef TW_ASAN
  sigaltstack(&(stack_t){.ss_sp = tw_reserve(ALTERNATE_STACK_SIZE), .ss_size = ALTERNATE_STACK_SIZE}, 0);
  struct sigaction action = {.sa_sigaction = on_fault, .sa_flags = SA_SIGINFO | SA_ONSTACK};
  sigaction(SIGSEGV, &action, 0);
  sigaction(SIGBUS, &action, 0);
#endif
  program();
  tw_exit(0);
}

int tw_main(int argc, char **argv, uint32_t memory_pages, uint32_t most_pages, void (*run_program)(void)) {
  tw_argc = argc;
  tw_argv = argv;
  tw_start_time = tw_nanoseconds();
  program = run_program;
  // Not every system makes a buffer of the size that it is asked for.
  static char output[1 << 16];
  setvbuf(stdout, output, _IOFBF, sizeof output);
  tw_start_heap();
  if (most_pages) {
    tw_memory = tw_reserve((size_t)1 << 32);
    if (!tw_memory) tw_trap("no address space for the linear memory");
    most_memory = most_pages;
    tw_memory_size = (uint64_t)memory_pages << 16;
  }
  pthread_attr_t attributes;
  pthread_t thread;
  pthread_attr_init(&attributes);
  // The stack is our own memory, so that its place is known on every system.
  stack = tw_reserve(GUARD_SIZE + STACK_SIZE);
  if (!stack) tw_trap("no address space for the stack");
  if (mprotect(stack, GUARD_SIZE, PROT_NONE)) tw_trap("the system does not protect the end of the stack");
  stack += GUARD_SIZE;
  tw_stack_end = stack + STACK_SIZE;
  if (pthread_attr_setstack(&attributes, stack, STACK_SIZE)
      || pthread_create(&thread, &attributes, run, 0)) tw_trap("the system gives the program no thread");
  pthread_join(thread, 0);
  return 0;
}
