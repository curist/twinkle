// What happens to the range of a stack while other threads want something of it (twinkle_ranges.c), for stack_check.py. Each case stops
// one thread at the moment that matters until another one has done what would do harm there, so nothing depends on who is faster.
//
//   ranges CASE       prints `ok`, or what is wrong
//
// Built with two ranges, four threads and -DTW_CHECK_STOPS. The top level never waits before the end, so nobody else gets its range, and all
// tasks here share the other one.
#include "../twinkle_on_thread.h"
#include "../twinkle_scheduler.h"
#include "../twinkle_turns.h"

#include <sched.h>

#define MATES 6
#define ROUNDS 200

static _Noreturn void wrong(const char *what) {
  fprintf(stderr, "error: %s\n", what);
  _exit(1);
}

#define GET(x) __atomic_load_n(&(x), __ATOMIC_SEQ_CST)
#define SET(x, v) __atomic_store_n(&(x), v, __ATOMIC_SEQ_CST)
#define UNTIL(condition) while (!(condition)) sched_yield()

static const char *name;
static tw_ref gates[MATES], tasks[MATES + 1];
static int parked, went_on, moments;

// For who runs, and has no lock.
static uint32_t in_lines(void) {
  tw_lock_tasks();
  uint32_t count = tw_tasks.in_lines;
  tw_unlock_tasks();
  return count;
}
static bool waits(int mate) {
  tw_lock_tasks();
  const struct task *t = ((struct tw_task *)tasks[mate])->runs;
  bool so = t && t->state == IN_CHANNEL;
  tw_unlock_tasks();
  return so;
}

static tw_ref new_number(int n) {
  tw_ref r = tw_allocate(sizeof(struct tw_bytes) + 8, TW_HEADER(TW_BYTES, 8));
  memcpy(((struct tw_bytes *)r)->at, &n, sizeof n);
  return r;
}
static int number_of(tw_ref r) {
  int n;
  memcpy(&n, ((struct tw_bytes *)r)->at, sizeof n);
  return n;
}
static void start(int n) { tasks[n] = tw_task_create(new_number(n)); }

// ── A wake-up while a stack is copied ─────────────────────────────────────────────────────

// The runtime calls this before it copies anything. The task that is waited for wakes meanwhile, and another thread takes it: then it has to be in
// the line of the range, and must not run.
static bool when_aside;
static void in_the_middle(bool aside) {
  if (GET(moments) != 1 || aside != when_aside) return;
  SET(moments, 2);
  UNTIL(GET(went_on) || GET(tw_tasks.in_lines));
  if (GET(went_on)) wrong("a task runs while its range is used for a copy");
}

static __attribute__((noinline)) void wait_with_numbers(int me) {
  volatile uint64_t own[200];
  for (int i = 0; i < 200; i++) own[i] = (uint64_t)me * 1000 + (uint64_t)i;
  volatile uint64_t *volatile at = own;
  tw_channel_receive(gates[me]);
  __atomic_fetch_add(&went_on, 1, __ATOMIC_SEQ_CST);
  for (int i = 0; i < 200; i++) {
    if (at[i] != (uint64_t)me * 1000 + (uint64_t)i) wrong("a task has lost what was on its stack");
  }
}

static void park(int n) {
  start(n);
  UNTIL(waits(n));
}

// The stack of 0 is copied aside for 1, which starts.
static void out(void) {
  when_aside = true;
  park(0);
  SET(moments, 1);
  start(1);
  UNTIL(GET(moments) == 2);
  tw_channel_close(gates[0]);
  UNTIL(waits(1));
  tw_channel_close(gates[1]);
}
// The stack of 0 is copied back. 1 wants to go on too, and has its own aside.
static void in(void) {
  for (int i = 0; i < 3; i++) park(i);
  SET(moments, 1);
  tw_channel_close(gates[0]);
  UNTIL(GET(moments) == 2);
  tw_channel_close(gates[1]);
  UNTIL(GET(went_on) == 2);
  tw_channel_close(gates[2]);
}

// ── Several that are ready ────────────────────────────────────────────────────────────────

static int turns[MATES * ROUNDS + 1], turn_count;
static uint32_t ended;
static void take_turns(int me) {
  tw_channel_receive(gates[me]);
  UNTIL(GET(went_on));
  for (int i = 0; i < ROUNDS; i++) {
    turns[turn_count++] = me;
    // So the line is as long as it can be.
    UNTIL(in_lines() == MATES - 1 - ended);
    tw_yield();
  }
  ended++;
}
// Each keeps its place in the line, so nobody waits for longer than all others together need for a few turns.
static void fair(void) {
  for (int i = 0; i < MATES; i++) park(i);
  for (int i = 0; i < MATES; i++) tw_channel_close(gates[i]);
  SET(went_on, 1);
  for (int i = 0; i < MATES; i++) tw_task_await(tasks[i]);
  int last[MATES] = {0}, done[MATES] = {0};
  for (int i = 0; i < turn_count; i++) {
    int me = turns[i];
    if (i - last[me] > 3 * MATES) wrong("a task had to wait although others got several turns");
    last[me] = i;
    done[me]++;
  }
  for (int i = 0; i < MATES; i++) {
    if (done[i] != ROUNDS) wrong("turns are missing");
  }
}

