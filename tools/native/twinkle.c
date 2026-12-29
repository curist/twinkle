// The part of the runtime that is the same for all programs: memory, stack, start and end.
#include "twinkle.h"

#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <sys/mman.h>
#include <sys/sysctl.h>
#include <time.h>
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

char *tw_next;
char *tw_limit;
char *tw_memory;
uint64_t tw_memory_size;
int tw_argc;
char **tw_argv;
uint64_t tw_start_time;
char *tw_open_file;
size_t tw_open_size;
bool tw_input_ended;
static uint64_t most_memory;
static char *heap;
static char *stack;
static void (*program)(void);
#ifdef TW_COUNT
uint64_t tw_allocations;
uint64_t tw_allocated;
#endif

_Noreturn void tw_exit(int code) {
  fflush(stdout);
#ifdef TW_COUNT
  fprintf(stderr, "allocations: %llu, bytes: %llu\n", tw_allocations, tw_allocated);
#endif
  fflush(stderr);
  _exit(code & 255);
}

_Noreturn void tw_trap(const char *message) {
  fflush(stdout);
  fprintf(stderr, "error: %s\n", message);
#ifdef TW_DEBUG_ABORT
  abort();
#endif
  tw_exit(1);
}

_Noreturn void tw_out_of_memory(void) {
  tw_trap("out of memory (this program never frees any)");
}

#ifdef TW_DEBUG
void tw_check_object(tw_ref r, uint32_t first, uint32_t last) {
  if (r && !tw_is_i31(r) && !((uintptr_t)r & 7) && TW_TYPE(r) < tw_type_count && tw_in(r, first, last)
      && !(r->header >> 24 & 255)) return;
  fflush(stdout);
  if (!r || (uintptr_t)r & 7) {
    fprintf(stderr, "bad reference %p in place of a %s\n", (void *)r, tw_type_names[first]);
  } else {
    fprintf(stderr, "object with header %llx in place of a %s\n", r->header, tw_type_names[first]);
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

static char *reserve(size_t size) {
  void *p = mmap(0, size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
  return p == MAP_FAILED ? 0 : p;
}

int64_t twinkle_raw__reserve(int64_t n) {
  char *at = reserve((size_t)n);
  if (!at) tw_trap("no address space for the collector");
  return (int64_t)at;
}

_Noreturn void twinkle_raw__stop(int64_t reason) {
  fflush(stdout);
  fprintf(stderr, "error: the collector stopped, reason %lld\n", reason);
  tw_exit(1);
}

// The stack has a page below it that cannot be touched.
static void on_fault(int signal, siginfo_t *info, void *context) {
  char *at = info->si_addr;
  // Nothing here may allocate or take a lock that the program can hold.
  static const char overflow[] = "error: stack overflow\n";
  static const char other[] = "error: the program touched memory that it does not have\n";
  if (at >= stack - (1 << 16) && at < stack + (1 << 16)) {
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
  pthread_t self = pthread_self();
  stack = (char *)pthread_get_stackaddr_np(self) - pthread_get_stacksize_np(self);
  sigaltstack(&(stack_t){.ss_sp = reserve(ALTERNATE_STACK_SIZE), .ss_size = ALTERNATE_STACK_SIZE}, 0);
  struct sigaction action = {.sa_sigaction = on_fault, .sa_flags = SA_SIGINFO | SA_ONSTACK};
  sigaction(SIGSEGV, &action, 0);
  sigaction(SIGBUS, &action, 0);
#endif
  program();
  tw_exit(0);
}

// The memory of the machine: more would only be moved to disk and back.
static size_t heap_size(void) {
  char *limit = getenv("TW_HEAP_MB");
  if (limit) return (size_t)atoll(limit) << 20;
  uint64_t size = 0;
  size_t length = sizeof size;
  if (sysctlbyname("hw.memsize", &size, &length, 0, 0) || !size) size = (uint64_t)8 << 30;
  return size;
}

int tw_main(int argc, char **argv, uint32_t memory_pages, uint32_t most_pages, void (*run_program)(void)) {
  tw_argc = argc;
  tw_argv = argv;
  tw_start_time = clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
  program = run_program;
  setvbuf(stdout, 0, _IOFBF, 1 << 16);
#ifndef TW_ALLOC_MALLOC
  size_t size = heap_size();
  heap = reserve(size);
  if (!heap) tw_trap("no address space for objects");
  tw_next = heap;
  tw_limit = heap + size;
  // To measure without the time that the system takes for pages that are touched first.
  char *touch = getenv("TW_TOUCH_MB");
  if (touch) memset(heap, 1, (size_t)atoll(touch) << 20);
#endif
  if (most_pages) {
    tw_memory = reserve((size_t)1 << 32);
    if (!tw_memory) tw_trap("no address space for the linear memory");
    most_memory = most_pages;
    tw_memory_size = (uint64_t)memory_pages << 16;
  }
  pthread_attr_t attributes;
  pthread_t thread;
  pthread_attr_init(&attributes);
  if (pthread_attr_setstacksize(&attributes, STACK_SIZE)
      || pthread_create(&thread, &attributes, run, 0)) tw_trap("no address space for the stack");
  pthread_join(thread, 0);
  return 0;
}
