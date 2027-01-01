// See twinkle_where.h. Nothing in here may use `malloc`, or wait for any lock: a thread that hangs can have it.
#include "twinkle_where.h"
#include "twinkle_scheduler.h"
#include "twinkle_wait.h"

#include <signal.h>

#define ME (TW_STATE->room.thread)

// ── Asking ────────────────────────────────────────────────────────────────────────────────

// Tries until it works. False if the time is over before that.
static bool in_time(bool (*try)(void)) {
  uint64_t end = tw_nanoseconds() + (uint64_t)TW_ANSWER_MS * 1000000;
  while (!try()) {
    if (tw_nanoseconds() >= end) return false;
    nanosleep(&(struct timespec){.tv_nsec = 200000}, 0);
  }
  return true;
}

static struct tw_thread *first_thread(void) { return __atomic_load_n(&tw_threads, __ATOMIC_ACQUIRE); }
static struct tw_thread *next_thread(const struct tw_thread *t) { return __atomic_load_n(&t->next, __ATOMIC_ACQUIRE); }
static bool runs(const struct tw_thread *t) { return __atomic_load_n(&t->doing, __ATOMIC_SEQ_CST) == TW_RUNS; }

// Not while somebody collects. Who marks together with others gives back the lock in between.
static bool take_heap(void) {
  if (pthread_mutex_trylock(&tw_heap_lock)) return false;
  if (!tw_stopper) return true;
  pthread_mutex_unlock(&tw_heap_lock);
  return false;
}
static bool nobody_runs(void) {
  for (const struct tw_thread *t = first_thread(); t; t = next_thread(t)) {
    if (runs(t)) return false;
  }
  return true;
}
// Like `tw_stop_others`, for one that never waits without an end. Who stops needs the lock for that. False if somebody collects, and does not end that.
static bool ask_to_stand(void) {
  if (!in_time(take_heap)) return false;
  __atomic_store_n(&tw_stopper, ME, __ATOMIC_SEQ_CST);
  for (struct tw_thread *t = tw_threads; t; t = t->next) {
    __atomic_fetch_or(&__atomic_load_n(&t->stack, __ATOMIC_SEQ_CST)->asked, TW_STAND_STILL, __ATOMIC_RELAXED);
  }
  pthread_mutex_unlock(&tw_heap_lock);
  in_time(nobody_runs);
  return true;
}

// The handler. It takes no lock, and touches only what is for this thread.
static void on_question(int signal, siginfo_t *info, void *context) {
  (void)signal, (void)info;
  struct tw_thread *t = tw_interrupted_thread(context);
  struct tw_trace *trace = t ? __atomic_load_n(&t->is_asked, __ATOMIC_ACQUIRE) : 0;
  if (!trace) return;
  tw_trace_overflow(trace, context, t->stack);
  __atomic_store_n(&t->is_asked, (struct tw_trace *)0, __ATOMIC_RELEASE);
}
static bool all_have_answered(void) {
  for (const struct tw_thread *t = first_thread(); t; t = next_thread(t)) {
    if (__atomic_load_n(&t->is_asked, __ATOMIC_ACQUIRE)) return false;
  }
  return true;
}

// The threads that do not stand still, and a trace of each.
struct interrupted {
  const struct tw_thread *thread;
  struct tw_trace trace;
};
#define MOST_INTERRUPTED 64
static struct interrupted *interrupted;
static uint32_t interrupted_count;

static void interrupt_others(void) {
  // Nobody uses this signal for much, and the system does nothing with one that comes too late.
  sigaction(SIGURG, &(struct sigaction){.sa_sigaction = on_question, .sa_flags = SA_SIGINFO | SA_ONSTACK | SA_RESTART}, 0);
  interrupted = (struct interrupted *)tw_reserve(MOST_INTERRUPTED * sizeof *interrupted);
  if (!interrupted) return;
  for (struct tw_thread *t = first_thread(); t && interrupted_count < MOST_INTERRUPTED; t = next_thread(t)) {
    // The sanitizer has the handlers of faults, and no thread has a stack for ours.
    if (!runs(t) || !t->fault_stack) continue;
    interrupted[interrupted_count].thread = t;
    __atomic_store_n(&t->is_asked, &interrupted[interrupted_count].trace, __ATOMIC_RELEASE);
    interrupted_count++;
    pthread_kill(t->system, SIGURG);
  }
  in_time(all_have_answered);
}

