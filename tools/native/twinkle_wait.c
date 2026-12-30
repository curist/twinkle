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
// Nothing here is for one thread only: with several, all of it is theirs together, and the lock of the scheduler is for it too.
#include "twinkle_wait.h"
#include "twinkle_process.h"
#include "twinkle_threads.h"
#include "twinkle_turns.h"

#include <poll.h>
#undef errno
#pragma GCC poison errno // tw_errno is the way to it

#define MS ((uint64_t)1000000)

static struct tw_wait **heap;
static uint32_t heap_count, heap_room;
static uint32_t ready_count; // of those in the heap, which the system named
static uint64_t last_number;

// What the system is asked about, and whose it is.
static struct pollfd *asked;
static struct tw_source **sources;
static uint32_t source_count, source_room;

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
  if (heap_count == heap_room) {
    heap_room = heap_room ? 2 * heap_room : 16;
    heap = resized(heap, heap_room * sizeof *heap);
  }
  heap_count++;
  settle(w, heap_count - 1);
}
static void take_from_heap(struct tw_wait *w) {
  struct tw_wait *last = heap[--heap_count];
  if (last != w) settle(last, w->place - 1);
  w->place = 0;
}

// ── Sources ───────────────────────────────────────────────────────────────────────────────

static bool wants(const struct tw_side *side) { return side->first && !side->served && !side->first->rests; }

