// For places_check.py, in each file of a program (`-include`), and once more in the middle of twinkle_heap.c (`-DTW_SEARCH`): finds every place
// that holds the address of an object, in a second way. After marking, it goes through all memory of the program that can be written,
// and names each word that is the address of an object which is alive, unless
//
// - the collector knows the place (`each_place`), and would change it if the object moved,
// - it is where any word counts, on a stack or among the registers, so that the object would not move,
// - nobody reads it any more. Those are few and listed in `is_left_over`.
//
// Anything else is a place that everybody has forgotten. Today that does no harm while something else keeps the object alive.
#if !defined(__ASSEMBLER__) && !defined(TW_RENDERER)

#ifndef TW_SEARCH_BEGAN
#define TW_SEARCH_BEGAN
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <errno.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#ifdef __APPLE__
#include <malloc/malloc.h>
#define SIZE_OF_BLOCK malloc_size
#else
#include <malloc.h>
#define SIZE_OF_BLOCK malloc_usable_size
#endif

// Memory that the runtime gives back to `malloc` keeps what was there. So it is overwritten here, also when a block gets another size.
// A loop, because clang may know that less was asked for than the block has, and stops the program at a `memset`.
__attribute__((unused, noinline)) static void search_free(void *at) {
  volatile uint64_t *words = at;
  for (size_t i = 0; at && i < SIZE_OF_BLOCK(at) / 8; i++) words[i] = 0xA5A5A5A5A5A5A5A5;
  free(at);
}
__attribute__((unused, noinline)) static void *search_realloc(void *old, size_t size) {
  void *new = malloc(size);
  if (!new || !old) return new;
  size_t before = SIZE_OF_BLOCK(old);
  memcpy(new, old, before < size ? before : size);
  search_free(old);
  return new;
}
#define free(at) search_free(at)
#define realloc(old, size) search_realloc(old, size)

// The ranges that are reserved for the whole program: the heap, the tables of the collector and the linear memory. And the stacks that threads get from
// the system, see `search_create`.
#define SEARCH_RANGES 4096
struct search_range { char *from, *to; };
extern struct search_range search_reserved[SEARCH_RANGES];
extern int search_reserved_count;
// Libraries have tables of numbers, and macOS often reserves the heap at a round address. In one of its libraries is the number
// 0x9000000000, and that was the first object of the heap once in ten runs. So the heap begins at an address here that is not round:
// that way no memory has to be left out of the search, and it never finds such a number.
#define NOT_ROUND ((size_t)12345 << 16)
__attribute__((unused)) static void search_reserve(char *from, size_t size) {
  int n = __atomic_fetch_add(&search_reserved_count, 1, __ATOMIC_RELAXED);
  if (n >= SEARCH_RANGES) {
    fprintf(stderr, "error: the search has no room for so many ranges\n");
    _exit(70);
  }
  search_reserved[n] = (struct search_range){from, from + size};
}
__attribute__((unused)) static void *search_mmap(const char *function, void *at, size_t size, int protection, int flags, int fd, off_t offset) {
  bool reserves = !strcmp(function, "tw_reserve");
  char *p = mmap(at, reserves ? size + NOT_ROUND : size, protection, flags, fd, offset);
  if (p != MAP_FAILED && reserves) {
    p += NOT_ROUND;
    search_reserve(p, size);
  }
  return p;
}
#define mmap(...) search_mmap(__func__, __VA_ARGS__)

