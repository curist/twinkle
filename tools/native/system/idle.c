// What the runtime does while a program waits (twinkle_idle.c), for idle_check.py, which builds this in place of a program. The clock and the calls that
// wait or read are made up, and all else is the real runtime. So nothing here waits, and no time passes but what an answer says.
//
//     idle CASE       prints `right`, or an error that says what is wrong
//
// After each step of the idle time the runtime looks whether work has come. A case says at which of these looks there is some.
#include "twinkle_idle.h"
#include "twinkle_on_thread.h"
#include "twinkle_scheduler.h"
#include "twinkle_wait.h"

#undef clock_gettime
#undef poll
#undef read

#include <poll.h>
#include <sched.h>
#include <stdarg.h>
#include <time.h>

#define MS ((uint64_t)1000000)

static _Noreturn __attribute__((format(printf, 1, 2))) void wrong(const char *form, ...) {
  va_list values;
  va_start(values, form);
  fprintf(stderr, "error: ");
  vfprintf(stderr, form, values);
  fprintf(stderr, "\n");
  fflush(stderr);
  _exit(3);
}

// ── The system ────────────────────────────────────────────────────────────────────────────

static uint64_t now = 1000000 * MS;
int test_clock_gettime(clockid_t clock, struct timespec *at) {
  *at = (struct timespec){.tv_sec = (time_t)(now / 1000000000), .tv_nsec = (long)(now % 1000000000)};
  return 0;
}

// Work comes at the look `comes_at` of an idle time, as input or because the time of somebody is over. With 0 it comes when all is done.
static int comes_at;
static bool comes_as_time;

static int steps, looks, idle_times;
static int steps_of[TW_KINDS_OF_STEPS], ended_in[TW_KINDS_OF_STEPS];
static bool work_is_there, ends_now;
static enum tw_kind_of_step last_step;
// Before the next wait with an end is over, for the case with another thread.
static void (*before_answer)(void);
static int waits, last_ms;

static bool is_short;
static void after_step(enum tw_kind_of_step step) {
  if (is_short) wrong("it collects after a short time");
  if (step == TW_MARKS && steps && last_step != TW_MARKS) wrong("it collects again, and nothing has changed");
  if (tw_tasks.busy + tw_tasks.away > 1) wrong("it collects although another thread works");
  if (work_is_there) wrong("it goes on although work has come");
  if (steps != looks) wrong("nobody has looked for work after a step");
  steps++;
  steps_of[step]++;
  last_step = step;
}

static int give_work(struct pollfd *asked) {
  if (comes_as_time) return 0;
  // Input is the first one that is asked for here.
  if (asked[0].fd) wrong("nobody asks for input any more");
  asked[0].revents = POLLIN;
  return 1;
}

int test_poll(struct pollfd *asked, nfds_t count, int ms) {
  for (nfds_t i = 0; i < count; i++) asked[i].revents = 0;
  if (!ms && !work_is_there) {
    // With several threads, the scheduler looks as well.
    if (looks == steps || ++looks != comes_at) return 0;
    work_is_there = true;
    ended_in[last_step]++;
    if (comes_as_time) now += 1000000 * MS;
    return give_work(asked);
  }
  if (work_is_there) return give_work(asked);
  waits++;
  last_ms = ms;
  if (before_answer) before_answer();
  if (ms < 0) {
    // All is done, and it waits for as long as it takes.
    ends_now = work_is_there = true;
    return give_work(asked);
  }
  now += (uint64_t)ms * MS;
  return 0;
}
ssize_t test_read(int fd, void *to, size_t most) {
  if (fd) return read(fd, to, most);
  if (!work_is_there) wrong("somebody reads input that is not there");
  *(char *)to = 'x';
  return 1;
}

// ── Objects ───────────────────────────────────────────────────────────────────────────────

