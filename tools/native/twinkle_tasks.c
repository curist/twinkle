// Tasks, channels, and waiting for time and input. They do what `createTaskScheduler` in
// tools/js_runtime/runtime.mjs does for Wasm, and in the same order, because a program sees the order.
//
// Each task has a stack of its own, also the first one, which runs the top level of the program. The stack
// that the system gave us is only for the loop in `tw_run`: a task that has to wait puts itself in a queue
// and switches to this loop, which switches to the next task that can go on. So nobody runs on a
// stack when it is given back.
//
// Whatever a task needs to go on with is in its `struct task`, which is in one queue at most. The collector
// looks at the `value` of each, at all that channels and results hold, and at the stacks.
//
//   TW_TASK_STATS=1      a variable of the environment: prints at the end how many stacks came from the system, and
//                        what is still remembered
#define _GNU_SOURCE // for the names of the registers in the context of a signal
#include "twinkle.h"
#include "twinkle_processor.h"

#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <sys/mman.h>
#include <sys/ucontext.h>
#include <unistd.h>

#if defined(__has_feature)
#if __has_feature(address_sanitizer)
#define TW_ASAN
#include <sanitizer/common_interface_defs.h>
#endif
#endif

struct queue {
  struct task *first, *last;
};

struct task {
  struct task *next; // in its queue
  int32_t id;
  enum { NOT_STARTED, READY, IN_CHANNEL, FOR_TASK, OUTSIDE, ENDED } state;
  char *stack; // where the usable part starts, or null
  void *place; // where it stopped
  void *sanitizer;
  // The function until the task starts, then what it sends, or what it waited for, and its result in the end.
  tw_ref value;
  bool closed;                      // the channel that it waited for
  const struct tw_failure *failure; // like `value`, if there is none because of an error
  bool asked;                       // whether anybody waited for this one
  struct queue waiting;
  // For those that wait for something outside. In nanoseconds, on the clock of tw_nanoseconds.
  uint64_t since, until;
  uint64_t number; // counts, for those with the same time
  bool pauses;     // only lets the outside have a turn, and goes on without waiting for the time
  bool can_read;
};

static struct queue ready, readers;
static struct task top;     // the top level of the program
static struct task *current; // null while the loop runs
static tw_ref (*call_function)(tw_ref);
static void (*program)(void);
char *tw_stack_start, *tw_stack_end;

// ── Memory ────────────────────────────────────────────────────────────────────────────────

static void *resized(void *old, size_t size) {
  void *p = realloc(old, size);
  if (!p) tw_die("the system has no more memory");
  return p;
}

static void add(struct queue *q, struct task *t) {
  t->next = 0;
  if (q->last) q->last->next = t;
  else q->first = t;
  q->last = t;
}
static struct task *take(struct queue *q) {
  struct task *t = q->first;
  if (t && !(q->first = t->next)) q->last = 0;
  return t;
}
static void take_out(struct queue *q, struct task *t) {
  struct task *before = 0;
  for (struct task *x = q->first; x != t; x = x->next) before = x;
  if (before) before->next = t->next;
  else q->first = t->next;
  if (q->last == t) q->last = before;
}

// Values by the number of a task or channel. The program has only the number, so nothing tells when it has it no
// longer. What can be known without an entry has none, or a program that runs for long would grow.
struct table {
  struct entry {
    int32_t id; // 0 if the entry is free
    void *value;
  } *at;
  uint32_t room, used; // `room` is a power of two, or 0
};

