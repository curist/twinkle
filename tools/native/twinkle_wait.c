// Waiting for time, input, sockets and other programs, with `poll`, which every system has. The scheduler comes here when no task can go
// on, and from time to time when some always can. See twinkle_wait.h.
//
// All that wait for a time are in one heap, whose first one is due next. Whoever waits for the system is
// also in the line of its source. If the system has something for it, it moves to the front of the heap: it is due since
// it began to wait. So one order holds for everything, that of `createTaskScheduler` in tools/js_runtime/runtime.mjs: one
// task is woken at a time, who is due longest, and the next one when those that are ready have had their turn.
//
// The system is asked again only when all that it named have been woken. What that costs grows with the number of
// sources, since `poll` gets all of them each time. `kqueue` and `epoll` do not have that cost, and would
// change nothing outside of this file.
//
// **Several threads.** All here is behind the lock of the scheduler. One thread at a time waits for the system, without the lock and with a
// copy of the questions. Meanwhile others can wait for something new, or close what the system was asked about. Then that thread has to
// ask anew: a byte in a pipe, which it always asks about too, tells it. An answer to a question that has changed counts for nothing. That loses
// nothing, since the system gives the same answer again as long as it is true.
#include "twinkle_wait.h"
#include "twinkle_files.h"
#include "twinkle_idle.h"
#include "twinkle_process.h"
#include "twinkle_on_thread.h"
#include "twinkle_turns.h"

#include <fcntl.h>
#include <poll.h>
#include <unistd.h>
#undef errno
#pragma GCC poison errno // tw_errno is the way to it

#define MS ((uint64_t)1000000)

static struct tw_wait **heap;
static uint32_t heap_count, heap_room;
static uint32_t ready_count; // of those in the heap, which the system named
static uint64_t last_number;

// What the system is asked about, and whose it is. `questions` is another number whenever one of them changes.
static struct pollfd *asked;
static struct tw_source **sources;
static uint64_t *questions;
static uint32_t source_count, source_room;
static uint64_t last_question;

// The thread that waits for the system. Only this one uses the copies.
static struct {
  bool waits;
  uint64_t until;                 // when it comes back by itself
  bool asks_too_little, was_told; // that it has to come back
  struct pollfd *asked;
  uint64_t *questions;
  uint32_t count, room;
} asker;
// What it asks about and somebody has closed since. It does that when it has come back.
static struct late {
  int fd;
  struct task *closer;
} *late;
static uint32_t late_count, late_room;
static uint64_t look_count;
static int alarm_pipe[2] = {-1, -1};

// What one that waits for another program knows of it.
struct child {
  pid_t process;
  int status;
};

#ifdef TW_CHECK_WAITS
#include "twinkle_wait_check.h"
#else
#define check_begins(w)
#define check_ends(w)
#define check_books()
#define check_asker()
#define check_asks()
#define check_closes(fd)
#define check_children_before(side)
#define check_has_left(w)
#define check_is_in_line(w)
#define check_line_ends(side)
#endif

static void *resized(void *old, size_t size) {
  void *p = realloc(old, size);
  if (!p) tw_die("the system has no more memory");
  return p;
}

// ── The heap ──────────────────────────────────────────────────────────────────────────────

static bool is_before(const struct tw_wait *a, const struct tw_wait *b) {
  return a->until != b->until ? a->until < b->until : a->number < b->number;
}
static void put(struct tw_wait *w, uint32_t i) {
  heap[i] = w;
  w->place = i + 1;
}
// Puts it where it belongs, if the place `i` is free.
static __attribute__((noinline)) void settle(struct tw_wait *w, uint32_t i) {
  for (; i && is_before(w, heap[(i - 1) / 2]); i = (i - 1) / 2) put(heap[(i - 1) / 2], i);
  for (uint32_t child; (child = 2 * i + 1) < heap_count; i = child) {
    if (child + 1 < heap_count && is_before(heap[child + 1], heap[child])) child++;
    if (!is_before(heap[child], w)) break;
    put(heap[child], i);
  }
  put(w, i);
}
static void add_to_heap(struct tw_wait *w) {
  tw_check_tasks();
  if (heap_count == heap_room) {
    heap_room = heap_room ? 2 * heap_room : 16;
    heap = resized(heap, heap_room * sizeof *heap);
  }
  heap_count++;
  settle(w, heap_count - 1);
  if (w->until < asker.until) asker.asks_too_little = true;
}
static void take_from_heap(struct tw_wait *w) {
  struct tw_wait *last = heap[--heap_count];
  if (last != w) settle(last, w->place - 1);
  w->place = 0;
}

