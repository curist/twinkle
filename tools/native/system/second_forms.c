// Real threads share values while some of them change these, with the code that the compiler writes for
// second_forms.tw, which forms_check.py puts into the folder `program`. It is for the thread sanitizer, see forms_check.py. The scheduler
// has no part in it, and objects come from malloc.
//
// Each round has a new value that nobody owns, which READERS threads read and WRITERS threads change. All have to
// get what one thread alone got.
#define main main_of_program
#include "../program/program.c"
#undef main
#include "../program/functions.h"

#include <pthread.h>
#include <sys/mman.h>

#define READERS 4
#define WRITERS 2
#define TIMES 4
#ifndef ROUNDS
#define ROUNDS 10
#endif

// ── Threads on stacks of our own, where the code finds its state ──────────────────────────

struct thread {
  pthread_t id;
  int number;
  void (*work)(int number);
  char *range;
  void *place, *back;
};

static void on_own_stack(void) {
  struct thread *me = (struct thread *)TW_STATE->task;
  me->work(me->number);
  void *never;
  tw_switch(&never, me->back);
}

static void *start(void *data) {
  struct thread *me = data;
  tw_switch(&me->back, me->place);
  return 0;
}

static void run_threads(int count, void (*work)(int)) {
  struct thread threads[count];
  for (int i = 0; i < count; i++) {
    struct thread *t = &threads[i];
    char *from = mmap(0, 2 * TW_SPAN, PROT_NONE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
    if (from == MAP_FAILED) tw_trap("no address space");
    char *end = (char *)(((uintptr_t)from + TW_SPAN - 1) & -TW_SPAN) + TW_SPAN - TW_BEHIND;
    if (mprotect(end - (16 << 20), 16 << 20, PROT_READ | PROT_WRITE)) tw_trap("no stack");
    struct tw_state *state = (struct tw_state *)end - 1;
    *t = (struct thread){.number = i, .work = work, .range = from, .place = tw_new_place((char *)state, on_own_stack)};
    state->task = (struct task *)t;
  }
  for (int i = 0; i < count; i++) pthread_create(&threads[i].id, 0, start, &threads[i]);
  for (int i = 0; i < count; i++) {
    pthread_join(threads[i].id, 0);
    munmap(threads[i].range, 2 * TW_SPAN);
  }
}

// ── Values ────────────────────────────────────────────────────────────────────────────────

// Nobody owns any of these any more, as when a function that is spawned takes them along.
static tw_ref numbers(int n) {
  tw_ref v = NUMBERS(n);
  TW_SET_FIELD(rt_types__PVecI64, v, f_own, 0);
  return v;
}
static tw_ref names(int n) {
  tw_ref v = NAMES(n);
  TW_SET_FIELD(rt_types__PVec, v, f_own, 0);
  return v;
}
static tw_ref entries(int n) {
  tw_ref v = ENTRIES(n);
  TW_SET_FIELD(rt_types__PDict, v, f_own, 0);
  // As if nothing had paid for a copy yet.
  TW_SET_FIELD(rt_types__PDict, v, f_updates, 0);
  return v;
}

// What readers look at is the same afterwards, and `root` has the second form.
static bool numbers_kept(struct rt_types__PVecI64 before, tw_ref v) {
  struct rt_types__PVecI64 *now = (struct rt_types__PVecI64 *)v;
  bool same = before.f_len == now->f_len && before.f_shift == now->f_shift;
  if (before.f_len <= 32) return same && ((struct rt_types__ArrayI64 *)now->f_tail)->header != 0 && now->f_tail != before.f_tail;
  return same && now->f_tail == before.f_tail && !before.f_root && now->f_root;
}
static bool entries_kept(struct rt_types__PDict before, tw_ref d) {
  struct rt_types__PDict *now = (struct rt_types__PDict *)d;
  return before.f_size == now->f_size && before.f_order == now->f_order
      && before.f_tombstones == now->f_tombstones && before.f_slots == now->f_slots && before.f_entries == now->f_entries
      && !before.f_root && now->f_root;
}

static tw_ref shared;
static int64_t (*read_it)(tw_ref), (*change_it)(tw_ref, int64_t);
static int64_t right_sum, right_changes;
static int wrong;

static void work(int number) {
  int64_t got = number < READERS ? read_it(shared) : change_it(shared, TIMES);
  if (got != (number < READERS ? right_sum : right_changes)) __atomic_add_fetch(&wrong, 1, __ATOMIC_RELAXED);
}

static void share(const char *name, tw_ref v, tw_ref same, int64_t (*read)(tw_ref), int64_t (*change)(tw_ref, int64_t)) {
  shared = v, read_it = read, change_it = change;
  right_sum = read(same), right_changes = change(same, TIMES);
  int before = wrong;
  run_threads(READERS + WRITERS, work);
  if (wrong != before) printf("%s: %d threads got something else\n", name, wrong - before);
}

#ifdef RACE
// Without this the check could be one that finds nothing.
static int64_t race;
static void add(int number) { race += number; }
#endif

static void test(void) {
  program();
#ifdef RACE
  run_threads(2, add);
#endif
  for (int round = 0; round < ROUNDS; round++) {
    for (int n = 20; n <= 1000; n += 980) {
      tw_ref v = numbers(n);
      struct rt_types__PVecI64 vector = *(struct rt_types__PVecI64 *)v;
      share("vector of Int", v, numbers(n), SUM_OF_NUMBERS, CHANGE_NUMBERS);
      if (!numbers_kept(vector, v)) puts("a vector has changed for its readers, or has no second form"), wrong++;
      share("vector of String", names(n), names(n), SUM_OF_NAMES, CHANGE_NAMES);
      tw_ref d = entries(n);
      struct rt_types__PDict dict = *(struct rt_types__PDict *)d;
      share("dict", d, entries(n), SUM_OF_ENTRIES, CHANGE_ENTRIES);
      if (!entries_kept(dict, d)) puts("a dict has changed for its readers, or has no second form"), wrong++;
    }
  }
  puts(wrong ? "wrong" : "right");
}

int main(int argc, char **argv) { tw_main(argc, argv, 0, 0, test, 0); }
