// Tasks, channels, and waiting for time and input. They do what `createTaskScheduler` in
// tools/js_runtime/runtime.mjs does for Wasm, and in the same order, because a program sees the order.
//
// Each task has a stack of its own, also the first one, which runs the top level of the program, and so has the loop
// in `give_turns`: a task that has to wait puts itself in a queue and switches to this loop, which switches to the
// next task that can go on. So nobody runs on a stack when it is given back. Each stack has a `tw_state` at its end. That
// is why the loop does not stay on the one that the system gave us.
//
// Whatever a task needs to go on with is in its `struct task`, which exists until it ends and is in one queue at
// most. What others can ask for later is in an object that the program holds: `tw_task`, `tw_channel`. When nobody
// can reach one of these any more, the collector frees it with the results and values in it. It
// looks at the tasks that have not ended, with their stacks, and at the errors that nobody has asked for.
//
// Nothing here makes an object between looking at one of these states and changing it: a collection could come in between,
// and with several threads other tasks.
//
//   TW_TASK_STATS=1      a variable of the environment: prints at the end how many stacks came from the system, and
//                        what the scheduler still holds
#define _GNU_SOURCE // for the names of the registers in the context of a signal
#include "twinkle.h"
#include "twinkle_process.h"

#include <poll.h>
#include <signal.h>
#include <sys/mman.h>
#include <sys/ucontext.h>
#include <unistd.h>
#undef errno
#pragma GCC poison errno // tw_errno is the way to it

#if defined(__has_feature)
#if __has_feature(address_sanitizer)
#define TW_ASAN
#include <sanitizer/common_interface_defs.h>
#endif
#endif

struct task {
  struct task *next; // in its queue
  struct task *older, *newer; // of all that have not ended
  uint64_t started;           // counts
  struct tw_task *seen_as;    // what the program has, null for the top level
  enum { NOT_STARTED, READY, IN_CHANNEL, FOR_TASK, OUTSIDE, ENDED } state;
  struct tw_state *stack; // the state at its end, or null
  void *place; // where it stopped
  void *sanitizer;
  // The function until the task starts, then what it sends, or what it waited for, and its result in the end.
  tw_ref value;
  bool closed;                // the channel that it waited for
  struct tw_failure *failure; // like `value`, if there is none because of an error
  struct error *error;        // that it ended with
  bool asked;                 // whether anybody waited for this one
  struct tw_queue waiting;
  // For those that wait for something outside. In nanoseconds, on the clock of tw_nanoseconds.
  uint64_t since, until;
  uint64_t number; // counts, for those with the same time
  bool pauses;     // only lets the outside have a turn, and goes on without waiting for the time
  bool can_read;
  pid_t process; // that it waits for
  int status;
};

// An error before it is an object. The memory is not that of the collector. Behind the message are the `count` addresses
// of its trace.
struct error {
  bool exits;
  int code;
  size_t length, count;
  char message[];
};

static struct tw_queue ready, readers, parents;
static struct task top;     // the top level of the program
// The one that had the last turn, null if it has ended. Like the queues, it belongs to the loop.
static struct task *latest;
// The task that runs, null for the loop.
#define current (TW_STATE->task)
static tw_ref (*call_function)(tw_ref);
static void (*prepare)(void), (*program)(void);

// ── Memory ────────────────────────────────────────────────────────────────────────────────

static void *resized(void *old, size_t size) {
  void *p = realloc(old, size);
  if (!p) tw_die("the system has no more memory");
  return p;
}

static void add(struct tw_queue *q, struct task *t) {
  t->next = 0;
  if (q->last) q->last->next = t;
  else q->first = t;
  q->last = t;
}
static struct task *take(struct tw_queue *q) {
  struct task *t = q->first;
  if (t && !(q->first = t->next)) q->last = 0;
  return t;
}
static void take_out(struct tw_queue *q, struct task *t) {
  struct task *before = 0;
  for (struct task *x = q->first; x != t; x = x->next) before = x;
  if (before) before->next = t->next;
  else q->first = t->next;
  if (q->last == t) q->last = before;
}

// ── Objects ───────────────────────────────────────────────────────────────────────────────

// Of these types, twinkle.h has the ids. The compiler puts them into the table for the collector.
#define NEW(T, ID) ((struct T *)tw_allocate(sizeof(struct T), TW_HEADER(ID, 0)))