static bool take_tasks(void) { return !pthread_mutex_trylock(&tw_tasks.lock); }

// ── Looking ───────────────────────────────────────────────────────────────────────────────

static struct tw_places *places;

static bool is_same(const struct tw_place *a, const struct tw_place *b) {
  return a->does == b->does && a->trace.count == b->trace.count && !memcmp(a->trace.at, b->trace.at, a->trace.count * sizeof *a->trace.at);
}
// The place that is behind all others counts from now on. The top level has one of its own.
static void add_place(void) {
  struct tw_place *new = &places->at[places->count];
  for (uint32_t i = 0; new->number && i < places->count; i++) {
    struct tw_place *p = &places->at[i];
    if (!p->number || !is_same(p, new)) continue;
    p->count++;
    if (p->awaits != new->awaits) p->awaits = 0;
    if (p->time < new->time) p->time = new->time;
    if (p->number > new->number) p->number = new->number;
    return;
  }
  if (places->count < TW_MOST_PLACES) places->count++;
  else places->left_out++;
}

static const struct tw_thread *thread_of(const struct task *t) {
  for (const struct tw_thread *w = first_thread(); w; w = next_thread(w)) {
    if (w->call.of == t || (t->stack && __atomic_load_n(&w->stack, __ATOMIC_SEQ_CST) == t->stack)) return w;
  }
  return 0;
}

// The function that stopped there can be one of Twinkle: the C compiler puts functions of the runtime into those that call them.
static void trace_place(struct tw_trace *trace, const char *place, const struct tw_state *stack, ptrdiff_t moved) {
  trace->at[0] = TW_RETURN_OF_PLACE(place + moved);
  tw_trace_more_calls(trace, TW_FRAME_OF_PLACE(place + moved), stack, moved);
}

// The stack of a task that has left it. If a thread is about to use the range and has not put it aside yet, nobody can say what is there.
static void trace_stopped(struct tw_trace *trace, const struct task *t) {
  char *copy = __atomic_load_n(&t->copy, __ATOMIC_ACQUIRE);
  if (!copy && t->range->user) return;
  ptrdiff_t moved = copy ? copy - (char *)t->place : 0;
  trace_place(trace, t->place, t->stack, moved);
}

static enum tw_does trace_turn(struct tw_trace *trace, const struct task *t) {
  const struct tw_thread *w = thread_of(t);
  if (t->place) {
    trace_stopped(trace, t);
    return TW_CALLS;
  }
  if (!w) return TW_WORKS;
  if (w->call.of == t) {
    trace_place(trace, w->place, t->stack, 0);
    return TW_CALLS;
  }
  if (tw_stands(w)) tw_trace_more_calls(trace, TW_FRAME_OF_REGISTERS(w->registers), t->stack, 0);
  for (uint32_t i = 0; i < interrupted_count; i++) {
    if (interrupted[i].thread == w && !__atomic_load_n(&w->is_asked, __ATOMIC_ACQUIRE)) *trace = interrupted[i].trace;
  }
  return TW_WORKS;
}

static enum tw_does waits_outside(const struct task *t, uint64_t *time) {
  if (!t->waits) return TW_AWAITS_CONNECTION;
  uint64_t until;
  switch (tw_what_it_waits_for(t->waits, &until)) {
    case TW_A_TIME: {
      uint64_t now = tw_nanoseconds();
      *time = until > now ? until - now : 0;
      return TW_AWAITS_TIME;
    }
    case TW_A_TURN: return TW_IS_READY;
    case TW_INPUT: return TW_AWAITS_INPUT;
    case TW_A_PROGRAM: return TW_AWAITS_PROGRAM;
    case TW_A_CONNECTION: return TW_AWAITS_CONNECTION;
  }
  __builtin_unreachable();
}

