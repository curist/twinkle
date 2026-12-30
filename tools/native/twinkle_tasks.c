// Tasks and channels, as the program sees them, and the errors that end a task. How it all fits together is in
// twinkle_scheduler.h.
#include "twinkle_scheduler.h"
#include "twinkle_turns.h"

struct tw_state *tw_has_memory;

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

// ── Errors that nobody has asked for ──────────────────────────────────────────────────────

void tw_add_unasked(struct tw_failure *failure, struct tw_task *of) {
  if (tw_tasks.unasked_count == tw_tasks.unasked_room) {
    tw_tasks.unasked_room = tw_tasks.unasked_room ? 2 * tw_tasks.unasked_room : 16;
    tw_tasks.unasked = resized(tw_tasks.unasked, tw_tasks.unasked_room * sizeof *tw_tasks.unasked);
  }
  tw_tasks.unasked[tw_tasks.unasked_count++] = (struct unasked){failure, of};
}

// After marking. Nobody will ask for the error of a task that is gone, so of these only the one that was started
// first can still be reported.
void tw_forget_failures(bool (*is_alive)(tw_ref)) {
  struct tw_failure *first = 0;
  for (size_t i = 0; i < tw_tasks.unasked_count; i++) {
    struct unasked *u = &tw_tasks.unasked[i];
    if (u->of && !is_alive((tw_ref)u->of)) u->of = 0;
    if (!u->of && !u->failure->asked && (!first || u->failure->started < first->started)) first = u->failure;
  }
  size_t left = 0;
  for (size_t i = 0; i < tw_tasks.unasked_count; i++) {
    if (tw_tasks.unasked[i].of ? !tw_tasks.unasked[i].failure->asked : tw_tasks.unasked[i].failure == first) tw_tasks.unasked[left++] = tw_tasks.unasked[i];
  }
  tw_tasks.unasked_count = left;
  if (tw_tasks.unasked_room > 16 && 8 * left < tw_tasks.unasked_room) {
    tw_tasks.unasked_room = left > 8 ? 2 * left : 16;
    tw_tasks.unasked = resized(tw_tasks.unasked, tw_tasks.unasked_room * sizeof *tw_tasks.unasked);
  }
}

// Makes `t->failure`. Not with the lock, since it makes objects. Whether somebody has asked is for who has it.
void tw_make_failure(struct task *t) {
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
  f->asked = false;
  t->failure = f;
  t->value = 0;
  free(t->error);
}

// ── Errors ────────────────────────────────────────────────────────────────────────────────

// Of an error that was an object. It keeps the place where it happened, whoever waited for the task.
static struct tw_trace trace_of(const struct tw_failure *f) {
  size_t size = (size_t)TW_LENGTH(f->message) - f->length;
  struct tw_trace trace = {.count = size / sizeof *trace.at};
  memcpy(trace.at, ((const struct tw_bytes *)f->message)->at + f->length, size);
  return trace;
}

_Noreturn void tw_end_program(const struct tw_failure *f) {
  if (f->exits) tw_exit(f->code);
  struct tw_trace trace = trace_of(f);
  tw_end_with(((const struct tw_bytes *)f->message)->at, f->length, &trace);
}

static bool is_spawned(void) { return current && current != &tw_tasks.top; }

// The task that runs has failed. No code of it runs any more, not even `defer`. There may be little left of the stack, too
// little for a collection, so the loop makes the object for the program.
static _Noreturn void fail(const char *message, size_t length, const struct tw_trace *trace, bool exits, int code) {
  if (__atomic_load_n(&tw_has_memory, __ATOMIC_RELAXED) == TW_STATE) rt_buf__unlock_memory();
  size_t size = trace->count * sizeof *trace->at;
  if (length > INT32_MAX - size) length = INT32_MAX - size;
  struct error *e = resized(0, sizeof *e + length + size);
  *e = (struct error){.length = length, .count = trace->count, .exits = exits, .code = code};
  memcpy(e->message, message, length);
  memcpy(e->message + length, trace->at, size);
  current->error = e;
  tw_end_task();
}

_Noreturn void tw_trap(const char *message) { tw_fail(message, strlen(message)); }

_Noreturn void tw_fail_with(const char *message, size_t length, const struct tw_trace *trace) {
  if (is_spawned()) fail(message, length, trace, false, 0);
  tw_end_with(message, length, trace);
}

_Noreturn void tw_fail(const char *message, size_t length) {
  struct tw_trace trace;
  tw_trace_calls(&trace, __builtin_frame_address(0), TW_STATE);
  tw_fail_with(message, length, &trace);
}

_Noreturn void tw_exit_here(int code, const char *message) {
  if (is_spawned()) fail(message, strlen(message), &(struct tw_trace){0}, true, code);
  tw_exit(code);
}