static struct tw_values *new_values(uint32_t room) {
  size_t size = sizeof(struct tw_values) + room * sizeof(tw_ref);
  if (room > INT32_MAX) tw_trap("requested new array is too large");
  struct tw_values *values = (struct tw_values *)tw_allocate(size, TW_HEADER(TW_VALUES, room));
  memset(values->at, 0, room * sizeof(tw_ref));
  return values;
}

// ── Tasks that have not ended ─────────────────────────────────────────────────────────────

static struct task *newest; // without the top level
static uint32_t task_count;

static void remember(struct task *t) {
  t->older = newest;
  if (newest) newest->newer = t;
  newest = t;
  task_count++;
}
static void forget(struct task *t) {
  if (t->older) t->older->newer = t->newer;
  if (t->newer) t->newer->older = t->older;
  else newest = t->older;
  task_count--;
}

// ── Stacks ────────────────────────────────────────────────────────────────────────────────

// A stack is at the end of its range (TW_SPAN), with the guard before it. Behind it, a part of the range stays
// without memory: Linux may give 2 MB at once where so much fits into one piece of address space, which is far too much
// for most tasks. So stacks end in the middle between two such places, and the first half of that comes in small pages.
_Static_assert(TW_BEHIND % ((uintptr_t)2 << 20) == (uintptr_t)1 << 20, "a stack ends where a large page does");
// So many are kept for the next tasks, if no call went deeper than this. Others go back to the system, with the
// memory that they used, or a program would hold for ever what a deep recursion once needed.
#define KEPT_STACKS 16
#define KEPT_DEPTH ((size_t)256 << 10)

static struct tw_state *kept[KEPT_STACKS];
static int kept_count;
static uint64_t new_stacks;