// Who is woken while another one runs in its range asks that one to end its turn, and is next.
static void asks(void) {
  park(0);
  start(1);
  UNTIL(GET(moments));
  tw_channel_close(gates[0]);
}
static void is_asked(void) {
  SET(moments, 1);
  UNTIL(in_lines());
  tw_check();
  if (!GET(went_on)) wrong("a turn does not end although another task needs the range");
}

// A call that only ends when the other task of the same range has gone on. With `in_line` that one was woken before the call, and is in the line of the range already.
struct tied {
  bool in_line;
  int found;
};
static void wait_for_other(void *c) {
  struct tied *t = c;
  if (t->in_line) {
    // What the watcher does in two rounds, which may be busy with this too.
    tw_lock_tasks();
    tw_look_at_turns();
    tw_look_at_turns();
    tw_unlock_tasks();
    if (in_lines()) wrong("a task stays in the line of a range that only a call uses");
  } else {
    SET(moments, 1);
    // Whoever needs it takes it.
    UNTIL(GET(went_on) || in_lines());
    if (!GET(went_on)) wrong("a task waits in the line of a range that only a call uses");
  }
  UNTIL(GET(went_on));
  t->found = 4711;
}
static __attribute__((noinline)) void call_waits(bool in_line) {
  volatile uint64_t own[200];
  for (int i = 0; i < 200; i++) own[i] = (uint64_t)i;
  if (in_line) {
    SET(moments, 1);
    UNTIL(in_lines());
  }
  struct tied t = {.in_line = in_line};
  tw_call(wait_for_other, &t);
  if (t.found != 4711) wrong("a task has not got what its call gave");
  for (int i = 0; i < 200; i++) {
    if (own[i] != (uint64_t)i) wrong("a task has lost what was on its stack");
  }
}
// The other way round: whoever waits for a channel has left its range.
static void both_wait(void) {
  park(0);
  start(1);
  UNTIL(waits(1));
  tw_channel_close(gates[0]);
  UNTIL(GET(went_on));
  tw_channel_close(gates[1]);
}

// ── A long turn ───────────────────────────────────────────────────────────────────────────

static int others_ran;
static void stay(void) {
  // Code without a check, which cannot be asked to end its turn. 0 waits for the range, and all others go on.
  UNTIL(GET(others_ran) == 20);
  if (!in_lines()) wrong("the one that waits for the range has gone");
  if (GET(went_on)) wrong("two tasks run in the same range");
}
static void long_turn(void) {
  park(0);
  start(1);
  UNTIL(GET(moments));
  tw_channel_close(gates[0]);
  UNTIL(in_lines());
  tw_ref others[20];
  for (int i = 0; i < 20; i++) others[i] = tw_task_create(new_number(100));
  for (int i = 0; i < 20; i++) tw_task_await(others[i]);
}

static tw_ref work(tw_ref number) {
  int me = number_of(number);
  if (me == 100) __atomic_fetch_add(&others_ran, 1, __ATOMIC_SEQ_CST);
  else if (!strcmp(name, "fair")) take_turns(me);
  else if (!strcmp(name, "long_turn") && me) SET(moments, 1), stay();
  else if (!strcmp(name, "asks") && me) is_asked();
  else if ((!strcmp(name, "call") || !strcmp(name, "line")) && me) call_waits(!strcmp(name, "line"));
  else wait_with_numbers(me);
  return new_number(0);
}

static void program(void) {
  for (int i = 0; i < MATES; i++) gates[i] = tw_channel_new(0);
  if (!strcmp(name, "out") || !strcmp(name, "in")) tw_while_copying = in_the_middle;
  if (!strcmp(name, "out")) out();
  else if (!strcmp(name, "in")) in();
  else if (!strcmp(name, "fair")) fair();
  else if (!strcmp(name, "asks") || !strcmp(name, "call") || !strcmp(name, "line")) asks();
  else if (!strcmp(name, "both_wait")) both_wait();
  else if (!strcmp(name, "long_turn")) long_turn();
  else wrong("no such case");
  for (int i = 0; i < MATES; i++) {
    if (tasks[i]) tw_task_await(tasks[i]);
  }
  puts("ok");
}

int main(int argc, char **argv) {
  name = argc > 1 ? argv[1] : "";
  tw_main(argc, argv, &(struct tw_program){.run = program, .run_task = work});
}
