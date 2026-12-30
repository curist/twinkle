// Where the stacks of tasks are and what is at their end, for task_check.py: a task finds its own `tw_state` from
// its stack pointer, keeps what is in it while others run, and the room for objects goes from one to
// the next. Ends with the first thing that is wrong, or prints `end`.
#define _GNU_SOURCE // for MADV_HUGEPAGE
#include "../twinkle.h"
#include <sys/mman.h>
#include <unistd.h>

#define TASKS 40

// At once, because hardly anything works any more with some of these.
static _Noreturn void wrong(const char *what) {
  fprintf(stderr, "error: %s\n", what);
  _exit(1);
}

static int pipe_ends[2];
// The system looks at the byte, and says so if nobody may read it.
static bool can_be_read(const char *at) {
  char byte;
  return write(pipe_ends[1], at, 1) == 1 && read(pipe_ends[0], &byte, 1) == 1;
}

static uintptr_t places[TASKS + 1];
static int started;
static char *room;

static void look_at_place(void) {
  char *end = (char *)(TW_STATE + 1), here;
  uintptr_t range = (uintptr_t)end & -TW_SPAN;
  if ((uintptr_t)&here < range || &here >= end || (uintptr_t)TW_STATE % 16) wrong("the state is not at the end of the stack");
  if (can_be_read(end)) wrong("there is memory behind the stack");
  if (!can_be_read(end - 1) || !can_be_read(end - TW_STACK_SIZE)) wrong("a part of the stack is missing");
  if (can_be_read(end - TW_STACK_SIZE - 1) || can_be_read((char *)range)) wrong("there is no guard before the stack");
  // Two large pages of Linux meet in the middle of the last one of these.
  if ((uintptr_t)end % (2 << 20) != 1 << 20) wrong("a large page can be at the end of the stack");
  places[started++] = range;
}

static __attribute__((noinline)) void use_much(void) {
  volatile char much[600000];
  for (int i = sizeof much - 1; i >= 0; i -= 4096) much[i] = 1;
}

// New objects may only go where nobody has made one yet, whoever did it last.
static void make_object(void) {
  char *at = (char *)tw_allocate(24, 0);
  if (at < room) wrong("two tasks have the same room for objects");
  room = at + 24;
}

static __attribute__((noinline)) uint64_t deep(int n) {
  volatile uint64_t in_frame = (uint64_t)n;
  if (!n) tw_yield();
  uint64_t below = n ? deep(n - 1) : (uint64_t)(uintptr_t)TW_STATE;
  return in_frame == (uint64_t)n ? below : 0;
}

static tw_ref work(tw_ref unused) {
  int me = started;
  look_at_place();
  struct tw_state *mine = TW_STATE;
  mine->was_replace = me, mine->dict_order_index = 2 * me, mine->dict_removed_index = 3 * me, mine->open_size = 4 * (size_t)me;
  for (int round = 0; round < 20; round++) {
    make_object();
    if (deep(me * 10 + round) != (uint64_t)(uintptr_t)mine) wrong("the state depends on the depth of the calls");
    if (mine->was_replace != me || mine->dict_order_index != 2 * me || mine->dict_removed_index != 3 * me
        || mine->open_size != 4 * (size_t)me) wrong("another task changed the state");
    char random[100] = {0}, none[100] = {0};
    tw_random_bytes(random, sizeof random);
    if (!memcmp(random, none, sizeof random)) wrong("no random bytes");
  }
  use_much();
  return 0;
}

static int compare(const void *a, const void *b) {
  uintptr_t x = *(const uintptr_t *)a, y = *(const uintptr_t *)b;
  return (x > y) - (x < y);
}

static void large_pages(void) {
#ifdef MADV_HUGEPAGE
  // Even if the system may use them here, a call that needs little gets little.
  char *end = (char *)(TW_STATE + 1), *from = end - (1 << 20);
  madvise(end - TW_STACK_SIZE, TW_STACK_SIZE, MADV_HUGEPAGE);
  int64_t page = sysconf(_SC_PAGESIZE), count = 0;
  *(volatile char *)(end - 300000) = 1;
  for (char *at = from; at < end; at += page) {
    unsigned char in_memory = 0;
    mincore(at, (size_t)page, &in_memory);
    count += in_memory & 1;
  }
  if (count * page > 400000) wrong("a small part of the stack takes a large page");
#endif
}

static void program(void) {
  if (pipe(pipe_ends)) wrong("no pipe");
  look_at_place();
  large_pages();
  tw_ref tasks[TASKS];
  for (int i = 0; i < TASKS; i++) tasks[i] = tw_task_create(0);
  for (int i = 0; i < TASKS; i++) tw_task_await(tasks[i]);
  make_object();
  qsort(places, started, sizeof *places, compare);
  int next = 0;
  for (int i = 1; i < started; i++) {
    if (places[i] == places[i - 1]) wrong("two tasks have the same stack");
    next += places[i] - places[i - 1] == TW_SPAN;
  }
  // The system may have used some addresses in between already.
  if (next < TASKS - 10) wrong("the stacks do not lie next to each other");
  puts("end");
}

int main(int argc, char **argv) { tw_main(argc, argv, 0, 0, program, work); }
