// A part of twinkle_wait.c in programs that are built with -DTW_CHECK_WAITS, which is for tests: before the system is asked, this
// looks whether what is written down about those that wait is right. A mistake there usually means that somebody is
// never woken. So the program ends with a message, instead of waiting forever.
#pragma once

#include <sys/wait.h>

// All that wait, also those that were told to go on and have not done so yet.
static struct tw_wait *all_waits;
// Independent of all lists. No walk through one of them is longer, so none goes on forever if a list leads into itself.
static uint32_t wait_count;
// Counts how often anybody waited, for tests that must not try the same thing twice without a pause.
unsigned long long tw_times_waited;

static _Noreturn void wrong(const char *what) {
  char text[160];
  snprintf(text, sizeof text, "internal: while tasks wait, %s", what);
  tw_die(text);
}

#define WAITS(w) ((uintptr_t)(w) ^ 0x5741495453)
static void check_begins(struct tw_wait *w) {
  w->waits = WAITS(w);
  w->other = all_waits;
  all_waits = w;
  wait_count++;
  tw_times_waited++;
}
static void check_ends(struct tw_wait *w) {
  if (w->source && w->outcome == TW_TOO_LATE) wrong("one whose time is over could use a connection that is closed");
  struct tw_wait **at = &all_waits;
  for (uint32_t left = wait_count; *at != w; at = &(*at)->other) {
    if (!left-- || !*at) wrong("one that waited is not among all that wait");
  }
  *at = w->other;
  w->waits = 0;
  wait_count--;
}

// Goes through a line, and says whether one is in it.
static bool is_in_line(const struct tw_side *side, const struct tw_wait *wanted) {
  bool found = false;
  uint32_t left = wait_count;
  for (const struct tw_wait *w = side->first; w; w = w->next) {
    if (w->waits != WAITS(w)) wrong("one that has gone on is still in a line");
    if (!left--) wrong("a line has no end");
    found |= w == wanted;
  }
  return found;
}
static void check_is_in_line(const struct tw_wait *w) {
  if (!is_in_line(w->side, w)) wrong("one that leaves its line is not in it");
}
static void check_line_ends(const struct tw_side *side) { is_in_line(side, 0); }

static bool is_there_already(const struct tw_wait *w) { return w->outcome == TW_READY; }

static void check_heap(void) {
  uint32_t there = 0;
  for (uint32_t i = 0; i < heap_count; i++) {
    const struct tw_wait *w = heap[i], *first = heap[0];
    if (w->waits != WAITS(w)) wrong("one that has gone on is still in the heap");
    if (w->place != i + 1) wrong("one does not know its place in the heap");
    if (w->until < first->until || (w->until == first->until && w->number < first->number)) wrong("the first one is not the one that is due next");
    if (is_there_already(w)) {
      there++;
      if (w->until != w->since) wrong("one that has its answer is not due since it began to wait");
    }
  }
  if (there != ready_count) wrong("the number of those that have their answer is wrong");
}

// Marks who is in the line.
static void check_line(struct tw_side *side) {
  check_line_ends(side);
  const struct tw_wait *last = 0;
  for (struct tw_wait *w = side->first; w; w = w->next) {
    if (w->side != side || w->is_in_line) wrong("a line leads into another one");
    w->is_in_line = true;
    last = w;
  }
  if (side->last != last) wrong("a line does not know its last one");
}
static void check_has_left(const struct tw_wait *w) {
  if (is_in_line(w->side, w)) wrong("one whose time is over is still in its line");
}
static bool should_ask(const struct tw_side *side) { return side->first && !side->first->rests && !side->served && !side->in_use; }
static int events_for(const struct tw_source *s) { return (should_ask(&s->in) ? POLLIN : 0) | (should_ask(&s->out) ? POLLOUT : 0); }

static void check_books(void) {
  check_heap();
  uint32_t count = 0;
  for (struct tw_wait *w = all_waits; w; w = w->other) {
    w->is_in_line = false;
    if (count++ == wait_count) wrong("the list of all that wait has no end");
  }
  if (count != wait_count) wrong("the list of all that wait has lost one");
  for (struct tw_wait *w = all_waits; w; w = w->other) {
    if (w->source && w->side->first == w) check_line(w->side);
  }
  for (struct tw_wait *w = all_waits; w; w = w->other) {
    // The source of one that was stopped may be gone, and one whose time is over has left.
    bool should = w->source && w->outcome == TW_TOO_LATE && (w->until == TW_NEVER || w->place);
    if (should != w->is_in_line) wrong(should ? "one is not in the line that it waits in" : "one that has its answer is still in a line");
    if (should && w->child_has_ended) wrong("one waits for a program that had ended");
    if (should && events_for(w->source) && !w->source->place) wrong("the system is not asked what somebody wants to know");
  }
  for (uint32_t i = 0; i < source_count; i++) {
    const struct tw_source *s = sources[i];
    if (s->place != i + 1) wrong("something open does not know its place among what the system is asked");
    if (asked[i].fd != s->fd) wrong("the system is asked about another number");
    if (!asked[i].events) wrong("the system is asked about something that nobody waits for");
    if (asked[i].events != events_for(s)) wrong("the system is asked for something else than what is waited for");
  }
}

// This would never come back.
static void check_asks(void) {
  if (!heap_count && !source_count) wrong("a thread waits for the system, and nobody waits for anything");
}

static void check_closes(int fd) {
  for (uint32_t i = 0; asker.waits && i < asker.count; i++) {
    if (asker.asked[i].fd == fd) wrong("a number is closed while the system is asked about it");
  }
}

// Another thread waits for the system, and nobody will tell it to come back. Whenever the lock is given back, what it knows has to do.
static void check_asker(void) {
  if (!asker.waits || asker.was_told || asker.asks_too_little) return;
  if (late_count) wrong("nobody comes back to close what the system was asked about");
  if (heap_count && heap[0]->until < asker.until) wrong("nobody comes back in time for the one that is due next");
  for (uint32_t i = 0; i < source_count; i++) {
    bool is_known = false;
    for (uint32_t j = 0; j < asker.count; j++) is_known |= asker.questions[j] == questions[i];
    if (!is_known) wrong("nobody asks the system what somebody has begun to wait for");
  }
}

// Of programs that this one started: which have ended when the pipe is about to be read. One that ends afterwards writes into
// it again, so nothing depends on when that is.
static void check_children_before(struct tw_side *side) {
  check_line_ends(side);
  for (struct tw_wait *w = side->first; w; w = w->next) {
    siginfo_t about = {0};
    const struct child *c = w->what;
    w->child_has_ended = !waitid(P_PID, (id_t)c->process, &about, WEXITED | WNOHANG | WNOWAIT) && about.si_pid;
  }
}