static uint32_t home(const struct table *t, int32_t id) {
  return ((uint32_t)id * 0x9E3779B1u >> 7) & (t->room - 1);
}
static struct entry *find(const struct table *t, int32_t id) {
  if (!t->room) return 0;
  uint32_t i = home(t, id);
  while (t->at[i].id && t->at[i].id != id) i = (i + 1) & (t->room - 1);
  return t->at[i].id ? &t->at[i] : 0;
}
static void put(struct table *t, int32_t id, void *value) {
  uint32_t i = home(t, id);
  while (t->at[i].id) i = (i + 1) & (t->room - 1);
  t->at[i] = (struct entry){id, value};
}
static void move_to(struct table *t, uint32_t room) {
  struct table before = *t;
  t->room = room;
  t->at = resized(0, room * sizeof *t->at);
  memset(t->at, 0, room * sizeof *t->at);
  for (uint32_t i = 0; i < before.room; i++) {
    if (before.at[i].id) put(t, before.at[i].id, before.at[i].value);
  }
  free(before.at);
}
static void insert(struct table *t, int32_t id, void *value) {
  if (t->used >= 1u << 30) tw_die("too many tasks or channels");
  if (2 * (t->used + 1) > t->room) move_to(t, t->room ? 2 * t->room : 16);
  t->used++;
  put(t, id, value);
}
static void forget(struct table *t, int32_t id) {
  struct entry *e = find(t, id);
  if (!e) return;
  // Those behind it move up, as nobody would find them behind a gap.
  uint32_t gap = (uint32_t)(e - t->at), last = t->room - 1;
  for (uint32_t i = (gap + 1) & last; t->at[i].id; i = (i + 1) & last) {
    if (((i - home(t, t->at[i].id)) & last) < ((i - gap) & last)) continue;
    t->at[gap] = t->at[i];
    gap = i;
  }
  t->at[gap] = (struct entry){0, 0};
  t->used--;
  if (t->room > 16 && 8 * t->used < t->room) move_to(t, t->room / 2);
}
#define EACH(e, t) (struct entry *e = (t).at; e < (t).at + (t).room; e++) if (e->id)

static struct table tasks;    // that have not ended, without the top level
static struct table results;  // of those that have, but not if it is what a task without a result ends with
static struct table failures; // of all that failed
static struct table channels; // without those that are closed and empty

static int32_t next_id(int32_t *last) {
  if (*last == INT32_MAX) tw_die("too many tasks or channels");
  return ++*last;
}

// ── Stacks ────────────────────────────────────────────────────────────────────────────────

// Only address space, until it is used. Each task can recurse as deep as on V8, which gives it 128 MB, also
// without optimization, where frames are larger.
#ifndef TW_STACK_SIZE
#define TW_STACK_SIZE ((size_t)1 << 30)
#endif
// Memory below the stack that cannot be touched. It is larger than any frame, so that no function steps
// over it, and a multiple of the page size of every system.
#define GUARD_SIZE ((size_t)16 << 20)
// Linux may give 2 MB at once where so much fits into one piece of address space, which is far too much for most
// tasks. So stacks end in the middle between two such places, and the first half of that comes in small pages.
#define LARGE_PAGE ((size_t)2 << 20)
// So many are kept for the next tasks, if no call went deeper than this. Others go back to the system, with the
// memory that they used, or a program would hold for ever what a deep recursion once needed.
#define KEPT_STACKS 16
#define KEPT_DEPTH ((size_t)256 << 10)

static char *kept[KEPT_STACKS];
static int kept_count;
static uint64_t new_stacks;

static char *get_stack(void) {
  if (kept_count) return kept[--kept_count];
  size_t size = GUARD_SIZE + TW_STACK_SIZE;
  char *from = tw_reserve(size + LARGE_PAGE);
  new_stacks++;
  if (from) {
    size_t before = (LARGE_PAGE + LARGE_PAGE / 2 - (uintptr_t)(from + size) % LARGE_PAGE) % LARGE_PAGE;
    char *guard = from + before;
    if ((!before || !munmap(from, before)) && !munmap(guard + size, LARGE_PAGE - before)
        && !mprotect(guard, GUARD_SIZE, PROT_NONE)) return guard + GUARD_SIZE;
  }
  char message[160];
  snprintf(message, sizeof message, "the system gives no address space for the stack of another task (%u wait)", tasks.used);
  tw_die(tasks.used ? message : "no address space for the stack");
}

// A stack that was not used is full of zeros, and no function leaves so many in a row, except for large arrays.
#ifdef TW_ASAN
__attribute__((no_sanitize("address")))
#endif
static bool was_deep(const char *stack) {
  const uint64_t *words = (const uint64_t *)(stack + TW_STACK_SIZE - KEPT_DEPTH);
  uint64_t any = 0;
  for (int i = 0; i < 64; i++) any |= words[i];
  return any;
}

