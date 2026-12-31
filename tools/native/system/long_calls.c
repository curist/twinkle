// Calls that only end when another task has done something, for long_call_check.py (docs/design/long-calls.md). They have to give their place to another thread.
//
//   long_calls CASE       prints `ok`, or what is wrong
//
// Built with a number of places, `TW_THREADS`. With -DTW_LONG_CALLS each call is long at once. Without it, a call lets those rounds of the watcher pass itself
// that make it long. So nothing here waits for a time: a call that waits looks whether there is a thread at all that could run the others, and ends the program if not.
#include "twinkle_marking.h"
#include "twinkle_scheduler.h"

#include "twinkle_turns.h"

#include <fcntl.h>
#include <sched.h>
#include <sys/stat.h>
#include <unistd.h>

#define PLACES TW_THREADS
#define MOST 64

static char path[64];
static _Noreturn void wrong(const char *what) {
  if (*path) unlink(path);
  fprintf(stderr, "error: %s\n", what);
  _exit(1);
}

#define GET(x) __atomic_load_n(&(x), __ATOMIC_SEQ_CST)
#define SET(x, v) __atomic_store_n(&(x), v, __ATOMIC_SEQ_CST)
#define ADD(x, n) __atomic_add_fetch(&(x), n, __ATOMIC_SEQ_CST)

static const char *name;
static tw_ref *tasks; // on the stack of the top level, since the collector does not search what is static in C
static int task_count, in_calls, running, went_on;

static tw_ref new_number(int64_t n) {
  tw_ref r = tw_allocate(sizeof(struct tw_bytes) + 8, TW_HEADER(TW_BYTES, 8));
  memcpy(((struct tw_bytes *)r)->at, &n, sizeof n);
  return r;
}
static int64_t number_of(tw_ref r) {
  int64_t n;
  memcpy(&n, ((struct tw_bytes *)r)->at, sizeof n);
  return n;
}
static void start(int n) { tasks[task_count++] = tw_task_create(new_number(n)); }

// Around all that a task does outside of calls.
static void run_begins(void) {
  if (ADD(running, 1) > PLACES) wrong("more tasks run at once than there are places");
}
static void run_ends(void) { ADD(running, -1); }

// ── Calls ─────────────────────────────────────────────────────────────────────────────────

// Every thread that could give turns is in a call here, and somebody is ready.
static void look_for_others(void) {
#ifndef TW_LONG_CALLS
  for (int i = 0; i < 2; i++) {
    pthread_mutex_lock(&tw_tasks.lock);
    tw_look_at_turns();
    tw_unlock_without_state();
  }
#endif
  pthread_mutex_lock(&tw_tasks.lock);
  uint32_t idle = 0;
  for (struct tw_thread *t = tw_tasks.idle; t; t = t->next_idle) idle++;
  bool nobody = tw_tasks.ready.first && tw_tasks.worker_count <= idle + (uint32_t)GET(in_calls);
  pthread_mutex_unlock(&tw_tasks.lock);
  if (nobody) wrong("a task is ready, and all threads are in calls");
}
static void call_begins(void) { ADD(in_calls, 1); }
static void call_ends(void) { ADD(in_calls, -1); }

#define CALL(what)                                                                             \
  do {                                                                                         \
    run_ends();                                                                                \
    tw_outside_begin();                                                                        \
    call_begins();                                                                             \
    what;                                                                                      \
    call_ends();                                                                               \
    tw_outside_end();                                                                          \
    run_begins();                                                                              \
  } while (0)
#define UNTIL(condition) while (!(condition)) look_for_others(), sched_yield()

// ── What the tasks do ─────────────────────────────────────────────────────────────────────

// Both ends of a named pipe: to open one waits for the other. The one that opens first has to know before that somebody can come.
static void open_end(int way) {
  look_for_others();
  int fd = open(path, way);
  if (fd < 0) wrong("a named pipe cannot be opened");
  char byte = 7;
  if ((way == O_RDONLY ? read(fd, &byte, 1) : write(fd, &byte, 1)) != 1 || byte != 7) wrong("the pipe has another byte");
  close(fd);
}
static void pipe_ends(int me) { CALL(open_end(me ? O_WRONLY : O_RDONLY)); }

