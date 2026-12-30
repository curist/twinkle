// The loop that gives turns to tasks. Each task has a stack of its own, also the first one, which runs the top level of the
// program, and so has the loop: a task that has to wait puts itself in a queue and switches to this loop, which switches to the
// next task that can go on. So nobody runs on a stack when it is given back. Each stack has a `tw_state` at its end. That
// is why the loop does not stay on the one that the system gave us.
#include "twinkle_scheduler.h"
#include "twinkle_turns.h"
#include "twinkle_wait.h"

#include <unistd.h>

struct tw_tasks tw_tasks;
static struct tw_thread first_thread;
// Set once, before the first task.
static tw_ref (*call_function)(tw_ref);
static void (*prepare)(void), (*program)(void);

// ── Turns ─────────────────────────────────────────────────────────────────────────────────

_Noreturn void tw_end_task(void) {
  current->state = ENDED;
  end_turn();
  __builtin_unreachable();
}

static void start_task(void) {
#ifdef TW_ASAN
  __sanitizer_finish_switch_fiber(0, &TW_STATE->room.thread->loop_stack, &TW_STATE->room.thread->loop_stack_size);
#endif
  if (current == &tw_tasks.top) {
    program();
  } else {
    tw_ref function = current->value;
    current->value = 0;
    current->value = call_function(function);
    TW_NOW_SHARED(current->value);
  }
  tw_end_task();
}

static void finish(struct task *t) {
  tw_give_back_stack(t->stack);
  t->stack = t->place = 0;
  if (t == &tw_tasks.top) return;
  if (t->error) tw_make_failure(t);
  struct tw_task *seen_as = t->seen_as;
  seen_as->runs = 0;
  seen_as->failure = t->failure;
  seen_as->result = t->value;
  if (t->failure && !t->failure->asked) tw_add_unasked(t->failure, seen_as);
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
    t->stack = tw_get_stack();
    t->stack->task = t;
    t->stack->cells_in_update = 0; // a task that failed left its own
    t->place = tw_new_place((char *)t->stack, start_task);
  }
  t->state = READY;
  tw_turn_begins(t->stack);
  tw_take_along(TW_STATE, t->stack);
  void *place = t->place;
  t->place = 0;
#ifdef TW_ASAN
  __sanitizer_start_switch_fiber(&TW_STATE->room.thread->loop_sanitizer, tw_start_of_stack(t->stack), TW_STACK_SIZE);
#endif
  tw_switch(&TW_STATE->room.thread->loop, place);
#ifdef TW_ASAN
  __sanitizer_finish_switch_fiber(TW_STATE->room.thread->loop_sanitizer, 0, 0);
#endif
  tw_turn_ends();
  tw_take_along(t->stack, TW_STATE);
  tw_tasks.latest = t->state == ENDED ? 0 : t;
  if (t->state == ENDED) finish(t);
}

// ── For twinkle_wait.c ────────────────────────────────────────────────────────────────────

bool tw_outside_first;
bool (*tw_look_outside)(void);
bool (*tw_pause)(void);
struct task *tw_task_that_runs(void) { return current; }
void tw_park(void) {
  current->state = OUTSIDE;
  end_turn();
}
void tw_wake(struct task *t) { wake(t); }

void tw_let_others_go(void) {
  if (tw_pause && tw_pause()) return;
  if (tw_tasks.ready.first) {
    wake(current);
    end_turn();
  } else {
    tw_turn_begins(TW_STATE);
  }
}

void tw_end_tasks(void) {
  char *on = getenv("TW_TASK_STATS");
  if (!on || !strcmp(on, "0")) return;
  fprintf(stderr, "stacks from the system: %" PRIu64 ", kept: %d; tasks: %u, failures: %zu\n", tw_tasks.new_stacks, tw_tasks.kept_count,
          tw_tasks.count, tw_tasks.unasked_count);
}

// ── The loop ──────────────────────────────────────────────────────────────────────────────

// The error has the trace of whoever was the last to wait, if it was not the end of a task that left the others
// without help.
static _Noreturn void deadlock(const char *message) {
  struct tw_trace trace = {0};
  if (tw_tasks.latest) tw_trace_calls(&trace, TW_FRAME_OF_PLACE(tw_tasks.latest->place), tw_tasks.latest->stack);
  tw_end_with(message, strlen(message), &trace);
}

// Nobody can go on, and nothing from outside will change that.
static _Noreturn void end(void) {
  bool channel = tw_tasks.top.state == IN_CHANNEL, task = tw_tasks.top.state == FOR_TASK;
  for (const struct task *t = tw_tasks.newest; t; t = t->older) {
    channel |= t->state == IN_CHANNEL;
    task |= t->state == FOR_TASK;
  }
  if (channel) deadlock("task deadlock: remaining tasks are all blocked on channels/awaits");
  if (task) deadlock("task deadlock: remaining tasks are all blocked awaiting each other");
  // Of several that failed, the one that was started first.
  const struct tw_failure *first = 0;
  for (size_t i = 0; i < tw_tasks.unasked_count; i++) {
    const struct tw_failure *f = tw_tasks.unasked[i].failure;
    if (!f->asked && (!first || f->started < first->started)) first = f;
  }
  if (first) tw_end_program(first);
  tw_exit(0);
}

// The one that has been ready for longest, or any of some with a seed. But never the last one of several: that may have ended
// its turn just now, for the sake of the others.
static struct task *take_next(void) {
  struct task *before = 0, *t = tw_tasks.ready.first;
  for (uint32_t i = tw_any_of(8); i && t->next && t->next->next; i--) t = (before = t)->next;
  if (!before) return take(&tw_tasks.ready);
  before->next = t->next;
  return t;
}

static _Noreturn void give_turns(void) {
#ifdef TW_ASAN
  __sanitizer_finish_switch_fiber(0, 0, 0);
#endif
  prepare();
  tw_thread_begins(&first_thread);
  tw_prepare_turns();
  tw_handle_faults();
  add(&tw_tasks.ready, &tw_tasks.top);
  for (;;) {
    if (tw_tasks.ready.first && !tw_outside_first) {
      give_turn(take_next());
    } else if (!tw_look_outside || !tw_look_outside()) {
      end();
    }
  }
}

_Noreturn void tw_run(void (*first)(void), void (*run_program)(void), tw_ref (*call)(tw_ref)) {
  prepare = first;
  program = run_program;
  call_function = call;
  struct tw_state *stack = tw_new_stack();
  if (!stack) {
    // All else needs a stack with a state.
    fputs("error: no address space for the stack\n", stderr);
    _exit(1);
  }
  stack->room.thread = &first_thread;
#ifdef TW_ASAN
  __sanitizer_start_switch_fiber(0, tw_start_of_stack(stack), TW_STACK_SIZE);
#endif
  void *never;
  tw_switch(&never, tw_new_place((char *)stack, give_turns));
  __builtin_unreachable();
}
