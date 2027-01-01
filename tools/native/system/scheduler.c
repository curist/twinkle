// What the scheduler has written down right after each step (twinkle_tasks.c, twinkle_loop.c), for direct_check.py: who can go on and in
// which order, what is in a channel, and what the collector gets to know about the tasks. The scheduler is the real one. Here are only
// tasks that do one thing after the other, and what has to be true then. Programs show a mistake in these only later, if at all.
//
//     scheduler          prints the names of the cases
//     scheduler CASE     prints `ok`, or the first thing that is wrong
//
// Nothing here waits for anything outside, and turns end only where a task gives them up.
#include "../twinkle_scheduler.h"

#include <stdarg.h>
#include <unistd.h>

static const char *name_of_case;
static _Noreturn __attribute__((format(printf, 2, 3))) void wrong(int line, const char *form, ...) {
  fprintf(stderr, "error: %s, line %d: ", name_of_case, line);
  va_list values;
  va_start(values, form);
  vfprintf(stderr, form, values);
  va_end(values);
  fputc('\n', stderr);
  _exit(1);
}

// ── Tasks ─────────────────────────────────────────────────────────────────────────────────

// So much memory has something in it already, as everywhere after a collection. New objects go there.
static uint64_t used_before[1 << 16];
static void use_dirty_memory(void) {
  memset(used_before, 0xA5, sizeof used_before);
  TW_STATE->room.next = (char *)used_before;
  TW_STATE->room.limit = (char *)(used_before + sizeof used_before / sizeof *used_before);
}

// Objects that differ. Nobody looks into them but `call`.
static tw_ref new_value(int number) {
  tw_ref r = tw_allocate(sizeof(struct tw_bytes) + 8, TW_HEADER(TW_BYTES, 8));
  memcpy(((struct tw_bytes *)r)->at, &number, sizeof number);
  return r;
}

static struct actor {
  const char *name;
  tw_ref (*work)(struct actor *);
  tw_ref function, handle;
  // What it has seen of its own stack.
  char *on_stack, *end;
  tw_ref with;    // a channel or a task
  tw_ref value;   // that it sends or gets
} actors[16];
static int actor_count, turns_of_others;

static struct actor *start(const char *name, tw_ref (*work)(struct actor *), tw_ref with, tw_ref value) {
  struct actor *a = &actors[actor_count];
  *a = (struct actor){.name = name, .work = work, .function = new_value(actor_count++), .with = with, .value = value};
  a->handle = tw_task_create(a->function);
  return a;
}
static tw_ref call(tw_ref function) {
  int number;
  memcpy(&number, ((struct tw_bytes *)function)->at, sizeof number);
  struct actor *a = &actors[number];
  char here;
  a->on_stack = &here;
  a->end = (char *)TW_STATE;
  turns_of_others++;
  return a->work(a);
}
// All others go on until they wait.
static void let_others_go(void) { tw_let_others_go(); }

static tw_ref sends(struct actor *a) {
  tw_channel_send(a->with, a->value);
  turns_of_others++;
  return a->value;
}
static tw_ref receives(struct actor *a) {
  a->value = tw_channel_receive(a->with);
  turns_of_others++;
  return a->value;
}
static tw_ref awaits(struct actor *a) {
  a->value = tw_task_try_await(a->with);
  turns_of_others++;
  return a->value;
}
static tw_ref returns(struct actor *a) { return a->value; }
static tw_ref fails(struct actor *a) { tw_trap("failed"); }

// ── What is written down ──────────────────────────────────────────────────────────────────

static const char *name_of(const struct task *t) {
  if (t == &tw_tasks.top) return "top";
  for (int i = 0; i < actor_count; i++) {
    if (t->seen_as == (struct tw_task *)actors[i].handle) return actors[i].name;
  }
  return "nobody";
}