// As many calls as places, and one more task that they all wait for.
static void as_many(int me) {
  if (me < PLACES) CALL(UNTIL(GET(went_on)));
  else SET(went_on, 1);
}

// Others calculate during a call, and get turns one after the other.
static void calculate(int me) {
  if (!me) {
    CALL(UNTIL(GET(went_on) == 3 * 1000));
    return;
  }
  for (int i = 0; i < 1000; i++) {
    ADD(went_on, 1);
    if (i % 100 == 0) {
      run_ends();
      tw_yield();
      run_begins();
    }
  }
}

// Many short calls of many tasks. Each comes back when there may be no place for it.
static void many(int me) {
  int64_t own = me;
  for (int i = 0; i < 50; i++) {
    CALL(sched_yield());
    own += 64;
  }
  if (own != me + 50 * 64) wrong("a task has lost what was on its stack");
  ADD(went_on, 1);
}

// Another task collects while this one is in a call, and has the only reference to an object on its stack. With TW_GC_EVERY=1.
static __attribute__((noinline)) void hold(void) {
  volatile tw_ref own = new_number(4711);
  CALL(UNTIL(GET(went_on)));
  if (number_of(own) != 4711) wrong("an object was freed that a task in a call has on its stack");
}
static void collects(int me) {
  if (!me) {
    hold();
    return;
  }
  for (int i = 0; i < 200; i++) new_number(-1);
  SET(went_on, 1);
}

// How soon the watcher looks again. It needs the lock for all it does, so nothing changes here meanwhile. For one place, and calls that are not long at once.
static void pauses(int me) {
  if (me) return;
  pthread_mutex_lock(&tw_tasks.lock);
  if (!tw_tasks.ready.first) wrong("no other task is ready");
  if (tw_next_pause(TW_TURN, false) != TW_TURN) wrong("somebody looks often at calls, and there is none");
  tw_outside_begin();
  uint64_t pause = tw_next_pause(TW_TURN, false);
  if (pause != TW_SHORTEST_PAUSE) wrong("a task waits for a call, and nobody looks at it soon");
  for (int i = 0; i < 20 && pause != TW_TURN; i++) {
    uint64_t next = tw_next_pause(pause, false);
    if (next <= pause) wrong("somebody looks at short calls all the time");
    pause = next;
  }
  if (pause != TW_TURN) wrong("somebody looks at short calls all the time");
  if (tw_next_pause(TW_TURN, true) != TW_SHORTEST_PAUSE) wrong("a call was long, and nobody looks soon for the next one");
  pthread_mutex_unlock(&tw_tasks.lock);
  tw_outside_end();
}

// One task holds many objects and collects, those with the other places stand still and help to mark, and calls end while the others mark. Whoever comes back then
// has to wait, may not help, and loses nothing.
#define WIDE 12
static __attribute__((noinline)) tw_ref new_tree(int depth, int64_t first) {
  if (!depth) return new_number(first);
  tw_ref r = tw_allocate(offsetof(struct tw_values, at) + WIDE * sizeof(tw_ref), TW_HEADER(TW_VALUES, WIDE));
  memset(((struct tw_values *)r)->at, 0, WIDE * sizeof(tw_ref));
  for (int i = 0; i < WIDE; i++) {
    tw_ref v = new_tree(depth - 1, first * WIDE + i);
    ((struct tw_values *)r)->at[i] = v;
  }
  return r;
}
static void look_at_tree(tw_ref r, int depth, int64_t first) {
  if (!depth) {
    if (number_of(r) != first) wrong("an object that a task holds is lost");
    return;
  }
  for (int i = 0; i < WIDE; i++) look_at_tree(((struct tw_values *)r)->at[i], depth - 1, first * WIDE + i);
}
static void marks(int me) {
#ifdef TW_COLLECTOR
  if (!me) {
    tw_ref volatile tree = new_tree(3, 1);
    // Whoever has just been woken does not sleep yet when the next stop comes. So this goes on until it has happened.
    while (!tw_slept_after_calls || (PLACES > 1 && !tw_times_shared)) {
      // Too large for what is left of any range, so with TW_GC_EVERY=range it collects.
      tw_allocate(sizeof(struct tw_bytes) + 100000, TW_HEADER(TW_BYTES, 100000));
      look_at_tree(tree, 3, 1);
      // Those that came back want to call again.
      run_ends();
      tw_let_others_go();
      run_begins();
    }
    if (PLACES == 1 && tw_times_shared) wrong("somebody helps to mark, and there is only one place");
    if (tw_most_marked > PLACES) wrong("more threads mark than there are places");
    SET(went_on, 1);
  } else if (me < PLACES) {
    while (!GET(went_on)) {
      run_ends();
      tw_check();
      run_begins();
    }
  } else {
    int64_t own = me;
    while (!GET(went_on)) {
      CALL(UNTIL(GET(tw_stopper) || GET(went_on)));
      own += 64;
    }
    if (own % 64 != me % 64) wrong("a task has lost what was on its stack");
  }
#endif
}