static void give_back_stack(char *stack) {
  if (kept_count < KEPT_STACKS && !was_deep(stack)) kept[kept_count++] = stack;
  else munmap(stack - GUARD_SIZE, GUARD_SIZE + TW_STACK_SIZE);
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

static void finish(struct task *t) {
  give_back_stack(t->stack);
  t->stack = 0;
  if (t == &top) return;
  // Its result is here until everybody has it.
  if (t->failure) insert(&failures, t->id, (void *)t->failure);
  else if (t->value != tw_i31(0)) insert(&results, t->id, t->value);
  for (struct task *w; (w = take(&t->waiting));) {
    w->value = t->value;
    w->failure = t->failure;
    wake(w);
  }
  forget(&tasks, t->id);
  free(t);
}

static void give_turn(struct task *t) {
  if (t->state == NOT_STARTED) {
    t->stack = get_stack();
    t->place = tw_new_place(t->stack + TW_STACK_SIZE, start_task);
  }
  t->state = READY;
  current = t;
  tw_stack_start = t->stack;
  tw_stack_end = t->stack + TW_STACK_SIZE;
#ifdef TW_ASAN
  __sanitizer_start_switch_fiber(&loop_sanitizer, t->stack, TW_STACK_SIZE);
#endif
  tw_switch(&loop, t->place);
#ifdef TW_ASAN
  __sanitizer_finish_switch_fiber(loop_sanitizer, 0, 0);
#endif
  current = 0;
  tw_stack_start = tw_stack_end = 0;
  if (t->state == ENDED) finish(t);
}

// ── Errors ────────────────────────────────────────────────────────────────────────────────

struct tw_failure {
  uint64_t header; // 0, which no object has
  bool asked;      // whether somebody waited for the task, now or before
  bool exits;      // `proc.exit`, which in a task ends only the task until nobody else is left
  int code;
  size_t length;
  char message[];
};

static _Noreturn void end_program(const struct tw_failure *f) {
  if (f->exits) tw_exit(f->code);
  tw_die_with(f->message, f->length);
}

static bool is_spawned(void) { return current && current != &top; }

// The task that runs has failed. No code of it runs any more, not even `defer`.
static _Noreturn void fail(const char *message, size_t length, bool exits, int code) {
  struct tw_failure *f = resized(0, sizeof *f + length);
  *f = (struct tw_failure){.asked = current->asked, .exits = exits, .code = code, .length = length};
  memcpy(f->message, message, length);
  current->failure = f;
  current->value = 0;
  end_task();
}

_Noreturn void tw_trap(const char *message) { tw_fail(message, strlen(message)); }

_Noreturn void tw_fail(const char *message, size_t length) {
  if (is_spawned()) fail(message, length, false, 0);
  tw_die_with(message, length);
}

_Noreturn void tw_exit_here(int code, const char *message) {
  if (is_spawned()) fail(message, strlen(message), true, code);
  tw_exit(code);
}

static _Noreturn void overflowed(void) { tw_trap("stack overflow"); }

// The function that a signal interrupted does not go on. When the handler returns, `f` runs with another
// stack pointer. No call does this, and each system has its own names for these registers.
static void continue_with(ucontext_t *context, uintptr_t stack_pointer, void (*f)(void)) {
#if defined(__APPLE__) && defined(__aarch64__)
  context->uc_mcontext->__ss.__sp = stack_pointer;
  context->uc_mcontext->__ss.__pc = (uintptr_t)f;
#elif defined(__APPLE__)
  context->uc_mcontext->__ss.__rsp = stack_pointer;
  context->uc_mcontext->__ss.__rip = (uintptr_t)f;
#elif defined(__aarch64__)
  context->uc_mcontext.sp = stack_pointer;
  context->uc_mcontext.pc = (uintptr_t)f;
#else
  context->uc_mcontext.gregs[REG_RSP] = (greg_t)stack_pointer;
  context->uc_mcontext.gregs[REG_RIP] = (greg_t)f;
#endif
}

static void on_fault(int signal, siginfo_t *info, void *context) {
  char *at = info->si_addr;
  if (current && at >= current->stack - GUARD_SIZE && at < current->stack) {
    // An overflow is an error of the task like any other, but this handler can do very little. It has to return:
    // macOS takes whoever leaves in another way to be still in the handler, and ends the program at the
    // next overflow. The stack is empty from now on, since nothing on it runs any more.
    continue_with(context, TW_EMPTY_STACK(tw_stack_end), overflowed);
    return;
  }
  static const char other[] = "error: the program touched memory that it does not have\n";
  if (write(2, other, sizeof other - 1) < 0) {}
  // Runs into the same fault again, now without this handler.
  sigaction(signal, &(struct sigaction){.sa_handler = SIG_DFL}, 0);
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
    struct pollfd input = {.fd = 0, .events = POLLIN};
    int found = reader || ms ? poll(&input, reader ? 1 : 0, ms) : 0;
    if (found < 0 && errno == EINTR) continue;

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
  fprintf(stderr, "stacks from the system: %" PRIu64 ", kept: %d; tasks: %u, results: %u, failures: %u, channels: %u, room: %u\n",
          new_stacks, kept_count, tasks.used, results.used, failures.used, channels.used,
          tasks.room + results.room + failures.room + channels.room);
}

// ── The loop ──────────────────────────────────────────────────────────────────────────────

// Nobody can go on, and nothing from outside will change that.
static _Noreturn void end(void) {
  bool channel = top.state == IN_CHANNEL, task = top.state == FOR_TASK;
  for EACH(e, tasks) {
    channel |= ((struct task *)e->value)->state == IN_CHANNEL;
    task |= ((struct task *)e->value)->state == FOR_TASK;
  }
  if (channel) tw_die("task deadlock: remaining tasks are all blocked on channels/awaits");
  if (task) tw_die("task deadlock: remaining tasks are all blocked awaiting each other");
  // Of several that failed, the one that was started first.
  struct entry *first = 0;
  for EACH(e, failures) {
    if (!((struct tw_failure *)e->value)->asked && (!first || e->id < first->id)) first = e;
  }
  if (first) end_program(first->value);
  tw_exit(0);
}

_Noreturn void tw_run(void (*run_program)(void), tw_ref (*call)(tw_ref)) {
  program = run_program;
  call_function = call;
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
    } else if (sleeper_count || readers.first) {
      outside_first = false;
      look_outside();
    } else {
      end();
    }
  }
}