// Null if the system has no addresses for it.
static struct tw_state *new_stack(void) {
  // Of so many addresses, some TW_SPAN start at a multiple of it. The others go back.
  size_t most = 2 * TW_SPAN;
  char *from = mmap(0, most, PROT_NONE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
  if (from == MAP_FAILED) return 0;
  char *range = (char *)(((uintptr_t)from + TW_SPAN - 1) & -TW_SPAN), *end = from + most;
  // If both halves would do: some systems go up and others go down, and there should be no hole between two stacks, which
  // nobody could use. Then the parts of both that cannot be touched are also only one piece for the system.
  static char *last;
  if (range == from && end == last) range += TW_SPAN;
  if (range > from && munmap(from, (size_t)(range - from))) return 0;
  if (end > range + TW_SPAN && munmap(range + TW_SPAN, (size_t)(end - range - TW_SPAN))) return 0;
  last = range;
  struct tw_state *stack = (struct tw_state *)(range + TW_SPAN - TW_BEHIND) - 1;
  return mprotect(tw_start_of_stack(stack), TW_STACK_SIZE, PROT_READ | PROT_WRITE) ? 0 : stack;
}

static struct tw_state *get_stack(void) {
  if (kept_count) return kept[--kept_count];
  new_stacks++;
  struct tw_state *stack = new_stack();
  if (stack) return stack;
  char message[160];
  snprintf(message, sizeof message, "the system gives no address space for the stack of another task (%u wait)", task_count);
  tw_die(task_count ? message : "no address space for the stack");
}

// A stack that was not used is full of zeros, and no function leaves so many in a row, except for large arrays.
#ifdef TW_ASAN
__attribute__((no_sanitize("address")))
#endif
static bool was_deep(const struct tw_state *stack) {
  const uint64_t *words = (const uint64_t *)((const char *)(stack + 1) - KEPT_DEPTH);
  uint64_t any = 0;
  for (int i = 0; i < 64; i++) any |= words[i];
  return any;
}

static void give_back_stack(struct tw_state *stack) {
  if (kept_count < KEPT_STACKS && !was_deep(stack)) kept[kept_count++] = stack;
  else munmap((void *)((uintptr_t)stack & -TW_SPAN), TW_SPAN);
}

// ── Turns ─────────────────────────────────────────────────────────────────────────────────

// Where the loop stopped.
static void *loop;

#ifdef TW_ASAN
static void *loop_sanitizer;
static const void *loop_stack;
static size_t loop_stack_size;
#endif

// Lets the loop go on. Comes back when the task gets another turn, and never if it has ended.
static void end_turn(void) {
  struct task *me = current;
#ifdef TW_ASAN
  __sanitizer_start_switch_fiber(me->state == ENDED ? 0 : &me->sanitizer, loop_stack, loop_stack_size);
#endif
  tw_switch(&me->place, loop);
#ifdef TW_ASAN
  __sanitizer_finish_switch_fiber(me->sanitizer, 0, 0);
#endif
}

static _Noreturn void end_task(void) {
  current->state = ENDED;
  end_turn();
  __builtin_unreachable();
}

static void start_task(void) {
#ifdef TW_ASAN
  __sanitizer_finish_switch_fiber(0, &loop_stack, &loop_stack_size);
#endif
  if (current == &top) {
    program();
  } else {
    tw_ref function = current->value;
    current->value = 0;
    current->value = call_function(function);
  }
  end_task();
}

static void wake(struct task *t) {
  t->state = READY;
  add(&ready, t);
}

// The errors that nobody has asked for yet, because the first of them is reported in the end. Other entries stay
// until the next collection. `of` is null when the program cannot reach the task any more.
static struct unasked {
  struct tw_failure *failure;
  struct tw_task *of;
} *unasked;
static size_t unasked_count, unasked_room;

static void add_unasked(struct tw_failure *failure, struct tw_task *of) {
  if (unasked_count == unasked_room) {
    unasked_room = unasked_room ? 2 * unasked_room : 16;
    unasked = resized(unasked, unasked_room * sizeof *unasked);
  }
  unasked[unasked_count++] = (struct unasked){failure, of};
}

// After marking. Nobody will ask for the error of a task that is gone, so of these only the one that was started
// first can still be reported.
void tw_forget_failures(bool (*is_alive)(tw_ref)) {
  struct tw_failure *first = 0;
  for (size_t i = 0; i < unasked_count; i++) {
    struct unasked *u = &unasked[i];
    if (u->of && !is_alive((tw_ref)u->of)) u->of = 0;
    if (!u->of && !u->failure->asked && (!first || u->failure->started < first->started)) first = u->failure;
  }
  size_t left = 0;
  for (size_t i = 0; i < unasked_count; i++) {
    if (unasked[i].of ? !unasked[i].failure->asked : unasked[i].failure == first) unasked[left++] = unasked[i];
  }
  unasked_count = left;
  if (unasked_room > 16 && 8 * left < unasked_room) {
    unasked_room = left > 8 ? 2 * left : 16;
    unasked = resized(unasked, unasked_room * sizeof *unasked);
  }
}

// Makes `t->failure`.
static void make_failure(struct task *t) {
  const struct error *e = t->error;
  size_t bytes = e->length + e->count * sizeof(uint64_t);
  t->value = tw_allocate((sizeof(struct tw_bytes) + bytes + 7) & ~(size_t)7, TW_HEADER(TW_BYTES, bytes));
  memcpy(((struct tw_bytes *)t->value)->at, e->message, bytes);
  struct tw_failure *f = NEW(tw_failure, TW_FAILURE);
  f->message = t->value;
  f->length = (uint32_t)e->length;
  f->started = t->started;
  f->code = e->code;
  f->exits = e->exits;
  f->asked = t->asked;
  t->failure = f;
  t->value = 0;
  free(t->error);
}

static void finish(struct task *t) {
  give_back_stack(t->stack);
  t->stack = 0;
  if (t == &top) return;
  if (t->error) make_failure(t);
  struct tw_task *seen_as = t->seen_as;
  seen_as->runs = 0;
  seen_as->failure = t->failure;
  seen_as->result = t->value;
  if (t->failure && !t->failure->asked) add_unasked(t->failure, seen_as);
  for (struct task *w; (w = take(&t->waiting));) {
    w->value = t->value;
    w->failure = t->failure;
    wake(w);
  }
  forget(t);
  free(t);
}

static void give_turn(struct task *t) {
  if (t->state == NOT_STARTED) {
    t->stack = get_stack();
    t->stack->task = t;
    t->place = tw_new_place((char *)t->stack, start_task);
  }
  t->state = READY;
  // The thread goes on there, with the room that it has for objects.
  t->stack->ranges = TW_STATE->ranges;
#ifdef TW_ASAN
  __sanitizer_start_switch_fiber(&loop_sanitizer, tw_start_of_stack(t->stack), TW_STACK_SIZE);
#endif
  tw_switch(&loop, t->place);
#ifdef TW_ASAN
  __sanitizer_finish_switch_fiber(loop_sanitizer, 0, 0);
#endif
  TW_STATE->ranges = t->stack->ranges;
  latest = t->state == ENDED ? 0 : t;
  if (t->state == ENDED) finish(t);
}

// ── Errors ────────────────────────────────────────────────────────────────────────────────

// Of an error that was an object. It keeps the place where it happened, whoever waited for the task.
static struct tw_trace trace_of(const struct tw_failure *f) {
  size_t size = (size_t)TW_LENGTH(f->message) - f->length;
  struct tw_trace trace = {.count = size / sizeof *trace.at};
  memcpy(trace.at, ((const struct tw_bytes *)f->message)->at + f->length, size);
  return trace;
}

static _Noreturn void end_program(const struct tw_failure *f) {
  if (f->exits) tw_exit(f->code);
  struct tw_trace trace = trace_of(f);
  tw_end_with(((const struct tw_bytes *)f->message)->at, f->length, &trace);
}

static bool is_spawned(void) { return current && current != &top; }

// The task that runs has failed. No code of it runs any more, not even `defer`. There may be little left of the stack, too
// little for a collection, so the loop makes the object for the program.
static _Noreturn void fail(const char *message, size_t length, const struct tw_trace *trace, bool exits, int code) {
  size_t size = trace->count * sizeof *trace->at;
  if (length > INT32_MAX - size) length = INT32_MAX - size;
  struct error *e = resized(0, sizeof *e + length + size);
  *e = (struct error){.length = length, .count = trace->count, .exits = exits, .code = code};
  memcpy(e->message, message, length);
  memcpy(e->message + length, trace->at, size);
  current->error = e;
  end_task();
}

_Noreturn void tw_trap(const char *message) { tw_fail(message, strlen(message)); }

static _Noreturn void fail_with(const char *message, size_t length, const struct tw_trace *trace) {
  if (is_spawned()) fail(message, length, trace, false, 0);
  tw_end_with(message, length, trace);
}

_Noreturn void tw_fail(const char *message, size_t length) {
  struct tw_trace trace;
  tw_trace_calls(&trace, __builtin_frame_address(0), TW_STATE);
  fail_with(message, length, &trace);
}

_Noreturn void tw_exit_here(int code, const char *message) {
  if (is_spawned()) fail(message, strlen(message), &(struct tw_trace){0}, true, code);
  tw_exit(code);
}

// The handler left the trace at the start of the stack.
static _Noreturn void overflowed(void) {
  fail_with("stack overflow", strlen("stack overflow"), (const struct tw_trace *)tw_start_of_stack(TW_STATE));
}

// The function that a signal interrupted does not go on. When the handler returns, `f` runs with another
// stack pointer. No call does this, and each system has its own names for these registers.
#if defined(__APPLE__) && defined(__aarch64__)
#define STACK_POINTER(context) (context)->uc_mcontext->__ss.__sp
#define NEXT_INSTRUCTION(context) (context)->uc_mcontext->__ss.__pc
#elif defined(__APPLE__)
#define STACK_POINTER(context) (context)->uc_mcontext->__ss.__rsp
#define NEXT_INSTRUCTION(context) (context)->uc_mcontext->__ss.__rip
#elif defined(__aarch64__)
#define STACK_POINTER(context) (context)->uc_mcontext.sp
#define NEXT_INSTRUCTION(context) (context)->uc_mcontext.pc
#else
#define STACK_POINTER(context) (context)->uc_mcontext.gregs[REG_RSP]
#define NEXT_INSTRUCTION(context) (context)->uc_mcontext.gregs[REG_RIP]
#endif
static void continue_with(ucontext_t *context, uintptr_t stack_pointer, void (*f)(void)) {
  STACK_POINTER(context) = stack_pointer;
  NEXT_INSTRUCTION(context) = (uintptr_t)f;
}

static void on_fault(int signal, siginfo_t *info, void *context) {
  // The handler has a stack of its own, without a state. Whom it interrupted is found from that one's stack pointer, which can be
  // in the guard already. That is in the same range.
  uintptr_t range = (uintptr_t)STACK_POINTER((ucontext_t *)context) & -TW_SPAN;
  struct tw_state *stack = (struct tw_state *)(range + TW_SPAN - TW_BEHIND) - 1;
  uintptr_t at = (uintptr_t)info->si_addr;
  if (tw_report.message) {
    // While an error is shown. Without its trace it still says something.
    continue_with(context, TW_EMPTY_STACK(stack), tw_report_plainly);
    return;
  }
  if (at >= range && at < (uintptr_t)tw_start_of_stack(stack) && stack->task) {
    // An overflow is an error of the task like any other, but this handler can do very little. It has to return:
    // macOS takes whoever leaves in another way to be still in the handler, and ends the program at the
    // next overflow. The stack is empty from now on, since nothing on it runs any more.
    // The trace goes where it ran out, which nobody reaches again so soon.
    struct tw_trace trace;
    tw_trace_overflow(&trace, context, stack);
    memcpy(tw_start_of_stack(stack), &trace, sizeof trace);
    continue_with(context, TW_EMPTY_STACK(stack), overflowed);
    return;
  }
  static const char other[] = "error: the program touched memory that it does not have\n";
  if (write(2, other, sizeof other - 1) < 0) {}
  // Runs into the same fault again, now without this handler.
  sigaction(signal, &(struct sigaction){.sa_handler = SIG_DFL}, 0);
}

static void (*last_function)(void);
static void start_last_function(void) {
#ifdef TW_ASAN
  __sanitizer_finish_switch_fiber(0, 0, 0);
#endif
  last_function();
}

_Noreturn void tw_run_on_new_stack(void (*f)(void)) {
  last_function = f;
  struct tw_state *stack = get_stack();
  *stack = (struct tw_state){0}; // that of a task that used it before
#ifdef TW_ASAN
  __sanitizer_start_switch_fiber(0, tw_start_of_stack(stack), TW_STACK_SIZE);
#endif
  void *here;
  tw_switch(&here, tw_new_place((char *)stack, start_last_function));
  __builtin_unreachable();
}

// ── Time and input ────────────────────────────────────────────────────────────────────────

#define NEVER UINT64_MAX
#define MS ((uint64_t)1000000)

// Those that wait for a time: a heap, whose first one is due next.
static struct task **sleepers;
static uint32_t sleeper_count, sleeper_room;
static uint64_t last_number;
// Whether the outside comes before those that are ready.
static bool outside_first;

static bool is_before(const struct task *a, const struct task *b) {
  return a->until != b->until ? a->until < b->until : a->number < b->number;
}
static void add_sleeper(struct task *t) {
  if (sleeper_count == sleeper_room) {
    sleeper_room = sleeper_room ? 2 * sleeper_room : 16;
    sleepers = resized(sleepers, sleeper_room * sizeof *sleepers);
  }
  uint32_t i = sleeper_count++;
  for (; i && is_before(t, sleepers[(i - 1) / 2]); i = (i - 1) / 2) sleepers[i] = sleepers[(i - 1) / 2];
  sleepers[i] = t;
}
static struct task *take_sleeper(void) {
  struct task *first = sleepers[0], *last = sleepers[--sleeper_count];
  uint32_t i = 0;
  for (uint32_t child; (child = 2 * i + 1) < sleeper_count; i = child) {
    if (child + 1 < sleeper_count && is_before(sleepers[child + 1], sleepers[child])) child++;
    if (!is_before(sleepers[child], last)) break;
    sleepers[i] = sleepers[child];
  }
  sleepers[i] = last;
  return first;
}

static uint64_t in_ms(uint64_t now, int64_t ms) {
  return (uint64_t)ms > (NEVER - now) / MS ? NEVER : now + (uint64_t)ms * MS;
}

// The task that runs will wait for something outside.
static void set_time(uint64_t until) {
  current->state = OUTSIDE;
  current->since = tw_nanoseconds();
  current->until = until;
  current->number = ++last_number;
}

void tw_sleep(int64_t ms) {
  // JavaScript has no shorter time, and so no difference between 0 and 1.
  tw_need_room();
  set_time(in_ms(tw_nanoseconds(), ms < 1 ? 1 : ms));
  current->pauses = false;
  add_sleeper(current);
  end_turn();
}

void tw_yield(void) {
  static uint64_t last_pause;
  tw_need_room();
  uint64_t now = tw_nanoseconds();
  if (now - last_pause < 4 * MS) {
    wake(current);
  } else {
    // Tasks that never stop to yield would keep the others from time and input.
    last_pause = now;
    set_time(now + MS);
    current->pauses = true;
    add_sleeper(current);
    outside_first = true;
  }
  end_turn();
}

// False if nothing came in time. A negative time is no limit.
bool tw_wait_for_input(int64_t ms) {
  tw_need_room();
  set_time(ms < 0 ? NEVER : in_ms(tw_nanoseconds(), ms));
  add(&readers, current);
  end_turn();
  return current->can_read;
}

// Only for one that runs, or has ended without anybody asking.
int tw_wait_for_process(pid_t process) {
  tw_need_room();
  if (tw_process_has_ended(process, &current->status)) return current->status;
  set_time(NEVER);
  current->process = process;
  add(&parents, current);
  end_turn();
  return current->status;
}
static bool wake_parents(void) {
  bool any = false;
  for (struct task *t = parents.first, *next; t; t = next) {
    next = t->next;
    if (!tw_process_has_ended(t->process, &t->status)) continue;
    take_out(&parents, t);
    wake(t);
    any = true;
  }
  return any;
}

// Waits until something has happened outside and wakes one task for it: who waited longest. The next
// one has to wait until those that are ready have had their turn, as in JavaScript.
static void look_outside(void) {
  fflush(stdout);
  for (;;) {
    struct task *sleeper = sleeper_count ? sleepers[0] : 0, *reader = readers.first, *late = reader;
    for (struct task *t = reader; t; t = t->next) if (t->until < late->until) late = t;
    uint64_t now = tw_nanoseconds(), next = NEVER;
    if (sleeper) next = sleeper->pauses ? now : sleeper->until;
    if (late && late->until < next) next = late->until;

    // A little longer rather than a little shorter.
    uint64_t left = next > now ? (next - now + MS - 1) / MS : 0;
    int ms = next == NEVER ? -1 : left > INT32_MAX ? INT32_MAX : (int)left;
    struct pollfd fds[] = {{.fd = reader ? 0 : -1, .events = POLLIN},
                           {.fd = parents.first ? tw_ended_processes() : -1, .events = POLLIN}};
    int answers = reader || parents.first || ms ? poll(fds, 2, ms) : 0;
    if (answers < 0 && tw_errno() == EINTR) continue;
    bool found = fds[0].revents;
    if (fds[1].revents) {
      tw_forget_ended_processes();
      if (wake_parents()) return;
    }

    now = tw_nanoseconds();
    if (sleeper && !sleeper->pauses && sleeper->until > now) sleeper = 0;
    if (late && late->until > now) late = 0;
    if (late && sleeper && sleeper->until < late->until) late = 0;
    uint64_t due = late ? late->until : sleeper ? sleeper->until : NEVER;
    // Any answer but this one means that reading will tell more, also an error.
    if (found && reader->since <= due) {
      reader->can_read = true;
      wake(take(&readers));
    } else if (late) {
      late->can_read = false;
      take_out(&readers, late);
      wake(late);
    } else if (sleeper) {
      wake(take_sleeper());
    } else {
      continue;
    }
    return;
  }
}

void tw_end_tasks(void) {
  char *on = getenv("TW_TASK_STATS");
  if (!on || !strcmp(on, "0")) return;
  fprintf(stderr, "stacks from the system: %" PRIu64 ", kept: %d; tasks: %u, failures: %zu\n", new_stacks, kept_count,
          task_count, unasked_count);
}

// ── The loop ──────────────────────────────────────────────────────────────────────────────

// The error has the trace of whoever was the last to wait, if it was not the end of a task that left the others
// without help.
static _Noreturn void deadlock(const char *message) {
  struct tw_trace trace = {0};
  if (latest) tw_trace_calls(&trace, TW_FRAME_OF_PLACE(latest->place), latest->stack);
  tw_end_with(message, strlen(message), &trace);
}

// Nobody can go on, and nothing from outside will change that.
static _Noreturn void end(void) {
  bool channel = top.state == IN_CHANNEL, task = top.state == FOR_TASK;
  for (const struct task *t = newest; t; t = t->older) {
    channel |= t->state == IN_CHANNEL;
    task |= t->state == FOR_TASK;
  }
  if (channel) deadlock("task deadlock: remaining tasks are all blocked on channels/awaits");
  if (task) deadlock("task deadlock: remaining tasks are all blocked awaiting each other");
  // Of several that failed, the one that was started first.
  const struct tw_failure *first = 0;
  for (size_t i = 0; i < unasked_count; i++) {
    const struct tw_failure *f = unasked[i].failure;
    if (!f->asked && (!first || f->started < first->started)) first = f;
  }
  if (first) end_program(first);
  tw_exit(0);
}

static _Noreturn void give_turns(void) {
#ifdef TW_ASAN
  __sanitizer_finish_switch_fiber(0, 0, 0);
#endif
  prepare();
#ifndef TW_ASAN
  size_t size = (size_t)64 << 10;
  char *stack = tw_reserve(size);
  if (!stack || sigaltstack(&(stack_t){.ss_sp = stack, .ss_size = size}, 0)) tw_die("no stack for the handler of faults");
  struct sigaction action = {.sa_sigaction = on_fault, .sa_flags = SA_SIGINFO | SA_ONSTACK};
  sigaction(SIGSEGV, &action, 0);
  sigaction(SIGBUS, &action, 0);
#endif
  add(&ready, &top);
  for (;;) {
    if (ready.first && !outside_first) {
      give_turn(take(&ready));
    } else if (sleeper_count || readers.first || parents.first) {
      outside_first = false;
      look_outside();
    } else {
      end();
    }
  }
}

_Noreturn void tw_run(void (*first)(void), void (*run_program)(void), tw_ref (*call)(tw_ref)) {
  prepare = first;
  program = run_program;
  call_function = call;
  struct tw_state *stack = new_stack();
  if (!stack) {
    // All else needs a stack with a state.
    fputs("error: no address space for the stack\n", stderr);
    _exit(1);
  }
#ifdef TW_ASAN
  __sanitizer_start_switch_fiber(0, tw_start_of_stack(stack), TW_STACK_SIZE);
#endif
  void *never;
  tw_switch(&never, tw_new_place((char *)stack, give_turns));
  __builtin_unreachable();
}

// ── Tasks ─────────────────────────────────────────────────────────────────────────────────

tw_ref tw_task_create(tw_ref function) {
  static uint64_t last;
  tw_need_room();
  struct tw_task *seen_as = NEW(tw_task, TW_TASK);
  struct task *t = resized(0, sizeof *t);
  *t = (struct task){.started = ++last, .seen_as = seen_as, .value = function};
  seen_as->runs = t;
  seen_as->failure = 0;
  seen_as->result = 0;
  remember(t);
  add(&ready, t);
  return (tw_ref)seen_as;
}

// The result, or a failure instead of an object.
tw_ref tw_task_try_await(tw_ref r) {
  tw_need_room();
  struct tw_task *seen_as = (struct tw_task *)r;
  if (seen_as->runs) {
    struct task *t = seen_as->runs;
    t->asked = true;
    current->state = FOR_TASK;
    add(&t->waiting, current);
    end_turn();
    // The task that ends has these for itself.
    tw_ref found = current->failure ? (tw_ref)current->failure : current->value;
    current->failure = 0;
    current->value = 0;
    return found;
  }
  if (seen_as->failure) {
    seen_as->failure->asked = true;
    return (tw_ref)seen_as->failure;
  }
  return seen_as->result;
}

tw_ref tw_task_await(tw_ref task) {
  tw_ref r = tw_task_try_await(task);
  if (tw_is_value(r)) return r;
  const struct tw_failure *f = (const void *)r;
  struct tw_trace trace = trace_of(f);
  if (is_spawned()) fail(((const struct tw_bytes *)f->message)->at, f->length, &trace, f->exits, f->code);
  end_program(f);
}

// ── Channels ──────────────────────────────────────────────────────────────────────────────

// In place of a value.
static const uint64_t no_value = 0;

tw_ref tw_channel_new(int32_t capacity) {
  tw_need_room();
  struct tw_channel *c = NEW(tw_channel, TW_CHANNEL);
  uint64_t header = c->header;
  *c = (struct tw_channel){.header = header, .capacity = (uint32_t)capacity};
  return (tw_ref)c;
}

static uint32_t room_of(const struct tw_channel *c) { return c->values ? (uint32_t)TW_LENGTH(c->values) : 0; }

// A larger ring. This makes an object, so whoever calls it looks at the channel again afterwards.
static __attribute__((noinline)) void make_room(struct tw_channel *c) {
  uint32_t before = room_of(c);
  struct tw_values *values = new_values(before ? 2 * before : 4);
  if (room_of(c) != before) return;
  for (uint32_t i = 0; i < c->count; i++) values->at[i] = c->values->at[(c->from + i) & (before - 1)];
  c->values = values;
  c->from = 0;
}
// Only if there is room.
static void add_value(struct tw_channel *c, tw_ref v) {
  c->values->at[(c->from + c->count++) & (room_of(c) - 1)] = v;
}
static tw_ref take_value(struct tw_channel *c) {
  tw_ref v = c->values->at[c->from];
  c->values->at[c->from] = 0;
  c->from = (c->from + 1) & (room_of(c) - 1);
  c->count--;
  return v;
}

static void answer(struct task *t, bool closed, tw_ref v) {
  t->closed = closed;
  t->value = v;
  wake(t);
}

// A function of its own, so that a value that waits is on no stack and only in `current`.
static __attribute__((noinline)) bool wait_to_send(struct tw_channel *c, tw_ref v) {
  current->state = IN_CHANNEL;
  current->value = v;
  add(&c->senders, current);
  end_turn();
  return !current->closed;
}

// False if the channel is closed.
bool tw_channel_send(tw_ref r, tw_ref v) {
  tw_need_room();
  struct tw_channel *c = (struct tw_channel *)r;
  for (;;) {
    if (c->closed) return false;
    struct task *receiver = take(&c->receivers);
    if (receiver) {
      answer(receiver, false, v);
      return true;
    }
    if (c->count == c->capacity) break;
    if (c->count < room_of(c)) {
      add_value(c, v);
      return true;
    }
    make_room(c);
  }
  return wait_to_send(c, v);
}

// The next value, or what is none if the channel is closed and empty.
tw_ref tw_channel_receive(tw_ref r) {
  tw_need_room();
  struct tw_channel *c = (struct tw_channel *)r;
  struct task *sender;
  if (c->count) {
    tw_ref v = take_value(c);
    // Nobody waits to send into a closed channel.
    if ((sender = take(&c->senders))) {
      add_value(c, sender->value);
      answer(sender, false, 0);
    }
    // One that was long once is not kept for ever.
    if (!c->count && room_of(c) > 64) c->values = 0;
    return v;
  }
  if ((sender = take(&c->senders))) {
    tw_ref v = sender->value;
    answer(sender, false, 0);
    return v;
  }
  if (c->closed) return (tw_ref)&no_value;
  current->state = IN_CHANNEL;
  add(&c->receivers, current);
  end_turn();
  tw_ref v = current->value;
  current->value = 0;
  return current->closed ? (tw_ref)&no_value : v;
}

void tw_channel_close(tw_ref r) {
  tw_need_room();
  struct tw_channel *c = (struct tw_channel *)r;
  if (c->closed) return;
  c->closed = true;
  for (struct task *t; (t = take(&c->receivers));) answer(t, true, 0);
  for (struct task *t; (t = take(&c->senders));) answer(t, true, 0);
}

// ── What the collector has to know ────────────────────────────────────────────────────────

static void add_stack_of(const struct task *t, void (*words)(char *, char *)) {
  // One that has not started has no stack, and the collector itself looks at the one in use.
  if (t->stack && t != current) words(t->place, (char *)t->stack);
}

static void look_at(const struct task *t, void (*reference)(tw_ref), void (*words)(char *, char *)) {
  add_stack_of(t, words);
  reference(t->value);
  reference((tw_ref)t->failure);
  reference((tw_ref)t->seen_as);
}

void tw_each_task_root(void (*reference)(tw_ref), void (*words)(char *from, char *to)) {
  look_at(&top, reference, words);
  for (const struct task *t = newest; t; t = t->older) look_at(t, reference, words);
  for (size_t i = 0; i < unasked_count; i++) reference((tw_ref)unasked[i].failure);
}
