// Calls that only end when another task has done something, for long_call_check.py (docs/design/long-calls.md). They have to give their place to another thread.
//
//   long_calls CASE       prints `ok`, or what is wrong
//
// Built with a number of places, `TW_THREADS`. With -DTW_LONG_CALLS each call is long at once. Without it, a call lets those rounds of the watcher pass itself
// that make it long. So nothing here waits for a time: a call that waits looks whether there is a thread at all that could run the others, and ends the program if not.
#include "twinkle_marking.h"
#include "twinkle_on_thread.h"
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
static int task_count, calls_begun, in_calls, running, went_on;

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

// Every thread that could give turns is in a call here, and somebody is ready. A call is only long when it was there at both looks, so one that begins
// meanwhile proves nothing. Whoever asks looks again then. The same for a task that becomes ready after the looks: no look took a call away for it yet.
static void look_for_others(void) {
  int begun = GET(calls_begun);
  bool ready_at_looks = true;
#ifndef TW_LONG_CALLS
  for (int i = 0; i < 2; i++) {
    tw_lock_tasks();
    ready_at_looks = ready_at_looks && tw_tasks.ready.first != 0;
    tw_look_at_turns();
    tw_unlock_tasks();
  }
#endif
  pthread_mutex_lock(&tw_tasks.lock);
  uint32_t idle = 0;
  for (struct tw_thread *t = tw_tasks.idle; t; t = t->next_idle) idle++;
  bool nobody = tw_tasks.ready.first && tw_tasks.worker_count <= idle + (uint32_t)GET(in_calls);
  pthread_mutex_unlock(&tw_tasks.lock);
  if (nobody && ready_at_looks && GET(calls_begun) == begun) wrong("a task is ready, and all threads are in calls");
}

struct call {
  void (*what)(int);
  int me, result;
};
static void in_call(void *c) {
  struct call *call = c;
  ADD(calls_begun, 1);
  ADD(in_calls, 1);
  call->what(call->me);
  call->result = call->me + 1;
  ADD(in_calls, -1);
}
static void call(void (*what)(int), int me) {
  struct call c = {what, me, 0};
  run_ends();
  tw_call(in_call, &c);
  if (c.result != me + 1) wrong("a task has not got what its call gave");
  run_begins();
}
#define UNTIL(condition) while (!(condition)) look_for_others(), sched_yield()

// ── What the tasks do ─────────────────────────────────────────────────────────────────────

// Both ends of a named pipe: to open one waits for the other. The one that opens first has to know before that somebody can come.
static void open_end(int me) {
  int way = me ? O_WRONLY : O_RDONLY;
  look_for_others();
  int fd = open(path, way);
  if (fd < 0) wrong("a named pipe cannot be opened");
  char byte = 7;
  if ((way == O_RDONLY ? read(fd, &byte, 1) : write(fd, &byte, 1)) != 1 || byte != 7) wrong("the pipe has another byte");
  close(fd);
}
static void pipe_ends(int me) { call(open_end, me); }

// As many calls as places, and one more task that they all wait for.
static void until_one_went_on(int me) { UNTIL(GET(went_on)); }
static void as_many(int me) {
  if (me < PLACES) call(until_one_went_on, me);
  else SET(went_on, 1);
}