// The names in the order of the queue, which has to end.
static void queue_is(int line, const char *what, const struct tw_queue *q, const char *wanted) {
  char names[400] = "";
  const struct task *last = 0;
  int count = 0;
  for (const struct task *t = q->first; t; t = t->next) {
    if (++count > actor_count + 1) wrong(line, "%s leads into itself", what);
    if (*names) strcat(names, " ");
    strcat(names, name_of(t));
    last = t;
  }
  if (strcmp(names, wanted)) wrong(line, "%s: `%s` in place of `%s`", what, names, wanted);
  if (q->last != last) wrong(line, "%s does not know its last one", what);
}
#define READY(wanted) queue_is(__LINE__, "who can go on", &tw_tasks.ready, wanted)
#define RECEIVERS(channel, wanted) queue_is(__LINE__, "who waits for a value", &((struct tw_channel *)(channel))->receivers, wanted)
#define SENDERS(channel, wanted) queue_is(__LINE__, "who waits for room", &((struct tw_channel *)(channel))->senders, wanted)
#define AWAITING(task, wanted) queue_is(__LINE__, "who waits for the task", &((struct tw_task *)(task))->runs->waiting, wanted)
#define IS(what, got, wanted) \
  ((got) == (wanted) ? (void)0 : wrong(__LINE__, "%s", what))
// The one that runs has not given up its turn since `turns_of_others` was 0.
#define NOBODY_ELSE_RAN(what) IS(what " gives up the turn", turns_of_others, 0)

// ── What the collector gets to know ───────────────────────────────────────────────────────

static struct {
  tw_ref references[100];
  struct { char *from, *to; } words[100];
  int count, word_count;
} seen;
static void see_place(tw_ref *at) {
  if (*at && seen.count < 100) seen.references[seen.count++] = *at;
}
static void see_words(char *from, char *to) {
  if (seen.word_count < 100) seen.words[seen.word_count].from = from, seen.words[seen.word_count++].to = to;
}

static void expect_root(int line, const char *what, const char *whose, tw_ref r) {
  for (int i = 0; i < seen.count; i++) {
    if (seen.references[i] != r) continue;
    seen.references[i] = seen.references[--seen.count];
    return;
  }
  wrong(line, "%s of %s is no root", what, whose);
}
// The task waits, so all of its stack is searched, from the registers that the switch has left there to the state at its end.
static void expect_stack(int line, const char *whose, const struct task *t, const char *on_stack, const char *end) {
  for (int i = 0; i < seen.word_count; i++) {
    if (seen.words[i].to < tw_start_of_stack((const struct tw_state *)end) || seen.words[i].from > end) continue;
    if (seen.words[i].from > on_stack || seen.words[i].to <= on_stack) wrong(line, "the wrong part of the stack of %s is searched", whose);
    if (seen.words[i].from != (char *)t->place) wrong(line, "the registers of %s are not searched", whose);
    if (seen.words[i].to < end) wrong(line, "the search ends too early in the stack of %s", whose);
    seen.words[i] = seen.words[--seen.word_count];
    return;
  }
  wrong(line, "the stack of %s is not searched", whose);
}
static void look_for_roots(void) {
  seen.count = seen.word_count = 0;
  tw_each_task_place(see_place, see_place, see_words);
}
#define ROOT(what, whose, r) expect_root(__LINE__, what, whose, r)
#define STACK(a) expect_stack(__LINE__, (a)->name, ((struct tw_task *)(a)->handle)->runs, (a)->on_stack, (a)->end)
#define NO_MORE_ROOTS() \
  (seen.count ? wrong(__LINE__, "something that no task has is a root") : seen.word_count ? wrong(__LINE__, "a stack is searched that nobody waits on") : (void)0)

// ── Cases ─────────────────────────────────────────────────────────────────────────────────