// A list of arrays, where each leads to the next one, to its own bytes, and to an array that comes later. Between them is what nobody holds, so all
// blocks have something in them that is alive.
#define LENGTH 6000
#define GARBAGE 20
enum { NEXT, OWN, LATER, PLACES };
static __attribute__((noinline)) tw_ref new_bytes(uint32_t length, uint64_t content) {
  tw_ref r = tw_allocate(8 + length, TW_HEADER(TW_BYTES, length));
  for (uint32_t i = 1; i <= length / 8; i++) ((uint64_t *)r)[i] = content;
  return r;
}
static tw_ref *place(tw_ref r, int i) { return (tw_ref *)&((struct tw_values *)r)->at[i]; }
static __attribute__((noinline)) tw_ref new_list(void) {
  tw_ref list = 0, later = 0;
  for (uint64_t i = LENGTH; i--;) {
    tw_ref own = new_bytes(i % 50 ? 40 : 2000, i * 2 + 1);
    tw_ref r = tw_allocate(offsetof(struct tw_values, at) + PLACES * sizeof(tw_ref), TW_HEADER(TW_VALUES, PLACES));
    *place(r, NEXT) = list, *place(r, OWN) = own, *place(r, LATER) = later;
    if (i % 100 == 0) later = r;
    list = r;
    for (int k = 0; k < GARBAGE; k++) new_bytes(56, 0);
  }
  return list;
}
// Its address, so that nobody on the stack holds an object. Also counts how many are at other places than the last time.
static uint64_t places_before[LENGTH][2];
static __attribute__((noinline)) int look_at(tw_ref list) {
  int moved = 0;
  tw_ref later = 0;
  for (uint64_t i = 0; i < LENGTH; i++) {
    if (!list || *(uint64_t *)list != TW_HEADER(TW_VALUES, PLACES)) wrong("array %d is lost", (int)i);
    if (i % 100 == 0) {
      if (later && later != list) wrong("a reference to array %d leads to another place", (int)i);
      later = 0;
    }
    tw_ref own = *place(list, OWN);
    uint32_t length = i % 50 ? 40 : 2000;
    if (*(uint64_t *)own != TW_HEADER(TW_BYTES, length)) wrong("the bytes of array %d are lost", (int)i);
    for (uint32_t k = 1; k <= length / 8; k++) {
      if (((uint64_t *)own)[k] != i * 2 + 1) wrong("the bytes of array %d have changed", (int)i);
    }
    if (i % 100 == 1) later = *place(list, LATER);
    moved += (places_before[i][0] != ~(uint64_t)list) + (places_before[i][1] != ~(uint64_t)own);
    places_before[i][0] = ~(uint64_t)list, places_before[i][1] = ~(uint64_t)own;
    list = *place(list, NEXT);
  }
  if (list) wrong("the list has no end");
  return moved;
}

// ── Cases ─────────────────────────────────────────────────────────────────────────────────

static void wait_for_input(void) {
  size_t length;
  char *bytes = tw_read_input(1, INT64_MAX, &length);
  if (!bytes || length != 1) wrong("the input does not come");
  free(bytes);
}
static void next_idle_time(int at) {
  comes_at = at;
  steps = looks = waits = 0;
  work_is_there = ends_now = false;
}

// The work ends once, and not again before there is more. Nothing is kept, and the program waits for what it wanted.
static void once(void) {
  tw_ref volatile list = new_list();
  look_at(list);
  size_t before = tw_heap_size().memory;
  next_idle_time(0);
  wait_for_input();
  if (!ends_now || !steps) wrong("it does not collect");
  struct tw_heap_size size = tw_heap_size();
  if (size.memory > size.in_use + size.in_use / 2) wrong("%zu bytes are in use, and %zu of %zu are kept", size.in_use, size.memory, before);
  if (!look_at(list)) wrong("nothing has moved");
  // Every step has a limit, so there are many of them.
  if (steps_of[TW_MARKS] < 2 * LENGTH / TW_IN_ONE_STEP) wrong("it marks for too long without a look for work: %d steps", steps_of[TW_MARKS]);
  if (steps_of[TW_CHOOSES] < (int)(before / 32768 / TW_LOOKED_AT_AT_ONCE)) wrong("it chooses for too long without a look for work: %d steps", steps_of[TW_CHOOSES]);
  if (steps_of[TW_FINDS_PLACES] < 2 * LENGTH / TW_IN_ONE_STEP) wrong("it finds places for too long without a look for work: %d steps", steps_of[TW_FINDS_PLACES]);
  if (steps_of[TW_MOVES] < LENGTH * 64 / TW_MOVED_AT_ONCE) wrong("it moves for too long without a look for work: %d steps", steps_of[TW_MOVES]);
  if (steps_of[TW_GIVES_BACK] < (int)((before - size.memory) / TW_GIVEN_BACK_AT_ONCE)) wrong("it gives back for too long without a look for work: %d steps", steps_of[TW_GIVES_BACK]);

  next_idle_time(0);
  wait_for_input();
  if (steps) wrong("it collects again, and nothing has changed");
  if (waits != 1 || last_ms != -1) wrong("it does not wait until something comes, but for %d ms", last_ms);
  look_at(list);

  // Now there is more again. The time depends on what is in use.
  list = new_list();
  look_at(list);
  next_idle_time(0);
  wait_for_input();
  if (!steps) wrong("it does not collect a second time");
  look_at(list);
}

// Somebody has a time that comes after the idle time. The sleep takes as long as it should, and not longer because something else happened.
static void sleeping(void) {
  tw_ref volatile list = new_list();
  look_at(list);
  next_idle_time(0);
  uint64_t start = now;
  is_short = true;
  tw_sleep(50);
  is_short = false;
  tw_sleep(100000);
  if (!steps) wrong("it does not collect");
  if (now - start != 100050 * MS) wrong("two sleeps of 100050 ms take %d ms", (int)((now - start) / MS));
  look_at(list);
}