// The call is the last thing that happens in the program: all other threads are idle, and nobody has a place.
static bool all_rest(void) {
  pthread_mutex_lock(&tw_tasks.lock);
  bool rest = !tw_tasks.busy;
  pthread_mutex_unlock(&tw_tasks.lock);
  return rest;
}
static void alone(int me) {
  if (me) SET(went_on, 1);
  else CALL(UNTIL(GET(went_on) && all_rest()));
}

// There can be no more threads, with -DTW_MOST_THREADS=3. The calls end when all of them are in one, and the program has said it.
static bool said_it(void) {
  static bool too_many;
  pthread_mutex_lock(&tw_tasks.lock);
  bool now = tw_tasks.too_many, said = too_many && !now;
  too_many |= now;
  pthread_mutex_unlock(&tw_tasks.lock);
  return said;
}
static void limit(int me) {
#ifdef TW_MOST_THREADS
  CALL(while (!GET(went_on)) {
    if (tw_tasks.worker_count > TW_MOST_THREADS) wrong("there are more threads than there may be");
    if (GET(in_calls) == TW_MOST_THREADS && said_it()) SET(went_on, 1);
    sched_yield();
  });
#endif
}

static const struct {
  const char *name;
  void (*work)(int);
  int tasks;
} cases[] = {{"pipe", pipe_ends, 2}, {"as_many", as_many, PLACES + 1}, {"calculate", calculate, 4}, {"many", many, 40}, {"collects", collects, 2}, {"marks", marks, PLACES + 5}, {"pauses", pauses, 2}, {"alone", alone, 2},
             {"limit", limit, 8}};
static int chosen = -1;

static tw_ref work(tw_ref number) {
  int me = (int)number_of(number);
  run_begins();
  cases[chosen].work(me);
  run_ends();
  return new_number(me);
}

static void program(void) {
  tw_ref held[MOST] = {0};
  tasks = held;
  for (int i = 0; i < (int)(sizeof cases / sizeof *cases); i++) {
    if (!strcmp(name, cases[i].name)) chosen = i;
  }
  if (chosen < 0) wrong("no such case");
  snprintf(path, sizeof path, "/tmp/twinkle-long-calls-%d", (int)getpid());
  unlink(path); // of one with the same number that was killed
  if (mkfifo(path, 0600)) wrong("no named pipe");
  for (int i = 0; i < cases[chosen].tasks; i++) start(i);
  for (int i = 0; i < task_count; i++) {
    if (number_of(tw_task_await(tasks[i])) != i) wrong("a task has another result");
  }
  unlink(path);
  if (tw_tasks.worker_count > (uint32_t)(PLACES + cases[chosen].tasks)) wrong("there are more threads than places and calls");
  puts("ok");
}

int main(int argc, char **argv) {
  name = argc > 1 ? argv[1] : "";
  tw_main(argc, argv, 0, 0, program, work);
}