// ── Sources ───────────────────────────────────────────────────────────────────────────────

static bool wants(const struct tw_side *side) { return side->first && !side->served && !side->in_use && !side->first->rests; }

// Asks the system about exactly what somebody wants to know. A source has one entry for both sides, because there
// may not be more entries than numbers that the program can have.
static __attribute__((noinline)) void ask_for(struct tw_source *s) {
  tw_check_tasks();
  short events = (short)((wants(&s->in) ? POLLIN : 0) | (wants(&s->out) ? POLLOUT : 0));
  if (s->place ? events == asked[s->place - 1].events : !events) return;
  asker.asks_too_little = true;
  if (events) {
    if (!s->place) {
      if (source_count == source_room) {
        source_room = source_room ? 2 * source_room : 16;
        asked = resized(asked, source_room * sizeof *asked);
        sources = resized(sources, source_room * sizeof *sources);
        questions = resized(questions, source_room * sizeof *questions);
      }
      sources[source_count++] = s;
      s->place = source_count;
    }
    asked[s->place - 1] = (struct pollfd){.fd = s->fd, .events = events};
    questions[s->place - 1] = ++last_question;
  } else {
    uint32_t i = s->place - 1;
    source_count--;
    asked[i] = asked[source_count];
    sources[i] = sources[source_count];
    questions[i] = questions[source_count];
    sources[i]->place = i + 1;
    s->place = 0;
  }
}

static void leave_line(struct tw_wait *w) {
  check_is_in_line(w);
  struct tw_wait *before = 0;
  for (struct tw_wait *x = w->side->first; x != w; x = x->next) before = x;
  if (before) before->next = w->next;
  else w->side->first = w->next;
  if (w->side->last == w) w->side->last = before;
}

static void go_on(struct tw_wait *w) {
  leave_line(w);
  w->outcome = TW_READY;
  w->until = w->since;
  if (w->place) settle(w, w->place - 1);
  else add_to_heap(w);
  ready_count++;
}
// The system has something for this side.
static void serve(struct tw_side *side) {
  if (!side->answers) {
    side->served = side->first;
    go_on(side->first);
    return;
  }
  check_children_before(side);
  side->take();
  for (struct tw_wait *w = side->first, *next; w; w = next) {
    next = w->next;
    if (side->answers(w->what)) go_on(w);
  }
}

static void stop_side(struct tw_side *side) {
  check_line_ends(side);
  if (side->served) side->served->source = 0;
  for (struct tw_wait *w; (w = side->first);) {
    side->first = w->next;
    if (w->place) take_from_heap(w);
    w->source = 0;
    w->outcome = TW_STOPPED;
    tw_wake(w->who);
  }
  side->last = side->served = 0;
}

void tw_stop_waiting(struct tw_source *source) {
  stop_side(&source->in);
  stop_side(&source->out);
  ask_for(source);
}

bool tw_close(int fd, struct task *closer) {
  tw_check_tasks();
  bool is_asked = false;
  for (uint32_t i = 0; asker.waits && i < asker.count && !is_asked; i++) is_asked = asker.asked[i].fd == fd;
  if (!is_asked) {
    check_closes(fd);
    close(fd);
    return true;
  }
  if (late_count == late_room) {
    late_room = late_room ? 2 * late_room : 16;
    late = resized(late, late_room * sizeof *late);
  }
  // It is told already, because nobody waits for this any more.
  late[late_count++] = (struct late){fd, closer};
  return false;
}
// For the thread that has come back.
static void close_late(void) {
  for (uint32_t i = 0; i < late_count; i++) {
    close(late[i].fd);
    if (late[i].closer) tw_wake(late[i].closer);
  }
  late_count = 0;
}

// ── Waiting ───────────────────────────────────────────────────────────────────────────────

uint64_t tw_in_ms(int64_t ms) {
  uint64_t now = tw_nanoseconds();
  if (ms < 0) ms = 0;
  return (uint64_t)ms > (TW_NEVER - now) / MS ? TW_NEVER : now + (uint64_t)ms * MS;
}

static const struct tw_outside outside;
static bool somebody_waits(void) { return heap_count || source_count; }
static bool needs_somebody(void) { return !asker.waits && somebody_waits(); }