// Each kind of waiting, and each place where a task has something.
static void roots(void) {
  tw_ref full = tw_channel_new(0), empty = tw_channel_new(0), other = tw_channel_new(0);
  struct actor *sender = start("sender", sends, full, new_value(100));
  struct actor *receiver = start("receiver", receives, empty, 0);
  struct actor *woken = start("woken", receives, other, 0);
  struct actor *waiting = start("waiting", awaits, sender->handle, 0);
  struct actor *failed = start("failed", fails, 0, 0);
  let_others_go();
  struct actor *new = start("new", returns, 0, new_value(101));
  tw_ref given = new_value(102);
  tw_channel_send(other, given);
  tw_ref failure = (tw_ref)((struct tw_task *)failed->handle)->failure;
  if (!failure) wrong(__LINE__, "the task has not failed");

  look_for_roots();
  struct actor *all[] = {sender, receiver, woken, waiting, new};
  for (int i = 0; i < 5; i++) ROOT("what the program has", all[i]->name, all[i]->handle);
  ROOT("what is sent by the task", sender->name, sender->value);
  ROOT("what has come for the task", woken->name, given);
  ROOT("the function", new->name, new->function);
  ROOT("the error that nobody asked for", failed->name, failure);
  ROOT("whose error it is", failed->name, failed->handle);
  STACK(sender);
  STACK(receiver);
  STACK(woken);
  STACK(waiting);
  NO_MORE_ROOTS();
}

// The top level waits, and another task looks.
static tw_ref for_top;
static char *stack_of_top, *end_of_top;
static tw_ref looks(struct actor *a) {
  tw_ref given = new_value(103);
  tw_channel_send(for_top, given);
  READY("top");
  look_for_roots();
  ROOT("what the program has", a->name, a->handle);
  ROOT("what has come for the task", "top", given);
  expect_stack(__LINE__, "top", &tw_tasks.top, stack_of_top, end_of_top);
  NO_MORE_ROOTS();
  return given;
}
static void roots_of_top(void) {
  char here;
  stack_of_top = &here;
  end_of_top = (char *)TW_STATE;
  for_top = tw_channel_new(0);
  struct actor *a = start("other", looks, 0, 0);
  tw_ref got = tw_channel_receive(for_top);
  let_others_go();
  IS("the top level gets another value", got, ((struct tw_task *)a->handle)->result);
}

// Whoever can go on again does so after all that could already.
static void waking(void) {
  tw_ref channel = tw_channel_new(0);
  struct actor *first = start("first", receives, channel, 0), *second = start("second", receives, channel, 0);
  struct actor *third = start("third", receives, channel, 0);
  READY("first second third");
  let_others_go();
  READY("");
  RECEIVERS(channel, "first second third");
  start("new", returns, 0, 0);
  READY("new");
  turns_of_others = 0;
  tw_ref a = new_value(1), b = new_value(2);
  tw_channel_send(channel, a);
  READY("new first");
  RECEIVERS(channel, "second third");
  tw_channel_send(channel, b);
  READY("new first second");
  tw_channel_close(channel);
  READY("new first second third");
  RECEIVERS(channel, "");
  NOBODY_ELSE_RAN("a send to somebody who waits");
  let_others_go();
  IS("the first one gets another value", first->value, a);
  IS("the second one gets another value", second->value, b);
  IS("the third one gets a value of a channel that was closed", tw_is_value(third->value), false);
}

static void waiting_to_send(void) {
  tw_ref channel = tw_channel_new(1), a = new_value(1), b = new_value(2), c = new_value(3);
  start("first", sends, channel, a);
  start("second", sends, channel, b);
  start("third", sends, channel, c);
  let_others_go();
  SENDERS(channel, "second third");
  READY("");
  turns_of_others = 0;
  IS("another value comes first", tw_channel_receive(channel), a);
  READY("second");
  SENDERS(channel, "third");
  IS("another value comes second", tw_channel_receive(channel), b);
  READY("second third");
  IS("another value comes third", tw_channel_receive(channel), c);
  NOBODY_ELSE_RAN("a receive that finds a value");
}