// Others calculate during a call, and get turns one after the other.
static void until_all_have_calculated(int me) { UNTIL(GET(went_on) == 3 * 1000); }
static void calculate(int me) {
  if (!me) {
    call(until_all_have_calculated, me);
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
static void only_yield(int me) { sched_yield(); }
static void many(int me) {
  int64_t own = me;
  for (int i = 0; i < 50; i++) {
    call(only_yield, me);
    own += 64;
  }
  if (own != me + 50 * 64) wrong("a task has lost what was on its stack");
  ADD(went_on, 1);
}

// Where others have places of their own, the task stays in its call, since nobody looks at that.
static void until_one_went_on_beside(int me) {
  if (PLACES == 1) until_one_went_on(me);
  while (!GET(went_on)) sched_yield();
}
// Another task collects while this one is in a call, and has the only reference to an object on its stack. With TW_GC_EVERY=1.
static __attribute__((noinline)) void hold(void) {
  volatile tw_ref own = new_number(4711);
  call(until_one_went_on_beside, 0);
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

// The same, but the object is in a register that functions have to leave as it was, and nowhere else. `~hidden` is its address, and comes back the same way.
__attribute__((naked, noinline)) static uint64_t call_with(uint64_t hidden, struct task *t, void *c, void (*f)(void *), size_t size, struct tw_thread *me) {
#if defined(__aarch64__)
  __asm__("stp x29, x30, [sp, #-32]!\n stp x19, xzr, [sp, #16]\n"
          "mvn x19, x0\n mov x0, x1\n mov x1, x2\n mov x2, x3\n mov x3, x4\n mov x4, x5\n bl %c0\n"
          "mvn x0, x19\n ldr x19, [sp, #16]\n ldp x29, x30, [sp], #32\n ret\n" : : "S"(tw_call_below));
#else
  __asm__("pushq %%rbx\n movq %%rdi, %%rbx\n notq %%rbx\n movq %%rsi, %%rdi\n movq %%rdx, %%rsi\n movq %%rcx, %%rdx\n movq %%r8, %%rcx\n movq %%r9, %%r8\n"
          "callq %c0\n movq %%rbx, %%rax\n notq %%rax\n popq %%rbx\n ret\n" : : "i"(tw_call_below));
#endif
}
static __attribute__((noinline)) uint64_t new_and_hidden(void) { return ~(uint64_t)new_number(4711); }
static void registers(int me) {
  if (me) {
    collects(me);
    return;
  }
  uint64_t hidden = new_and_hidden();
  struct tw_thread *thread = TW_STATE->room.thread;
  struct call *c = (struct call *)((char *)thread->loop - TW_PLACE_SIZE % 16 - 64); // where a stack pointer may be, as in tw_call_sized
  *c = (struct call){until_one_went_on_beside, 0, 0};
  run_ends();
  hidden = call_with(hidden, TW_STATE->task, c, in_call, sizeof *c, thread);
  run_begins();
  if (TW_STATE->task->results) tw_get_results(&(struct call){0}, sizeof *c);
  if (number_of((tw_ref)~hidden) != 4711) wrong("an object was freed that a task in a call has in a register");
}

// Threads go on in calls while others make objects on the stack that the task had. What each one makes has to be in the room of its own thread.
#define OWN 20
static void rooms(int me) {
  tw_ref volatile own[OWN] = {0};
  for (int round = 0; round < 50; round++) {
    for (int i = 0; i < OWN; i++) {
      if (i % 5 == 0) call(only_yield, me);
      own[i] = new_number(me * 1000 + i);
    }
    for (int i = 0; i < OWN; i++) {
      if (number_of(own[i]) != me * 1000 + i) wrong("an object of a task has something else in it");
    }
  }
}

// Somebody takes the task out of a call, and is not done with it when the call ends. Then the thread has to wait for that.
static int in_the_middle;
static void until_it_is_taken(int me) {
  while (!GET(in_the_middle)) sched_yield();
}
static void until_the_thread_is_back(struct tw_thread *t) {
  tw_while_taking = 0;
  SET(in_the_middle, 1);
  while (!GET(t->awaits_taker) && GET(t->doing) == TW_HAS_LOST_PLACE) sched_yield();
}
static struct tw_thread *in_long_call;
static void take_it_out(void) {
  while (!GET(in_the_middle)) {
    tw_lock_tasks();
    if (GET(in_calls)) tw_take_out_of_call(in_long_call);
    tw_unlock_tasks();
    tw_check();
    sched_yield();
  }
}
static void between(int me) {
  if (me) {
    take_it_out();
    return;
  }
  in_long_call = TW_STATE->room.thread;
  tw_while_taking = until_the_thread_is_back;
  call(until_it_is_taken, me);
}

// The same while somebody wants to collect, and has asked all stacks. The one that the thread uses from now on was not among them.
static void until_somebody_stops_all(struct tw_thread *t) {
  tw_while_taking = 0;
  SET(in_the_middle, 1);
  while (!GET(tw_stopper)) sched_yield();
  // Whoever has set it asks all before it gives back the lock.
  pthread_mutex_lock(&tw_heap_lock);
  pthread_mutex_unlock(&tw_heap_lock);
}
static void until_it_has_collected(int me) {
  while (!GET(went_on)) sched_yield();
}
static void taken_in_a_stop(int me) {
  static int who_collects_is_there;
  if (!me) {
    // A task runs here, so a collection may stop this thread; a loop waits with a check for that.
    while (!GET(who_collects_is_there)) {
      tw_check();
      sched_yield();
    }
    in_long_call = TW_STATE->room.thread;
    tw_while_taking = until_somebody_stops_all;
    call(until_it_has_collected, me);
  } else if (me == 1) {
    take_it_out();
    tw_check();
  } else {
    SET(who_collects_is_there, 1);
    while (!GET(in_the_middle)) {
      tw_check();
      sched_yield();
    }
    for (int i = 0; i < 3; i++) new_number(i); // With TW_GC_EVERY=1.
    SET(went_on, 1);
  }
}

// A call uses much of the stack of its thread, and that gives the memory back when it has nothing to do.
static __attribute__((noinline)) void use_stack(int me) {
  volatile char room[1 << 16];
  for (size_t i = 0; i < sizeof room; i += 512) room[i] = 1;
  if (me < 100) use_stack(me + 1);
  room[0] = 2;
}
static struct tw_thread *deep_one;
static void use_stack_beside(int me) {
  // So the other call has a thread of its own.
  UNTIL(GET(in_calls) == 2);
  use_stack(me);
  SET(deep_one, TW_STATE->room.thread);
}
static bool deep_one_rests(void) {
  struct tw_thread *t = GET(deep_one);
  if (!t) return false;
  pthread_mutex_lock(&t->bed);
  bool rests = t->rests;
  if (rests && tw_was_deep(t->stack)) wrong("a thread rests, and keeps the memory of a deep call");
  pthread_mutex_unlock(&t->bed);
  return rests;
}
static void until_the_deep_one_rests(int me) { UNTIL(deep_one_rests()); }
static void deep(int me) { call(me ? until_the_deep_one_rests : use_stack_beside, me); }

// An error of the runtime in the middle of a call ends the program.
static void die(int me) { tw_die("a call ends the program"); }
static void dies(int me) {
  if (*path) unlink(path);
  if (me) return;
  printf("printed before\n");
  call(die, me);
}

// How soon the watcher looks again. It needs the lock for all it does, so nothing changes here meanwhile. For one place, and calls that are not long at once.
static void look_at_pauses(int me) {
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
}
static void pauses(int me) {
  if (me) return;
  pthread_mutex_lock(&tw_tasks.lock);
  if (!tw_tasks.ready.first) wrong("no other task is ready");
  if (tw_next_pause(TW_TURN, false) != TW_TURN) wrong("somebody looks often at calls, and there is none");
  call(look_at_pauses, me);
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
static void until_somebody_collects(int me) { UNTIL(GET(tw_stopper) || GET(went_on)); }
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
      call(until_somebody_collects, me);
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
static void until_all_rest(int me) { UNTIL(GET(went_on) && all_rest()); }
static void alone(int me) {
  if (me) SET(went_on, 1);
  else call(until_all_rest, me);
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
#ifdef TW_MOST_THREADS
static void until_no_more_can_come(int me) {
  while (!GET(went_on)) {
    if (tw_tasks.worker_count > TW_MOST_THREADS) wrong("there are more threads than there may be");
    if (GET(in_calls) == TW_MOST_THREADS && said_it()) SET(went_on, 1);
    sched_yield();
  }
}
static void limit(int me) { call(until_no_more_can_come, me); }
#else
static void limit(int me) {}
#endif

static const struct {
  const char *name;
  void (*work)(int);
  int tasks;
} cases[] = {{"pipe", pipe_ends, 2}, {"as_many", as_many, PLACES + 1}, {"calculate", calculate, 4}, {"many", many, 40}, {"collects", collects, 2}, {"marks", marks, PLACES + 5}, {"registers", registers, 2}, {"rooms", rooms, 8}, {"between", between, 2}, {"taken_in_a_stop", taken_in_a_stop, 3}, {"deep", deep, 2}, {"dies", dies, 2}, {"pauses", pauses, 2}, {"alone", alone, 2},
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

struct tw_program with_tables(void (*run)(void), tw_ref (*run_task)(tw_ref)); // see without_main in check.py
int main(int argc, char **argv) {
  name = argc > 1 ? argv[1] : "";
  struct tw_program all = with_tables(program, work);
  tw_main(argc, argv, &all);
}