enum tw_awaited tw_what_it_waits_for(const struct tw_wait *w, uint64_t *until) {
  *until = w->until;
  if (w->pauses) return TW_A_TURN;
  if (!w->source || w->rests) return TW_A_TIME;
  if (w->side->answers) return TW_A_PROGRAM;
  // No connection can have this number (`tw_start_output`).
  return w->source->fd ? TW_A_CONNECTION : TW_INPUT;
}

// For who frees it after the wait.
static struct tw_wait *new_wait(uint64_t until) {
  tw_outside = &outside;
  struct tw_wait *w = resized(0, sizeof *w);
  *w = (struct tw_wait){
      .who = tw_task_that_runs(), .since = tw_nanoseconds(), .until = until, .number = ++last_number, .outcome = TW_TOO_LATE};
  return w;
}

// Where an answer of the system can be for several, nobody uses the side alone.
static bool side_is_for_all(const struct tw_wait *w) { return w->side->answers; }

// After a wait for nothing but a time.
static void has_waited(struct tw_wait *w) {
#ifdef TW_CHECK_WAITS
  tw_lock_tasks();
  check_ends(w);
  tw_unlock_tasks();
#endif
  free(w);
}

bool tw_try_use(struct tw_side *side, bool before_others) {
  tw_check_tasks();
  if (side->in_use || side->served || (side->first && !before_others)) return false;
  return side->in_use = true;
}
void tw_end_use(struct tw_source *source, struct tw_side *side) {
  tw_check_tasks();
  side->in_use = false;
  ask_for(source);
}

static enum tw_outcome wait_in_line(struct tw_source *source, struct tw_side *side, uint64_t until, bool had_turn, bool rests, void *what) {
  tw_check_not_on_stack(source);
  tw_check_not_on_stack(what);
  struct tw_wait *w = new_wait(until);
  w->source = source;
  w->side = side;
  w->rests = rests;
  w->what = what;
  if (had_turn) {
    side->in_use = false;
    w->next = side->first;
    side->first = w;
    if (!side->last) side->last = w;
  } else {
    if (side->last) side->last->next = w;
    else side->first = w;
    side->last = w;
  }
  ask_for(source);
  if (until != TW_NEVER) add_to_heap(w);
  check_begins(w);
  tw_park(w);
  tw_lock_tasks();
  check_ends(w);
  enum tw_outcome outcome = w->outcome;
  bool uses_it = outcome == TW_READY && !side_is_for_all(w), is_gone = !w->source;
  free(w);
  if (!uses_it) return outcome;
  if (is_gone) return TW_STOPPED;
  side->served = 0;
  side->in_use = true;
  return TW_READY;
}

enum tw_outcome tw_wait_for(struct tw_source *source, struct tw_side *side, uint64_t until, bool had_turn) {
  return wait_in_line(source, side, until, had_turn, false, 0);
}
void tw_rest(struct tw_source *source, struct tw_side *side, uint64_t until) { wait_in_line(source, side, until, true, true, 0); }

void tw_sleep(int64_t ms) {
  // JavaScript has no shorter time, and so no difference between 0 and 1.
  tw_need_room();
  tw_lock_tasks();
  struct tw_wait *w = new_wait(tw_in_ms(ms < 1 ? 1 : ms));
  add_to_heap(w);
  check_begins(w);
  tw_park(w);
  has_waited(w);
}

// Tasks that never stop to yield would keep the others from time and input. So now and then a yield steps back: at the first
// one, and then after 4 ms. Tests cannot depend on a clock (twinkle_turns.h), and count.
#ifdef TW_TASK_SEED
static uint32_t yields_left;
static bool is_time_to_step_back(void) { return !yields_left || !--yields_left; }
static void note_step_back(uint64_t now) { yields_left = 64; }
#else
static uint64_t last_pause;
static bool is_time_to_step_back(void) { return tw_nanoseconds() - last_pause >= 4 * MS; }
static void note_step_back(uint64_t now) { last_pause = now; }
#endif

// Ends the turn, and lets the outside have the next one. With the lock, and comes back without it.
static void step_back(void) {
  uint64_t now = tw_nanoseconds();
  note_step_back(now);
  struct tw_wait *w = new_wait(now + MS);
  w->pauses = true;
  add_to_heap(w);
  if (!tw_outside_first) tw_outside_first = TW_ONE_FIRST;
  check_begins(w);
  tw_park(w);
  has_waited(w);
}
static bool pause_for_outside(void) {
  if (!needs_somebody()) return false;
  step_back();
  return true;
}