// Asks the system about exactly what somebody wants to know. A source has one entry for both sides, because there
// may not be more entries than numbers that the program can have.
static __attribute__((noinline)) void ask_for(struct tw_source *s) {
  short events = (short)((wants(&s->in) ? POLLIN : 0) | (wants(&s->out) ? POLLOUT : 0));
  if (events) {
    if (!s->place) {
      if (source_count == source_room) {
        source_room = source_room ? 2 * source_room : 16;
        asked = resized(asked, source_room * sizeof *asked);
        sources = resized(sources, source_room * sizeof *sources);
      }
      sources[source_count++] = s;
      s->place = source_count;
    }
    asked[s->place - 1] = (struct pollfd){.fd = s->fd, .events = events};
  } else if (s->place) {
    uint32_t i = s->place - 1;
    source_count--;
    asked[i] = asked[source_count];
    sources[i] = sources[source_count];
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
  tw_need_room();
  stop_side(&source->in);
  stop_side(&source->out);
  ask_for(source);
}

// ── Waiting ───────────────────────────────────────────────────────────────────────────────

uint64_t tw_in_ms(int64_t ms) {
  uint64_t now = tw_nanoseconds();
  if (ms < 0) ms = 0;
  return (uint64_t)ms > (TW_NEVER - now) / MS ? TW_NEVER : now + (uint64_t)ms * MS;
}

static bool look_outside(void);
static bool pause_for_outside(void);

static struct tw_wait new_wait(uint64_t until) {
  tw_look_outside = look_outside;
  tw_pause = pause_for_outside;
  return (struct tw_wait){
      .who = tw_task_that_runs(), .since = tw_nanoseconds(), .until = until, .number = ++last_number, .outcome = TW_TOO_LATE};
}

static enum tw_outcome wait_in_line(struct tw_source *source, struct tw_side *side, uint64_t until, bool before_others, bool rests, void *what) {
  tw_need_room();
  struct tw_wait w = new_wait(until);
  w.source = source;
  w.side = side;
  w.rests = rests;
  w.what = what;
  if (before_others) {
    w.next = side->first;
    side->first = &w;
    if (!side->last) side->last = &w;
  } else {
    if (side->last) side->last->next = &w;
    else side->first = &w;
    side->last = &w;
  }
  ask_for(source);
  if (until != TW_NEVER) add_to_heap(&w);
  check_begins(&w);
  tw_park();
  check_ends(&w);
  if (w.source && side->served == &w) {
    side->served = 0;
    ask_for(source);
  }
  return w.outcome;
}

enum tw_outcome tw_wait_for(struct tw_source *source, struct tw_side *side, uint64_t until, bool before_others) {
  return wait_in_line(source, side, until, before_others, false, 0);
}
enum tw_outcome tw_rest(struct tw_source *source, struct tw_side *side, uint64_t until) {
  return wait_in_line(source, side, until, true, true, 0);
}

void tw_sleep(int64_t ms) {
  // JavaScript has no shorter time, and so no difference between 0 and 1.
  tw_need_room();
  struct tw_wait w = new_wait(tw_in_ms(ms < 1 ? 1 : ms));
  add_to_heap(&w);
  check_begins(&w);
  tw_park();
  check_ends(&w);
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

// Ends the turn, and lets the outside have the next one.
static void step_back(void) {
  uint64_t now = tw_nanoseconds();
  note_step_back(now);
  struct tw_wait w = new_wait(now + MS);
  w.pauses = true;
  add_to_heap(&w);
  tw_outside_first = true;
  check_begins(&w);
  tw_park();
  check_ends(&w);
}
static bool pause_for_outside(void) {
  if (!heap_count && !source_count) return false;
  step_back();
  return true;
}

void tw_yield(void) {
  tw_need_room();
  if (is_time_to_step_back()) {
    step_back();
  } else {
    tw_wake(tw_task_that_runs());
    tw_park();
  }
}

// Another process can have the same input, and be faster. Then there is nothing to read, and this waits again until the same time.
char *tw_read_input(int64_t most, int64_t ms, size_t *length) {
  static struct tw_source input;
  uint64_t until = ms < 0 ? TW_NEVER : tw_in_ms(ms);
  for (bool again = false;; again = true) {
    if (tw_wait_for(&input, &input.in, until, again) != TW_READY) return 0;
    char *bytes = resized(0, (size_t)most);
    ssize_t n = read(input.fd, bytes, (size_t)most);
    int error = n < 0 ? tw_errno() : 0;
    if (error != EINTR && error != EAGAIN) {
      // An error is the end as well, or a program that reads until the end would never stop.
      *length = n > 0 ? (size_t)n : 0;
      return bytes;
    }
    free(bytes);
  }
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
  struct child c = {.process = process};
  if (child_has_ended(&c)) return c.status;
  ended.fd = tw_ended_processes();
  wait_in_line(&ended, &ended.in, TW_NEVER, false, false, &c);
  return c.status;
}

// ── The outside ───────────────────────────────────────────────────────────────────────────

// Until something is due.
static void ask_the_system(void) {
  tw_flush_output();
  for (;;) {
    struct tw_wait *next = heap_count ? heap[0] : 0;
    int ms = -1;
    if (next) {
      // A little longer rather than a little shorter.
      uint64_t now = tw_nanoseconds(), left = !next->pauses && next->until > now ? (next->until - now + MS - 1) / MS : 0;
      ms = left > INT32_MAX ? INT32_MAX : (int)left;
    }
    check_books();
    int found = 0, error = 0;
    if (ms) {
      tw_nobody_runs(true);
      tw_outside_begin();
      found = poll(asked, source_count, ms);
      error = tw_errno();
      tw_outside_end();
      tw_nobody_runs(false);
    } else if (source_count) {
      found = poll(asked, source_count, 0);
      error = tw_errno();
    }
    if (found < 0 && error != EINTR && error != EAGAIN) tw_die("the system cannot wait for so many connections at once");
    // From the end, because a source that nobody wants to know more about leaves its place to the last one. Any
    // answer means that reading or writing will tell more, also an error.
    for (uint32_t i = source_count; found > 0 && i--;) {
      short events = asked[i].revents;
      if (!events) continue;
      found--;
      struct tw_source *s = sources[i];
      if (events & ~POLLOUT && wants(&s->in)) serve(&s->in);
      if (events & ~POLLIN && wants(&s->out)) serve(&s->out);
      ask_for(s);
    }
    if (ready_count || (heap_count && (heap[0]->pauses || heap[0]->until <= tw_nanoseconds()))) return;
  }
}

static bool look_outside(void) {
  tw_outside_first = false;
  if (!heap_count && !source_count) return false;
  if (!ready_count) ask_the_system();
  check_books();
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
  return true;
}