// ── Tasks ─────────────────────────────────────────────────────────────────────────────────

int32_t tw_task_create(tw_ref function) {
  static int32_t last;
  tw_need_room();
  struct task *t = resized(0, sizeof *t);
  *t = (struct task){.id = next_id(&last), .value = function};
  insert(&tasks, t->id, t);
  add(&ready, t);
  return t->id;
}

// The result, or a failure instead of an object.
tw_ref tw_task_try_await(int32_t id) {
  tw_need_room();
  struct entry *e = find(&tasks, id);
  if (e) {
    struct task *t = e->value;
    t->asked = true;
    current->state = FOR_TASK;
    add(&t->waiting, current);
    end_turn();
    // The task that ends has these for itself.
    tw_ref r = current->failure ? (tw_ref)current->failure : current->value;
    current->failure = 0;
    current->value = 0;
    return r;
  }
  if ((e = find(&failures, id))) {
    struct tw_failure *f = e->value;
    f->asked = true;
    return (tw_ref)f;
  }
  e = find(&results, id);
  return e ? e->value : tw_i31(0);
}

tw_ref tw_task_await(int32_t id) {
  tw_ref r = tw_task_try_await(id);
  if (tw_is_value(r)) return r;
  const struct tw_failure *f = (const void *)r;
  if (is_spawned()) fail(f->message, f->length, f->exits, f->code);
  end_program(f);
}

const char *tw_failure_message(tw_ref r, size_t *length) {
  const struct tw_failure *f = (const void *)r;
  *length = f->length;
  return f->message;
}

// ── Channels ──────────────────────────────────────────────────────────────────────────────

struct channel {
  uint32_t capacity, count, from, room; // `count` values in a ring, which starts at `from`
  tw_ref *values;
  struct queue senders, receivers;
  bool closed;
};

// In place of a value.
static const uint64_t no_value = 0;