// On Linux a new thread begins with the registers of the one that made it, and these can be addresses of objects. Its first function saves some of them, and
// a signal in this moment saves all. Nobody reads them, but they stay on its stack. No task runs on such a stack: tasks and the loops have others,
// and those are searched. So this one is left out, and it has to be known before there is a thread.
__attribute__((unused)) static int search_create(pthread_t *thread, pthread_attr_t *with, void *(*f)(void *), void *data) {
  size_t size;
  pthread_attr_getstacksize(with, &size);
  char *stack = mmap(0, size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
  if (stack == MAP_FAILED || pthread_attr_setstack(with, stack, size)) {
    fprintf(stderr, "error: the search has no stack for a thread\n");
    _exit(70);
  }
  search_reserve(stack, size);
  return pthread_create(thread, with, f, data);
}
#define pthread_create(...) search_create(__VA_ARGS__)
#endif

#ifdef TW_SEARCHES_HERE
struct search_range search_reserved[SEARCH_RANGES];
int search_reserved_count;
#include "twinkle_scheduler.h"

#ifdef __APPLE__
#include <dlfcn.h>
#include <mach/mach.h>
#include <mach/mach_vm.h>
#else
#include <fcntl.h>
#include <unistd.h>
#endif

// Ranges with the same meaning, and what that is. The tables do not grow: `realloc` would leave an old one somewhere, and the search would find its own
// addresses in it.
#define MOST 65536
enum kind { ANY_WORD, LEFT_OVER, COLLECTOR, OURS };
static struct known {
  char *from, *to;
  enum kind kind;
  const char *name;
} known[MOST];
static size_t known_count;
static tw_ref *exact[MOST];
static size_t exact_count;
static uint64_t searches, looked_at;

static void know(const void *from, const void *to, enum kind kind, const char *name) {
  if (known_count == MOST) mistake("the search has no room for so many ranges", 0);
  known[known_count++] = (struct known){(char *)from, (char *)to, kind, name};
}
static void know_place(tw_ref *at) {
  if (exact_count == MOST) mistake("the search has no room for so many places", 0);
  exact[exact_count++] = at;
}
// Of one page, as it was a moment ago.
static uint64_t copied[1 << 13];

static void know_words(char *from, char *to) { know(from, to, ANY_WORD, 0); }
// Stacks have old calls below the place where they stopped, and those without a turn have the room that they had in their last one.
static void know_rest_of_stack(struct tw_state *stack) {
  know(&stack->room, &stack->room + 1, LEFT_OVER, 0);
  know(stack, stack + 1, OURS, "the state of a stack");
  know(tw_start_of_stack(stack), stack, LEFT_OVER, 0);
}

static int compare_places(const void *a, const void *b) {
  uintptr_t x = *(const uintptr_t *)a, y = *(const uintptr_t *)b;
  return x < y ? -1 : x > y;
}
static bool is_exact(tw_ref *at) { return bsearch(&at, exact, exact_count, sizeof *exact, compare_places); }

// The first one counts, so what is known better comes first.
static void know_all(void) {
  known_count = exact_count = 0;
  each_place(know_place, know_place, know_words);
  qsort(exact, exact_count, sizeof *exact, compare_places);
  for (struct tw_thread *t = tw_threads; t; t = t->next) {
    know(t->place, t->stack, ANY_WORD, 0);
    know(t->registers, t->registers + TW_SAVED_REGISTERS, ANY_WORD, 0);
    know(&t->reads, &t->reads + 1, ANY_WORD, 0);
    know(t, t + 1, OURS, "a thread");
    if (!t->loop) continue;
    // While a task has the thread, nobody searches the stack of its loop. So nothing may be there that somebody reads later.
    struct tw_state *loop = (struct tw_state *)(((uintptr_t)t->loop | (TW_SPAN - 1)) + 1 - TW_BEHIND) - 1;
    if (loop != t->stack) know(t->loop, loop, OURS, "the stack of a scheduler loop, whose thread runs a task");
    know_rest_of_stack(loop);
  }
  for (struct tw_thread *t = tw_threads; t; t = t->next) {
    know_rest_of_stack(t->stack);
    // Of a task that has just ended, while the loop sees to that.
    if (t->range) know_rest_of_stack(t->range->stack);
  }
  for (struct task *t = tw_tasks.newest;; t = t->older) {
    if (!t) t = &tw_tasks.top;
    know(t, t + 1, OURS, "a task");
    if (t->copy) {
      struct tw_state *state = (struct tw_state *)(t->copy + ((char *)t->stack - (char *)t->place));
      know(state, &state->asked, OURS, "the state of a stack that was copied aside");
    }
    if (t->stack) know_rest_of_stack(t->stack);
    if (t == &tw_tasks.top) break;
  }
  for (struct range *r = tw_tasks.oldest; r; r = r->newer) know_rest_of_stack(r->stack);
  for (struct range *r = tw_tasks.unused_ranges; r; r = r->newer) know_rest_of_stack(r->stack);
  know(tw_tasks.unasked, tw_tasks.unasked + tw_tasks.unasked_count, OURS, "the errors that nobody has asked for");
  know(tw_tasks.unasked + tw_tasks.unasked_count, tw_tasks.unasked + tw_tasks.unasked_room, LEFT_OVER, 0);
  for (int i = 0; i < search_reserved_count; i++) {
    if (search_reserved[i].from != tw_memory) know(search_reserved[i].from, search_reserved[i].to, COLLECTOR, 0);
  }
  know(known, known + MOST, COLLECTOR, 0);
  know(search_reserved, search_reserved + SEARCH_RANGES, COLLECTOR, 0);
  know(copied, copied + (sizeof copied / sizeof *copied), COLLECTOR, 0);
  know(&heap, &heap + 1, COLLECTOR, 0);
}

static const struct known *known_at(const void *at) {
  for (size_t i = 0; i < known_count; i++) {
    if ((const char *)at >= known[i].from && (const char *)at < known[i].to) return &known[i];
  }
  return 0;
}

// The address of an object that is alive, or in the first bytes of one. Further inside, only C keeps an address, and that on a stack.
static tw_ref object_near(uint64_t word) {
  for (uint64_t at = word & ~(uint64_t)7; at && at + 64 > word; at -= 8) {
    if (is_marked((tw_ref)at)) return (tw_ref)at;
  }
  return 0;
}

static _Noreturn void forgotten(uint64_t *at, const struct known *in, tw_ref object) {
  char where[200];
  size_t block = 0;
  if (in) {
    snprintf(where, sizeof where, "%s, at +%zu", in->name, (size_t)((char *)at - in->from));
  } else {
    snprintf(where, sizeof where, "a variable of the program or of a library");
#ifdef __APPLE__
    char *start = (char *)((uintptr_t)at & ~(uintptr_t)15);
    for (int back = 0; back < 1 << 16 && !(block = malloc_size(start)); back += 16) start -= 16;
    Dl_info info;
    if (block) snprintf(where, sizeof where, "a block of %zu bytes from malloc, at +%zu", block, (size_t)((char *)at - start));
    else if (dladdr(at, &info)) snprintf(where, sizeof where, "%s, at +%zu", info.dli_fname, (size_t)((char *)at - (char *)info.dli_fbase));
#endif
  }
  fprintf(stderr, "error: a place that nobody knows holds an object: %p in %s: %s, and has %" PRIx64 "\n", (void *)at, where,
          tw_program.type_names[TW_TYPE(object)] ? tw_program.type_names[TW_TYPE(object)] : "a type of the runtime", *at);
  fflush(stderr);
  _exit(70);
}

// `words` is a copy of what is at `from`.
static void search_words(uint64_t *from, const uint64_t *words, size_t count, uint64_t first, uint64_t last) {
  for (size_t i = 0; i < count; i++) {
    if (words[i] < first || words[i] >= last) continue;
    const struct known *in = known_at(from + i);
    if (in && in->kind != OURS) continue;
    tw_ref object = object_near(words[i]);
    if (!object || is_exact((tw_ref *)(from + i))) continue;
    forgotten(from + i, in, object);
  }
}

// Threads of the system, such as one that looks up a name, do not stand still. One can end now, and its stack is gone. So
// the system makes a copy, and says no if there is nothing.
static bool copy_page(const char *from, size_t size) {
  if (size > sizeof copied) mistake("the search does not know pages of this size", 0);
#ifdef __APPLE__
  mach_vm_size_t got = 0;
  return mach_vm_read_overwrite(mach_task_self(), (mach_vm_address_t)from, size, (mach_vm_address_t)copied, &got) == KERN_SUCCESS && got == size;
#else
  static int memory = -1;
  if (memory < 0 && (memory = open("/proc/self/mem", O_RDONLY | O_CLOEXEC)) < 0) mistake("the search cannot read the memory", 0);
  return pread(memory, copied, size, (off_t)(uintptr_t)from) == (ssize_t)size;
#endif
}

// What `mincore` says about a page that somebody has written to: that it is in memory, or was, before the system needed the room.
#ifdef __APPLE__
#define IN_USE (MINCORE_INCORE | MINCORE_PAGED_OUT)
#else
#define IN_USE 1
#endif

// Only pages that have memory, and nothing of the collector.
static void search_pages(char *from, char *to, uint64_t first, uint64_t last) {
  static size_t page;
  static unsigned char has[1 << 12];
  if (!page) page = (size_t)sysconf(_SC_PAGESIZE);
  for (char *at = from; at < to;) {
    char *end = to;
    bool ours = false;
    for (int i = 0; i < search_reserved_count; i++) {
      struct search_range r = search_reserved[i];
      if (r.from == tw_memory) continue;
      // A table can end inside of a page, and the system gave all of it.
      if (at >= r.from && at < r.to) at = (char *)(((uintptr_t)r.to + page - 1) & -page), ours = true;
      else if (r.from > at && r.from < end) end = r.from;
    }
    if (ours) continue;
    while (at < end) {
      size_t pages = ((size_t)(end - at) + page - 1) / page;
      if (pages > sizeof has) pages = sizeof has;
      if (mincore(at, pages * page, (void *)has)) {
        // One of them is gone. Then each of them is looked at alone.
        if (errno != ENOMEM) mistake("the search cannot find out which memory is in use", 0);
        pages = 1;
        if (mincore(at, page, (void *)has)) has[0] = 0;
      }
      for (size_t i = 0; i < pages; i++, at += page) {
        if (!(has[i] & IN_USE)) continue;
        size_t size = at + page < end ? page : (size_t)(end - at);
        if (!copy_page(at, size)) continue;
        looked_at++;
        search_words((uint64_t *)at, copied, size / 8, first, last);
      }
    }
    at = end;
  }
}

static void search_for_places(void) {
  know_all();
  uint64_t first = 0, last = 0;
  // The heap is the largest range.
  for (int i = 0; i < search_reserved_count; i++) {
    struct search_range r = search_reserved[i];
    if (r.from != tw_memory && (uint64_t)(r.to - r.from) > last - first) first = (uint64_t)r.from, last = (uint64_t)r.to;
  }
  searches++;
#ifdef __APPLE__
  for (mach_vm_address_t at = 0;;) {
    mach_vm_size_t size;
    vm_region_basic_info_data_64_t info;
    mach_msg_type_number_t count = VM_REGION_BASIC_INFO_COUNT_64;
    mach_port_t port;
    if (mach_vm_region(mach_task_self(), &at, &size, VM_REGION_BASIC_INFO_64, (vm_region_info_t)&info, &count, &port)) break;
    if ((info.protection & 3) == 3) search_pages((char *)at, (char *)at + size, first, last);
    at += size;
  }
#else
  static char text[1 << 20];
  size_t length = 0;
  int fd = open("/proc/self/maps", O_RDONLY);
  for (ssize_t n; (n = read(fd, text + length, sizeof text - 1 - length)) > 0;) length += (size_t)n;
  close(fd);
  if (!length || length == sizeof text - 1) mistake("the search does not know what memory there is", 0);
  text[length] = 0;
  for (char *line = text; *line; line = strchr(line, '\n') + 1) {
    unsigned long from, to;
    char rights[8];
    if (sscanf(line, "%lx-%lx %7s", &from, &to, rights) == 3 && !strncmp(rights, "rw", 2)) search_pages((char *)from, (char *)to, first, last);
  }
#endif
}

// A test has to know that something was searched.
static void say_what_was_searched(void) { fprintf(stderr, "searched: %" PRIu64 " times, %" PRIu64 " pages\n", searches, looked_at); }
#endif
#endif