static void awaiting(void) {
  tw_ref channel = tw_channel_new(0), result = new_value(1);
  struct actor *ended = start("ended", returns, 0, result);
  let_others_go();
  start("ready", returns, 0, 0);
  turns_of_others = 0;
  IS("an await gives another result", tw_task_await(ended->handle), result);
  NOBODY_ELSE_RAN("an await that has its answer");
  READY("ready");
  // One that has not ended.
  struct actor *later = start("later", returns, 0, result);
  IS("an await gives another result", tw_task_await(later->handle), result);
  IS("a value is kept for the next wait", current->value, (tw_ref)0);

  // Two wait for the same one.
  struct actor *receiver = start("receiver", receives, channel, 0);
  struct actor *first = start("first", awaits, receiver->handle, 0), *second = start("second", awaits, receiver->handle, 0);
  let_others_go();
  AWAITING(receiver->handle, "first second");
  tw_channel_send(channel, result);
  READY("receiver");
  let_others_go();
  READY("first second");
  IS("the first one has another result", ((struct tw_task *)first->handle)->runs->value, result);
  IS("the second one has another result", ((struct tw_task *)second->handle)->runs->value, result);
}

static void failures(void) {
  tw_ref channel = tw_channel_new(0);
  struct actor *first = start("first", fails, 0, 0), *second = start("second", fails, 0, 0), *third = start("third", fails, 0, 0);
  struct actor *receiver = start("receiver", receives, channel, 0), *waits = start("waits", awaits, receiver->handle, 0);
  // Waits for it before it ends.
  tw_ref r = tw_task_try_await(first->handle);
  IS("the wait for a task that fails gives a result", tw_is_value(r), false);
  IS("the wait for a task that fails gives another error", r, (tw_ref)((struct tw_task *)first->handle)->failure);
  IS("an error is kept for the next wait", current->failure, (struct tw_failure *)0);
  // The other two have failed in the meantime.
  IS("not exactly the errors count that nobody asked for", tw_tasks.unasked_count, (size_t)2);
  // Asks for it after its end.
  tw_task_try_await(second->handle);
  IS("the error does not know that somebody asked for it", ((struct tw_task *)second->handle)->failure->asked, true);
  IS("the other error thinks that somebody asked for it", ((struct tw_task *)third->handle)->failure->asked, false);
  tw_ref given = new_value(1);
  tw_channel_send(channel, given);
  let_others_go();
  let_others_go();
  IS("the wait after an error gives something else", waits->value, given);
}

static bool nobody(tw_ref r) { return false; }
static tw_ref alive_one;
static bool only_one(tw_ref r) { return r == alive_one; }
// After a collection, only the first error of all tasks that are gone can still be reported.
static void lost_failures(void) {
  struct actor *all[5];
  static const char *const names[] = {"first", "second", "third", "fourth", "fifth"};
  for (int i = 0; i < 5; i++) all[i] = start(names[i], fails, 0, 0);
  let_others_go();
  struct tw_failure *errors[5];
  for (int i = 0; i < 5; i++) errors[i] = ((struct tw_task *)all[i]->handle)->failure;
  IS("some of the errors are missing", tw_tasks.unasked_count, (size_t)5);
  tw_task_try_await(all[0]->handle);
  // Not in the order in which they were started.
  struct unasked last = tw_tasks.unasked[4];
  tw_tasks.unasked[4] = tw_tasks.unasked[1], tw_tasks.unasked[1] = last;
  alive_one = all[3]->handle;
  tw_forget_failures(only_one);
  IS("errors are kept that nobody can ask for any more, or others are gone", tw_tasks.unasked_count, (size_t)2);
  bool first = false, alive = false;
  for (size_t i = 0; i < 2; i++) {
    first |= tw_tasks.unasked[i].failure == errors[1];
    alive |= tw_tasks.unasked[i].failure == errors[3];
  }
  IS("the error of a task that can be reached is gone", alive, true);
  IS("the first one of the lost errors is gone", first, true);
  tw_forget_failures(nobody);
  IS("a second collection keeps more than one error", tw_tasks.unasked_count, (size_t)1);
  IS("a second collection keeps another error", tw_tasks.unasked[0].failure, errors[1]);
}