int32_t tw_channel_new(int32_t capacity) {
  static int32_t last;
  tw_need_room();
  struct channel *c = resized(0, sizeof *c);
  *c = (struct channel){.capacity = (uint32_t)capacity};
  int32_t id = next_id(&last);
  insert(&channels, id, c);
  return id;
}

static void add_value(struct channel *c, tw_ref v) {
  if (c->count == c->room) {
    uint32_t room = c->room ? 2 * c->room : 4;
    tw_ref *values = resized(0, room * sizeof *values);
    for (uint32_t i = 0; i < c->count; i++) values[i] = c->values[(c->from + i) & (c->room - 1)];
    free(c->values);
    c->values = values;
    c->from = 0;
    c->room = room;
  }
  c->values[(c->from + c->count++) & (c->room - 1)] = v;
}
static tw_ref take_value(struct channel *c) {
  tw_ref v = c->values[c->from];
  c->from = (c->from + 1) & (c->room - 1);
  if (!--c->count && c->room > 64) {
    free(c->values);
    c->values = 0;
    c->room = 0;
  }
  return v;
}

static void answer(struct task *t, bool closed, tw_ref v) {
  t->closed = closed;
  t->value = v;
  wake(t);
}

static void forget_if_drained(int32_t id, struct channel *c) {
  if (!c->closed || c->count) return;
  forget(&channels, id);
  free(c->values);
  free(c);
}

// False if the channel is closed.
bool tw_channel_send(int32_t id, tw_ref v) {
  tw_need_room();
  struct entry *e = find(&channels, id);
  struct channel *c = e ? e->value : 0;
  if (!c || c->closed) return false;
  struct task *receiver = take(&c->receivers);
  if (receiver) {
    answer(receiver, false, v);
    return true;
  }
  if (c->count < c->capacity) {
    add_value(c, v);
    return true;
  }
  current->state = IN_CHANNEL;
  current->value = v;
  add(&c->senders, current);
  end_turn();
  return !current->closed;
}

// The next value, or what is none if the channel is closed and empty.
tw_ref tw_channel_receive(int32_t id) {
  tw_need_room();
  struct entry *e = find(&channels, id);
  if (!e) return (tw_ref)&no_value;
  struct channel *c = e->value;
  struct task *sender;
  if (c->count) {
    tw_ref v = take_value(c);
    // Nobody waits to send into a closed channel.
    if ((sender = take(&c->senders))) {
      add_value(c, sender->value);
      answer(sender, false, 0);
    }
    forget_if_drained(id, c);
    return v;
  }
  if ((sender = take(&c->senders))) {
    tw_ref v = sender->value;
    answer(sender, false, 0);
    return v;
  }
  current->state = IN_CHANNEL;
  add(&c->receivers, current);
  end_turn();
  tw_ref v = current->value;
  current->value = 0;
  return current->closed ? (tw_ref)&no_value : v;
}

void tw_channel_close(int32_t id) {
  tw_need_room();
  struct entry *e = find(&channels, id);
  struct channel *c = e ? e->value : 0;
  if (!c || c->closed) return;
  c->closed = true;
  for (struct task *t; (t = take(&c->receivers));) answer(t, true, 0);
  for (struct task *t; (t = take(&c->senders));) answer(t, true, 0);
  forget_if_drained(id, c);
}

// ── What the collector has to know ────────────────────────────────────────────────────────

static void add_stack_of(const struct task *t, void (*words)(char *, char *)) {
  // One that has not started has no stack, and the collector itself looks at the one in use.
  if (t->stack && t != current) words(t->place, t->stack + TW_STACK_SIZE);
}

void tw_each_task_root(void (*reference)(tw_ref), void (*words)(char *from, char *to)) {
  add_stack_of(&top, words);
  reference(top.value);
  for EACH(e, tasks) {
    const struct task *t = e->value;
    add_stack_of(t, words);
    reference(t->value);
  }
  for EACH(e, results) reference(e->value);
  for EACH(e, channels) {
    const struct channel *c = e->value;
    for (uint32_t i = 0; i < c->count; i++) reference(c->values[(c->from + i) & (c->room - 1)]);
  }
}