// Work comes at each look, one after the other, until the last one. Each time the heap is whole, and what has moved stays where it is. An idle time can have
// fewer looks than the one before, since that one has moved something already. Then work comes at its last ones again, until it has come during every kind of step.
static bool ended_in_all(void) {
  for (int i = 0; i < TW_EMPTIES_STACKS; i++) {
    if (!ended_in[i]) return false;
  }
  return true;
}
static void stopping(void) {
  int moves_before = 0, too_late = 0;
  for (int at = 1;; at++) {
    tw_ref volatile list = new_list();
    look_at(list);
    next_idle_time(at);
    if (comes_as_time) tw_sleep(1000000);
    else wait_for_input();
    int moved = look_at(list), moves = steps_of[TW_MOVES] - moves_before;
    moves_before += moves;
    if ((moved > 0) != (moves > 0)) wrong("%d objects have moved in %d steps", moved, moves);
    // It uses all of it, and collects.
    new_list();
    if (look_at(list)) wrong("something moves although nobody waits");
    if (!ends_now && (work_is_there || !comes_as_time)) continue;
    if (!steps || ended_in_all() || ++too_late == 20) break;
    at = looks > 3 ? looks - 3 : 0;
  }
  for (int i = 0; i < TW_EMPTIES_STACKS; i++) {
    if (!ended_in[i]) wrong("work never comes during step %d", i);
  }
}
static void time_comes(void) {
  comes_as_time = true;
  stopping();
}

// Another thread works when the first wait begins, and there is nothing to win yet. It makes much during that wait, so the wait has to end some time. The
// second one has seen it work too.
static bool may_begin, has_made, may_end, runs;
static void wait_for(const bool *what) {
  while (!__atomic_load_n(what, __ATOMIC_SEQ_CST)) sched_yield();
}
static void go_round_until(const bool *what) {
  while (!__atomic_load_n(what, __ATOMIC_SEQ_CST)) {
    tw_check();
    sched_yield();
  }
}
static void now_is(bool *what) { __atomic_store_n(what, true, __ATOMIC_SEQ_CST); }
static struct tw_thread *in_call;
static bool calls;
static void long_call(void *unused) {
  now_is(&has_made);
  wait_for(&may_end);
}
static tw_ref works_elsewhere(tw_ref unused) {
  now_is(&runs);
  go_round_until(&may_begin);
  new_list();
  if (calls) {
    in_call = TW_STATE->room.thread;
    tw_call(long_call, &(int){0});
    return 0;
  }
  now_is(&has_made);
  go_round_until(&may_end);
  return 0;
}
static void others_work(void) {
  if (waits == 1) {
    // The time is over, and the other one still works.
    now_is(&may_begin);
    wait_for(&has_made);
    if (!calls) return;
    pthread_mutex_lock(&tw_tasks.lock);
    // As the thread that looks after calls does it, and the one here only waits for the system.
    TW_STATE->room.thread->has_tasks = true;
    if (!tw_take_out_of_call(in_call)) wrong("the task is not in its call");
    TW_STATE->room.thread->has_tasks = false;
    tw_unlock_without_state();
  } else if (waits == (calls ? 3 : 2)) {
    // It ends during the second one. So nobody knows since when all are idle.
    now_is(&may_end);
    for (bool works = true; works; sched_yield()) {
      pthread_mutex_lock(&tw_tasks.lock);
      works = tw_tasks.busy + tw_tasks.away > 1;
      pthread_mutex_unlock(&tw_tasks.lock);
    }
  }
}
static void another_works(void) {
  next_idle_time(0);
  before_answer = others_work;
  tw_task_create(0);
  go_round_until(&runs);
  wait_for_input();
  if (!steps) wrong("it does not collect");
  int wanted = calls ? 5 : 4;
  if (waits != wanted) wrong("it waits %d times in place of %d", waits, wanted);
}
// The task is in a call that takes long, and its place went to somebody else.
static void in_a_call(void) {
  calls = true;
  another_works();
}

static const struct {
  const char *name;
  void (*run)(void);
} cases[] = {{"once", once}, {"sleeping", sleeping}, {"stopping", stopping}, {"time_comes", time_comes}, {"another_works", another_works}, {"in_a_call", in_a_call}};
static void (*chosen)(void);
static void program(void) {
  tw_while_idle = after_step;
  chosen();
  puts("right");
}

struct tw_program with_tables(void (*run)(void), tw_ref (*run_task)(tw_ref)); // see without_main in check.py
int main(int argc, char **argv) {
  for (size_t i = 0; argc == 2 && i < sizeof cases / sizeof *cases; i++) {
    if (strcmp(argv[1], cases[i].name)) continue;
    chosen = cases[i].run;
    struct tw_program all = with_tables(program, works_elsewhere);
    tw_main(argc, argv, &all);
  }
  wrong("no such case");
}
