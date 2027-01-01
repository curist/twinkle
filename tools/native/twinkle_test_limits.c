// See twinkle_test_limits.h.
#include "twinkle_test_limits.h"
#include "twinkle_scheduler.h"
#include "twinkle_tests.h"
#include "twinkle_where.h"

#include <poll.h>
#include <signal.h>
#include <sys/resource.h>
#include <time.h>
#include <unistd.h>
#undef errno
#pragma GCC poison errno // tw_errno is the way to it

static struct tw_stopped *stopped;
static int asked;
static bool has_limits;
static uint64_t began;

static int64_t worked_by(int who) {
  struct rusage used;
  getrusage(who, &used);
  return ((int64_t)used.ru_utime.tv_sec + used.ru_stime.tv_sec) * 1000000 + used.ru_utime.tv_usec + used.ru_stime.tv_usec;
}

// On macOS CLOCK_MONOTONIC also counts while the machine sleeps. No test fails since somebody closed a laptop.
uint64_t tw_nanoseconds_awake(void) {
#ifdef __APPLE__
  return clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
#else
  return tw_nanoseconds();
#endif
}

// ── The end ───────────────────────────────────────────────────────────────────────────────

// On a stack of ours, like all code that looks at tasks or shows something.
static void say_where(void) {
  // The output is complete up to here, if nobody hangs while it prints.
  tw_take_output(TW_ANSWER_MS);
  tw_test_report_begins();
  tw_show_places(tw_find_tasks(), has_limits ? "the test" : "the top level");
}

static _Noreturn void stop(void) {
  // From now on the end comes in any case, whoever has which lock.
  signal(SIGALRM, SIG_DFL);
  sigset_t alarms;
  sigemptyset(&alarms);
  sigaddset(&alarms, SIGALRM);
  pthread_sigmask(SIG_UNBLOCK, &alarms, 0);
  alarm(TW_TEST_SAYS_S);

  static struct tw_thread me;
  struct tw_thread *nobody = 0;
  // Another thread ends the program already. Either it does so now, or it hangs there.
  if (!__atomic_compare_exchange_n(&tw_ends, &nobody, &me, false, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
    for (;;) pause();
  }
  struct tw_state *stack = tw_new_stack();
  if (!stack) _exit(1);
  stack->room.thread = &me;
  me.stack = stack;
#ifdef TW_ASAN
  __sanitizer_start_switch_fiber(0, tw_start_of_stack(stack), TW_STACK_SIZE);
#endif
  void *never;
  tw_switch(&never, tw_new_place((char *)stack, say_where));
  __builtin_unreachable();
}

// ── Watching ──────────────────────────────────────────────────────────────────────────────

// How long no limit can be reached, in ms: not before all processors have worked for what is left.
static int until_next_look(int64_t took, int64_t worked) {
  if (!has_limits) return -1;
  static long processors;
  if (!processors) processors = sysconf(_SC_NPROCESSORS_ONLN);
  int64_t clock = TW_TEST_CLOCK_MS - took / 1000, work = (TW_TEST_WORK_MS - worked / 1000) / (processors > 0 ? processors : 1);
  int64_t least = clock < work ? clock : work;
  // Not all the time in the end.
  return least < 20 ? 20 : (int)least;
}

static void *watch(void *unused) {
  for (;;) {
    int64_t took = (int64_t)(tw_nanoseconds_awake() - began) / 1000, worked = worked_by(RUSAGE_SELF) + worked_by(RUSAGE_CHILDREN);
    struct pollfd end = {.fd = asked, .events = POLLIN};
    enum tw_why why = TW_NOT_STOPPED;
    if (has_limits && worked >= (int64_t)TW_TEST_WORK_MS * 1000) why = TW_WORKED_LONG;
    else if (has_limits && took >= (int64_t)TW_TEST_CLOCK_MS * 1000) why = TW_TOOK_LONG;
    else if (poll(&end, 1, until_next_look(took, worked)) > 0) why = TW_WAS_ASKED;
    if (!why) continue;
    *stopped = (struct tw_stopped){why, took, worked};
    stop();
  }
}

void tw_watch_test(struct tw_stopped *says, int asks, bool is_limited) {
  stopped = says;
  asked = asks;
  has_limits = is_limited;
  began = tw_nanoseconds_awake();
  if (!tw_start_thread(watch, 0, false)) tw_die("the system gives no thread to look after the test");
}

// ── For people ────────────────────────────────────────────────────────────────────────────

static const char *seconds(int64_t us, char *text, size_t size) {
  if (us < 1000000) snprintf(text, size, "%" PRId64 " ms", us / 1000);
  else if (us / 100000 % 10) snprintf(text, size, "%" PRId64 ".%" PRId64 " s", us / 1000000, us / 100000 % 10);
  else snprintf(text, size, "%" PRId64 " s", us / 1000000);
  return text;
}

void tw_say_why_stopped(const struct tw_stopped *s, char *text, size_t size) {
  char limit[32], worked[32];
  if (s->why == TW_WORKED_LONG) {
    snprintf(text, size, "error: stopped after %s of work", seconds((int64_t)TW_TEST_WORK_MS * 1000, limit, sizeof limit));
    return;
  }
  seconds((int64_t)TW_TEST_CLOCK_MS * 1000, limit, sizeof limit);
  seconds(s->worked, worked, sizeof worked);
  snprintf(text, size, s->worked < s->took / 4 ? "error: stopped after %s. It worked for %s, and waited the rest of the time" : "error: stopped after %s. It worked for %s of processor time",
           limit, worked);
}