// ── Tasks ─────────────────────────────────────────────────────────────────────────────────

tw_ref tw_task_create(tw_ref function) {
  tw_need_room();
  tw_watch_turns();
  TW_NOW_SHARED(function);
  struct tw_task *seen_as = NEW(tw_task, TW_TASK);
  struct task *t = resized(0, sizeof *t);
  *t = (struct task){.seen_as = seen_as, .value = function};
  seen_as->runs = t;
  seen_as->failure = 0;
  seen_as->result = 0;
  tw_lock_tasks();
  t->started = ++tw_tasks.started;
  remember(t);
  add(&tw_tasks.ready, t);
  tw_unlock_tasks();
  return (tw_ref)seen_as;
}

// The result, or a failure instead of an object.
tw_ref tw_task_try_await(tw_ref r) {
  tw_need_room();
  struct tw_task *seen_as = (struct tw_task *)r;
  tw_lock_tasks();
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
  if (seen_as->failure) seen_as->failure->asked = true;
  tw_unlock_tasks();
  // From here on nothing in it changes any more.
  return seen_as->failure ? (tw_ref)seen_as->failure : seen_as->result;
}

tw_ref tw_task_await(tw_ref task) {
  tw_ref r = tw_task_try_await(task);
  if (tw_is_value(r)) return r;
  const struct tw_failure *f = (const void *)r;
  struct tw_trace trace = trace_of(f);
  if (is_spawned()) fail(((const struct tw_bytes *)f->message)->at, f->length, &trace, f->exits, f->code);
  tw_end_program(f);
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

// A larger ring than the one that had `before`. Called without the lock, since it makes an object, and comes back with it. So whoever
// calls it looks at the channel again afterwards.
static __attribute__((noinline)) void make_room(struct tw_channel *c, uint32_t before) {
  struct tw_values *values = new_values(before ? 2 * before : 4);
  tw_lock_tasks();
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

// With the lock, which goes to the loop. A function of its own, so that a value that waits is on no stack and only in `current`.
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
  TW_NOW_SHARED(v);
  struct tw_channel *c = (struct tw_channel *)r;
  struct task *receiver;
  tw_lock_tasks();
  while (!c->closed && !c->receivers.first && c->count < c->capacity && c->count == room_of(c)) {
    uint32_t before = room_of(c);
    tw_unlock_tasks();
    make_room(c, before);
  }
  bool open = !c->closed;
  if (open && (receiver = take(&c->receivers))) answer(receiver, false, v);
  else if (open && c->count < c->capacity) add_value(c, v);
  else if (open) return wait_to_send(c, v);
  tw_unlock_tasks();
  return open;
}

// The next value, or what is none if the channel is closed and empty.
tw_ref tw_channel_receive(tw_ref r) {
  tw_need_room();
  struct tw_channel *c = (struct tw_channel *)r;
  struct task *sender;
  tw_lock_tasks();
  if (c->count) {
    tw_ref v = take_value(c);
    // Nobody waits to send into a closed channel.
    if ((sender = take(&c->senders))) {
      add_value(c, sender->value);
      answer(sender, false, 0);
    }
    // One that was long once is not kept for ever.
    if (!c->count && room_of(c) > 64) c->values = 0;
    tw_unlock_tasks();
    return v;
  }
  if ((sender = take(&c->senders))) {
    tw_ref v = sender->value;
    answer(sender, false, 0);
    tw_unlock_tasks();
    return v;
  }
  if (c->closed) {
    tw_unlock_tasks();
    return (tw_ref)&no_value;
  }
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
  tw_lock_tasks();
  if (!c->closed) {
    c->closed = true;
    for (struct task *t; (t = take(&c->receivers));) answer(t, true, 0);
    for (struct task *t; (t = take(&c->senders));) answer(t, true, 0);
  }
  tw_unlock_tasks();
}

// ── What the collector has to know ────────────────────────────────────────────────────────

static void add_stack_of(const struct task *t, void (*words)(char *, char *)) {
  // One that has not started has no stack, and the collector itself looks at those of the threads.
  if (t->place) words(t->place, (char *)t->stack);
}

static void look_at(const struct task *t, void (*reference)(tw_ref), void (*words)(char *, char *)) {
  add_stack_of(t, words);
  reference(t->value);
  reference((tw_ref)t->failure);
  reference((tw_ref)t->seen_as);
}

void tw_each_task_root(void (*reference)(tw_ref), void (*words)(char *from, char *to)) {
  look_at(&tw_tasks.top, reference, words);
  for (const struct task *t = tw_tasks.newest; t; t = t->older) look_at(t, reference, words);
  for (size_t i = 0; i < tw_tasks.unasked_count; i++) reference((tw_ref)tw_tasks.unasked[i].failure);
}