void tw_yield(void) {
  tw_need_room();
  tw_lock_tasks();
  // If a thread waits for the system already, the others need not.
  if (!asker.waits && is_time_to_step_back()) {
    step_back();
  } else {
    tw_let_next_go();
  }
}

// The system may let us wait here, if another process with the same input was faster.
struct reading {
  int fd, error;
  char *bytes;
  size_t most;
  ssize_t n;
};
static void read_outside(void *c) {
  struct reading *r = c;
  r->n = read(r->fd, r->bytes, r->most);
  r->error = r->n < 0 ? tw_errno() : 0;
}
// Another process can have the same input, and be faster. Then there is nothing to read, and this waits again until the same time.
char *tw_read_input(int64_t most, int64_t ms, size_t *length) {
  static struct tw_source input;
  tw_need_room();
  uint64_t until = ms < 0 ? TW_NEVER : tw_in_ms(ms);
  tw_lock_tasks();
  char *bytes = 0;
  for (bool again = false; tw_wait_for(&input, &input.in, until, again) == TW_READY; again = true) {
    tw_unlock_tasks();
    bytes = resized(0, (size_t)most);
    struct reading r = {.fd = input.fd, .bytes = bytes, .most = (size_t)most};
    tw_call(read_outside, &r);
    tw_lock_tasks();
    if (r.error != EINTR && r.error != EAGAIN) {
      // An error is the end as well, or a program that reads until the end would never stop.
      *length = r.n > 0 ? (size_t)r.n : 0;
      tw_end_use(&input, &input.in);
      break;
    }
    free(bytes);
    bytes = 0;
  }
  tw_unlock_tasks();
  return bytes;
}

static bool child_has_ended(void *what) {
  struct child *c = what;
  return tw_process_has_ended(c->process, &c->status);
}
// Only for one that runs, or has ended without anybody asking. All wait for the same pipe, where one byte can stand for
// several that have ended.
int tw_wait_for_process(pid_t process) {
  static struct tw_source ended = {.in = {.take = tw_forget_ended_processes, .answers = child_has_ended}};
  tw_need_room();
  // Whoever finds out that it has ended writes there.
  struct child *c = resized(0, sizeof *c);
  *c = (struct child){.process = process};
  tw_lock_tasks();
  if (!child_has_ended(c)) {
    ended.fd = tw_ended_processes();
    wait_in_line(&ended, &ended.in, TW_NEVER, false, false, c);
  }
  tw_unlock_tasks();
  int status = c->status;
  free(c);
  return status;
}

// ── The outside ───────────────────────────────────────────────────────────────────────────

static void make_alarm(void) {
  // So that nobody else does it meanwhile.
  asker.waits = true;
  asker.was_told = true;
  tw_unlock_tasks();
  if (!tw_new_pipe(alarm_pipe, &(int){0})) tw_die("the system has no pipe for a thread that waits");
  for (int i = 0; i < 2; i++) fcntl(alarm_pipe[i], F_SETFL, O_NONBLOCK);
  tw_lock_tasks();
  asker.waits = false;
}

static int ms_until(uint64_t until) {
  if (until == TW_NEVER) return -1;
  // A little longer rather than a little shorter.
  uint64_t now = tw_nanoseconds(), left = until > now ? (until - now + MS - 1) / MS : 0;
  return left > INT32_MAX ? INT32_MAX : (int)left;
}

// For the thread that waits, while it does something else (twinkle_idle.c).
static bool work_has_come(void) {
  return poll(asker.asked, asker.count + (alarm_pipe[0] >= 0), 0) || asker.until <= tw_nanoseconds();
}