// What is in the channel, in a simple list, after each send and receive. The ring grows, goes around its end, and does both at
// once, since it is never empty when it grows.
static void look_at_ring(tw_ref channel, const tw_ref *wanted, uint32_t count) {
  const struct tw_channel *c = (const struct tw_channel *)channel;
  IS("the channel counts another number of values", c->count, count);
  uint32_t room = c->values ? (uint32_t)TW_LENGTH(c->values) : 0;
  if (count > room || room & (room - 1)) wrong(__LINE__, "a ring with room for %u has %u values", room, count);
  for (uint32_t i = 0; i < room; i++) {
    tw_ref v = c->values->at[(c->from + i) & (room - 1)];
    if (i < count) IS("another value is at this place of the ring", v, wanted[i]);
    else IS("a place of the ring is not empty", v, (tw_ref)0);
  }
}
static void ring(void) {
  enum { MOST = 100 };
  static tw_ref wanted[2000];
  uint32_t from = 0, to = 0;
  tw_ref channel = tw_channel_new(MOST);
  start("ready", returns, 0, 0);
  turns_of_others = 0;
  // So many more and so many fewer. It gets to each size with the first value at another place.
  static const int steps[] = {3, -2, 3, -3, 4, -1, 7, -5, 20, -13, 30, -4, 44, -20, 37, -60, 60, -100, 5, -5};
  uint32_t sum = 0;
  for (size_t s = 0; s < sizeof steps / sizeof *steps; s++) {
    for (int i = 0; i < steps[s]; i++) {
      wanted[to] = new_value((int)to);
      IS("a send into free room says that the channel is closed", tw_channel_send(channel, wanted[to]), true);
      to++, sum++;
      look_at_ring(channel, wanted + from, to - from);
    }
    for (int i = 0; i > steps[s]; i--) {
      IS("the channel gives another value", tw_channel_receive(channel), wanted[from]);
      from++;
      look_at_ring(channel, wanted + from, to - from);
    }
    NOBODY_ELSE_RAN("a send into free room");
  }
  READY("ready");
}

// ── The end ───────────────────────────────────────────────────────────────────────────────

// Another thread, which does nothing but this.
static void *tries_to_print(void *can_print) {
  *(bool *)can_print = !ftrylockfile(stdout);
  return 0;
}
static void only_one_prints(void) {
  bool can_print = true;
  pthread_t other;
  tw_keep_output();
  if (pthread_create(&other, 0, tries_to_print, &can_print) || pthread_join(other, 0)) wrong(__LINE__, "the system gives no thread");
  IS("others can print while one ends the program", can_print, false);
}

// ── All of them ───────────────────────────────────────────────────────────────────────────

#define CASE(name) {#name, name}
static const struct {
  const char *name;
  void (*run)(void);
} cases[] = {CASE(roots), CASE(roots_of_top), CASE(waking), CASE(waiting_to_send), CASE(awaiting), CASE(failures), CASE(lost_failures), CASE(ring), CASE(only_one_prints)};
static void (*chosen)(void);
static void program(void) {
  use_dirty_memory();
  chosen();
  puts("ok");
  fflush(stdout);
  // Not all tasks have to end.
  _exit(0);
}

int main(int argc, char **argv) {
  for (size_t i = 0; i < sizeof cases / sizeof *cases; i++) {
    if (argc < 2) {
      puts(cases[i].name);
    } else if (!strcmp(argv[1], cases[i].name)) {
      name_of_case = cases[i].name, chosen = cases[i].run;
      tw_main(argc, argv, &(struct tw_program){.run = program, .run_task = call});
    }
  }
  return argc < 2 ? 0 : 2;
}