static void look_at(const struct task *t) {
  if (t->state == ENDED) return;
  struct tw_place *p = &places->at[places->count];
  *p = (struct tw_place){.count = 1, .number = t->started, .trace = {.count = 1}};
  switch (t->state) {
    case NOT_STARTED: p->does = TW_HAS_NOT_STARTED; break;
    case READY: p->does = TW_IS_READY; break;
    case HAS_TURN: p->does = trace_turn(&p->trace, t); break;
    case TO_SEND: p->does = TW_SENDS; break;
    case TO_RECEIVE: p->does = TW_RECEIVES; break;
    case FOR_TASK: p->does = TW_AWAITS_TASK, p->awaits = t->awaits; break;
    case OUTSIDE: p->does = waits_outside(t, &p->time); break;
    case ENDED: return;
  }
  if (t->state != HAS_TURN && t->place) trace_stopped(&p->trace, t);
  add_place();
}

// Those that work come first, as there is only so much room, and then the oldest.
static void look_at_all(void) {
  look_at(&tw_tasks.top);
  struct task *oldest = tw_tasks.newest;
  while (oldest && oldest->older) oldest = oldest->older;
  for (const struct task *t = oldest; t; t = t->newer) {
    if (t->state == HAS_TURN) look_at(t);
  }
  for (const struct task *t = oldest; t; t = t->newer) {
    if (t->state != HAS_TURN) look_at(t);
  }
}

const struct tw_places *tw_find_tasks(void) {
  places = (struct tw_places *)tw_reserve(sizeof *places);
  if (!places) return 0;
  if (!ask_to_stand()) places->note = "The program collects memory, and does not end that.";
  interrupt_others();
  if (in_time(take_tasks)) {
    look_at_all();
    if (!places->count) places->note = "All tasks have ended, but not the program.";
    return places;
  }
  places->note = "The tasks that wait are not known: the scheduler does something, and does not end that.";
  for (const struct tw_thread *w = first_thread(); w; w = next_thread(w)) {
    const struct task *t = w->call.of ? w->call.of : __atomic_load_n(&w->stack, __ATOMIC_SEQ_CST)->task;
    if (t) look_at(t);
  }
  return places;
}

// ── For people ────────────────────────────────────────────────────────────────────────────

void tw_describe_place(const struct tw_place *p, const char *top, char *text, size_t size) {
  bool many = p->count > 1;
  char who[40], what[120];
  if (many) snprintf(who, sizeof who, "%" PRIu64 " tasks", p->count);
  else if (p->number) snprintf(who, sizeof who, "task %" PRIu64, p->number);
  else snprintf(who, sizeof who, "%s", top);
#define SAYS(one, more) snprintf(what, sizeof what, "%s", many ? more : one)
  switch (p->does) {
    case TW_WORKS: SAYS("works", "work"); break;
    case TW_CALLS: SAYS("is in a call of C or of the system", "are in calls of C or of the system"); break;
    case TW_IS_READY: SAYS("could go on, and waits for its turn", "could go on, and wait for their turn"); break;
    case TW_HAS_NOT_STARTED: SAYS("has not started yet", "have not started yet"); break;
    case TW_SENDS: SAYS("waits to send into a channel", "wait to send into a channel"); break;
    case TW_RECEIVES: SAYS("waits to receive from a channel", "wait to receive from a channel"); break;
    case TW_AWAITS_TASK:
      if (p->awaits) snprintf(what, sizeof what, "%s for task %" PRIu64, many ? "wait" : "waits", p->awaits);
      else SAYS("waits for another task", "wait for other tasks");
      break;
    case TW_AWAITS_TIME:
      snprintf(what, sizeof what, "%s%" PRIu64 " s more", many ? "sleep for up to " : "sleeps for ", (p->time + 999999999) / 1000000000);
      break;
    case TW_AWAITS_INPUT: SAYS("waits for input", "wait for input"); break;
    case TW_AWAITS_PROGRAM: SAYS("waits for a program that it has started", "wait for programs that they have started"); break;
    case TW_AWAITS_CONNECTION: SAYS("waits for a connection", "wait for connections"); break;
  }
#undef SAYS
  snprintf(text, size, "%s %s", who, what);
}