// Waits without the lock, for up to `ms`. The answers are in the copy.
static __attribute__((noinline)) int wait_for_system(int ms, uint64_t until, int *error) {
  bool has_alarm = alarm_pipe[0] >= 0;
  uint32_t count = source_count;
  if (asker.room <= count) {
    asker.room = 2 * count + 1;
    asker.asked = resized(asker.asked, asker.room * sizeof *asker.asked);
    asker.questions = resized(asker.questions, asker.room * sizeof *asker.questions);
  }
  if (count) memcpy(asker.asked, asked, count * sizeof *asked);
  if (count) memcpy(asker.questions, questions, count * sizeof *questions);
  if (has_alarm) asker.asked[count] = (struct pollfd){.fd = alarm_pipe[0], .events = POLLIN};
  asker.waits = true;
  asker.until = until;
  asker.count = count;
  asker.asks_too_little = asker.was_told = false;
  check_asks();
  int found;
  for (;;) {
    bool others_work = tw_others_work();
    int idle_after = tw_idle_after(others_work);
    bool can_be_idle = idle_after >= 0 && (ms < 0 || idle_after < ms);
    tw_unlock_tasks();
    tw_outside_begin();
    tw_check_outside();
    found = poll(asker.asked, count + has_alarm, can_be_idle ? idle_after : ms);
    *error = tw_errno();
    tw_outside_end();
    tw_lock_tasks();
    if (found || !can_be_idle) break;
    if (!others_work && !tw_others_work()) {
      tw_unlock_tasks();
      tw_use_idle_time(work_has_come);
      tw_lock_tasks();
    }
    ms = ms_until(until);
  }
  asker.waits = false;
  asker.until = 0;
  asker.count = 0;
  close_late();
  if (found > 0 && has_alarm && asker.asked[count].revents) {
    char bytes[16];
    while (read(alarm_pipe[0], bytes, sizeof bytes) > 0) {}
    found--;
  }
  return found;
}

static bool is_due(void) { return ready_count || (heap_count && (heap[0]->pauses || heap[0]->until <= tw_nanoseconds())); }

// Until something is due, or a task is ready. Or until nobody waits any more: another thread can end the last wait, and only a thread that
// comes back ends the program.
static void ask_the_system(void) {
  if (tw_has_other_threads() && alarm_pipe[0] < 0) {
    make_alarm();
    // Others had the lock, and can have ended the last wait.
    if (!somebody_waits()) return;
  }
  do {
    struct tw_wait *next = heap_count ? heap[0] : 0;
    int ms = tw_somebody_is_ready() ? 0 : -1;
    if (next && ms) ms = next->pauses ? 0 : ms_until(next->until);
    check_books();
    int found = 0, error = 0;
    uint32_t count = source_count;
    struct pollfd *answers = asked;
    if (ms) {
      found = wait_for_system(ms, next ? next->until : TW_NEVER, &error);
      answers = asker.asked;
    } else if (count) {
      found = poll(asked, count, 0);
      error = tw_errno();
    }
    if (found < 0 && error != EINTR && error != EAGAIN) tw_die("the system cannot wait for so many connections at once");
    // From the end, because a source that nobody wants to know more about leaves its place to the last one. Any
    // answer means that reading or writing will tell more, also an error.
    for (uint32_t i = count; found > 0 && i--;) {
      short events = answers[i].revents;
      if (!events) continue;
      found--;
      if (ms && (i >= source_count || questions[i] != asker.questions[i])) continue;
      struct tw_source *s = sources[i];
      if (events & ~POLLOUT && wants(&s->in)) serve(&s->in);
      if (events & ~POLLIN && wants(&s->out)) serve(&s->out);
      ask_for(s);
    }
  } while (!is_due() && !tw_somebody_is_ready() && somebody_waits());
}

static void wake_first(void) {
  struct tw_wait *w = heap[0];
  take_from_heap(w);
  if (w->outcome == TW_READY) {
    ready_count--;
  } else if (w->source) {
    leave_line(w);
    check_has_left(w);
    ask_for(w->source);
    w->source = 0; // Another task may close it before this one has its turn.
  }
  tw_wake(w->who);
}

static void look_outside(void) {
  bool others_are_ready = tw_somebody_is_ready(), all = others_are_ready && tw_outside_first == TW_ALL_DUE_FIRST;
  tw_outside_first = TW_READY_FIRST;
  // Whoever has an answer by now must not be told that its time is over.
  if (all || !ready_count) ask_the_system();
  if (!others_are_ready) look_count++;
  check_books();
  if (!is_due()) return;
  do wake_first();
  while (all && is_due());
}

static bool is_asked(void) { return asker.waits; }
static uint64_t looks(void) { return look_count; }
static bool must_be_told(bool all_work) {
  check_asker();
  if (!asker.waits || asker.was_told || !(all_work || asker.asks_too_little)) return false;
  return asker.was_told = true;
}
static void tell(void) {
  // A full pipe says enough already.
  if (write(alarm_pipe[1], "", 1) < 0) {}
}

static const struct tw_outside outside = {
    .needs_somebody = needs_somebody,
    .is_asked = is_asked,
    .look = look_outside,
    .looks = looks,
    .pause = pause_for_outside,
    .must_be_told = must_be_told,
    .tell = tell,
};
