// See twinkle_tests.h.
//
// **The process that waits** has one thread, and never goes on with the program. A lock can be taken when it splits, by whoever ends the program for lack
// of memory. So it uses nothing of the runtime that takes one, and ends with a message on its own if the system refuses something.
#include "twinkle_tests.h"
#include "twinkle_files.h"
#include "twinkle_on_thread.h"
#include "twinkle_processors.h"
#include "twinkle_scheduler.h"
#include "twinkle_start_image.h"
#include "twinkle_test_limits.h"

#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#undef errno
#pragma GCC poison errno // tw_errno is the way to it

uint32_t tw_tests_at_once = 1;
bool tw_prepares_tests;

// What a test tells the process that waits, in memory that both have.
struct told {
  bool at_end, has_report, has_counts;
  int64_t report_from; // the place in its output
  int64_t counts[3];
  struct tw_stopped stopped;
};

static int64_t blocks;
static enum { NO_TEST, WAITS, IS_BLOCK, IS_PROGRAM } what;
static int64_t number;
static struct told *mine;
// Where a test program writes what it says about times. `twk` shows nothing of it as output.
static int notes = -1;

bool tw_is_test(void) { return what != NO_TEST; }
int64_t tw_chosen_test(void) { return number; }

// ── What a test tells ─────────────────────────────────────────────────────────────────────

bool tw_test_tells(int64_t passed, int64_t failed, int64_t left_out, const char *times, size_t size) {
  if (what != IS_PROGRAM) return false;
  // The last ones count, as with the numbers.
  if (ftruncate(notes, 0) || lseek(notes, 0, SEEK_SET) || tw_write_all(notes, times, size)) tw_die("cannot write down how long the tests took");
  mine->counts[0] = passed, mine->counts[1] = failed, mine->counts[2] = left_out;
  mine->has_counts = true;
  return true;
}

void tw_test_reaches_end(void) {
  if (mine) mine->at_end = true;
}

// The messages are those of `EndOfTest` in tools/js_runtime/runtime.mjs. tests_check.py compares them.
void tw_check_exit_of_test(int64_t code) {
  if (what != IS_BLOCK && (what != IS_PROGRAM || code & 255)) return;
  char message[240];
  snprintf(message, sizeof message, what == IS_BLOCK ? "proc.exit(%" PRId64 ") ended the program before the end of the test"
           : "proc.exit(%" PRId64 ") ended the test program, which skips the tests that are left. When all tests are done, let the program run to its end instead", code);
  tw_die(message);
}

// The output of a test program is that of `twk`, where its report belongs too.
void tw_test_report_begins(void) {
  if (what != IS_BLOCK) return;
  struct stat output;
  if (fstat(2, &output)) return;
  mine->report_from = output.st_size;
  mine->has_report = true;
}

// ── The process that waits ────────────────────────────────────────────────────────────────

static struct running {
  pid_t process; // 0 for none
  int64_t test;
  int output; // for what it prints, or for the notes of a test program
  uint64_t started, started_awake; // the second by the clock of the limits
} *running;
static struct told *told; // of each of these
static uint32_t running_count;
// A byte of 0 when a test has ended, or the signal that somebody sent.
static int news[2];
// Nobody writes here. When the other end closes, all tests that run say where they are, and end (twinkle_test_limits.h). So they do as well if this process is gone.
static int asks[2];
// The signal of who wants to know that, and from when on nobody waits for an answer.
static int interrupted_by;
static uint64_t last_answers;

// Each test and what it starts are a group of processes. So who interrupts all of it with the keyboard reaches `twk` and the process that waits, which
// ends the tests, and no test seems to have ended by itself.
static void kill_all(void) {
  for (uint32_t i = 0; i < tw_tests_at_once; i++) {
    if (running[i].process) kill(-running[i].process, SIGKILL);
  }
}

// Whoever sees no more results says that the tests which are left did not run.
static _Noreturn void give_up(const char *message, int error) {
  tw_say("error: %s: %s\n", message, strerror(error));
  kill_all();
  _exit(1);
}

static void tell(const void *bytes, size_t size) {
  for (const char *at = bytes; size;) {
    ssize_t n = write(0, at, size);
    if (n < 0 && tw_errno() == EINTR) continue;
    if (n < 0) give_up("twk does not take the results", tw_errno());
    at += n, size -= (size_t)n;
  }
}

static void tell_part(int file, int64_t from, int64_t to) {
  char bytes[1 << 14];
  while (from < to) {
    size_t wanted = to - from < (int64_t)sizeof bytes ? (size_t)(to - from) : sizeof bytes;
    ssize_t n = pread(file, bytes, wanted, from);
    if (n < 0 && tw_errno() == EINTR) continue;
    // Who is left of the test could have made it shorter.
    if (n <= 0) give_up("cannot read what a test has printed", n ? tw_errno() : EIO);
    tell(bytes, (size_t)n);
    from += n;
  }
}

static void on_news(int signal) {
  int before = tw_errno();
  char byte = signal == SIGCHLD ? 0 : (char)signal;
  // If it is full, enough is in there.
  if (write(news[1], &byte, 1) < 0) {}
  tw_set_errno(before);
}

static sigset_t news_signals(void) {
  sigset_t all;
  sigemptyset(&all);
  sigaddset(&all, SIGCHLD);
  sigaddset(&all, SIGINT);
  sigaddset(&all, SIGTERM);
  return all;
}

static void prepare_to_wait(void) {
  running = calloc(tw_tests_at_once, sizeof *running);
  told = mmap(0, tw_tests_at_once * sizeof *told, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANON, -1, 0);
  if (!running || told == MAP_FAILED) tw_tests_at_once = 0, give_up("no memory for the tests", tw_errno());
  if (pipe(news) || pipe(asks)) give_up("no pipe for the tests", tw_errno());
  for (int i = 0; i < 2; i++) fcntl(news[i], F_SETFL, O_NONBLOCK), fcntl(asks[i], F_SETFD, FD_CLOEXEC);
  struct sigaction action = {.sa_handler = on_news, .sa_flags = SA_RESTART | SA_ONSTACK | SA_NOCLDSTOP};
  sigaction(SIGCHLD, &action, 0);
  sigaction(SIGINT, &action, 0);
  sigaction(SIGTERM, &action, 0);
}

// A file for all that a test prints, or for the notes of a test program. It has no name, and goes when nobody has it open any more. So a process that the
// test has left behind can keep it, and no other test ever gets the same one.
static int new_output(void) {
  const char *folder = getenv("TMPDIR");
  char path[4096];
  snprintf(path, sizeof path, "%s/twinkle-test-XXXXXX", folder && *folder ? folder : "/tmp");
  int file = mkstemp(path);
  if (file < 0) give_up("no file for the output of a test", tw_errno());
  unlink(path);
  fcntl(file, F_SETFD, FD_CLOEXEC);
  return file;
}

// What a program that starts finds, and what this one has forgotten or must not share.
static void begin_test(struct running *r) {
  what = blocks ? IS_BLOCK : IS_PROGRAM;
  number = r->test;
  mine = &told[r - running];
  setpgid(0, 0);
  int empty = open("/dev/null", O_RDONLY);
  if (empty < 0 || dup2(empty, 0) < 0 || (blocks && (dup2(r->output, 1) < 0 || dup2(r->output, 2) < 0))) _exit(1);
  close(empty);
  if (!blocks && (notes = fcntl(r->output, F_DUPFD_CLOEXEC, 0)) < 0) _exit(1);
  // What it printed is there however it ends, also if the system or a library in C ends it.
  if (blocks) setvbuf(stdout, 0, _IOLBF, 0);
  close(news[0]);
  close(news[1]);
  close(asks[1]);
  for (uint32_t i = 0; i < tw_tests_at_once; i++) {
    if (running[i].process || &running[i] == r) close(running[i].output);
  }
  // Those of a new process. A signal that came for the other one is not waiting here.
  signal(SIGCHLD, SIG_DFL);
  signal(SIGINT, SIG_DFL);
  signal(SIGTERM, SIG_DFL);
  // Nobody else may get these random numbers.
  TW_STATE->room.thread->random_left = 0;
  // macOS does not hand on the stack for faults.
  tw_handle_faults();
  tw_watch_test(&mine->stopped, asks[0], what == IS_BLOCK);
}

// True in the test. In the other process this gives false, also if the system has no room for one more process while others run: when one of
// these has ended, there may be some.
static bool start(int64_t test, bool *has_started) {
  struct running *r = running;
  while (r->process) r++;
  told[r - running] = (struct told){0};
  *r = (struct running){.test = test, .output = new_output(), .started = tw_nanoseconds(), .started_awake = tw_nanoseconds_awake()};
  sigset_t held = news_signals(), before;
  sigprocmask(SIG_BLOCK, &held, &before);
  pid_t process = fork();
  int error = process < 0 ? tw_errno() : 0;
  if (!process) begin_test(r);
  sigprocmask(SIG_SETMASK, &before, 0);
  if (!process) return true;
  if (process < 0) {
    close(r->output);
    if (!running_count) give_up("the system starts no process for a test", error);
  }
  *has_started = process > 0;
  if (*has_started) r->process = process, running_count++, setpgid(process, process);
  return false;
}

static int64_t microseconds(struct timeval t) { return (int64_t)t.tv_sec * 1000000 + t.tv_usec; }

// The process that ran this test is gone. `status` is what the system says about that, and `used` what it used.
static void tell_result(struct running *r, int status, const struct rusage *used) {
  const struct told *t = &told[r - running];
  struct stat output = {0};
  if (fstat(r->output, &output)) give_up("cannot read what a test has printed", tw_errno());
  int code = WIFSIGNALED(status) ? 128 + WTERMSIG(status) : WEXITSTATUS(status);
  int64_t printed = t->has_report ? t->report_from : output.st_size;
  // A test program says with a code that it has failed, or it has shown an error already.
  bool explains = t->has_report || (code && !WIFSIGNALED(status) && !blocks);
  char reason[300] = "";
  // One that was done just then has nothing to say.
  enum tw_why why = t->at_end && !code ? TW_NOT_STOPPED : t->stopped.why;
  if (why == TW_WORKED_LONG || why == TW_TOOK_LONG) {
    tw_say_why_stopped(&t->stopped, reason, sizeof reason);
    // Nobody waits for what it has started.
    kill(-r->process, SIGKILL);
    if (t->has_report && output.st_size > printed) snprintf(reason + strlen(reason), sizeof reason - strlen(reason), "\n\n");
    else snprintf(reason + strlen(reason), sizeof reason - strlen(reason), "\n\nIt did not say where it was.");
  } else if (why == TW_WAS_ASKED) {
    kill(-r->process, SIGKILL);
  } else if (WIFSIGNALED(status) && !t->has_report) {
    snprintf(reason, sizeof reason, "error: the process of the test was ended by signal %d (%s)", WTERMSIG(status), strsignal(WTERMSIG(status)));
  } else if (!explains && !(t->at_end && !code)) {
    snprintf(reason, sizeof reason, "error: the process of the test ended with code %d, before the end of the test", code);
  }
  struct tw_result result = {
    .test = r->test,
    .was_stopped = why != TW_NOT_STOPPED,
    .was_interrupted = why == TW_WAS_ASKED,
    .code = t->at_end && !code ? 0 : code ? code : 1,
    .has_counts = t->has_counts,
    .counts = {t->counts[0], t->counts[1], t->counts[2]},
    .took = (int64_t)((tw_nanoseconds() - r->started) / 1000),
    .worked = microseconds(used->ru_utime) + microseconds(used->ru_stime),
    .printed = (uint64_t)printed,
    .report = strlen(reason) + (t->has_report ? (uint64_t)(output.st_size - printed) : 0),
  };
  tell(&result, sizeof result);
  tell_part(r->output, 0, printed);
  tell(reason, strlen(reason));
  if (t->has_report) tell_part(r->output, printed, output.st_size);
  close(r->output);
  r->process = 0;
  running_count--;
}

// Nobody wants to know how they went.
static _Noreturn void stop_tests(void) {
  kill_all();
  _exit(128);
}

// Somebody interrupts the tests. Those that run say where they are, as that is when one asks why it hangs, and no others start.
static void ask_tests(int signal) {
  if (interrupted_by) return;
  interrupted_by = signal;
  last_answers = tw_nanoseconds_awake() + 2 * (uint64_t)TW_TEST_SAYS_S * 1000000000;
  close(asks[1]);
}

// A test ends by itself at a limit. This is for one that cannot, because it is another program by now, or stands still.
static uint64_t last_moment(const struct running *r) {
  uint64_t limit = blocks ? r->started_awake + (uint64_t)TW_TEST_CLOCK_MS * 1000000 + 2 * (uint64_t)TW_TEST_SAYS_S * 1000000000 : UINT64_MAX;
  return interrupted_by && last_answers < limit ? last_answers : limit;
}
// How long nobody has to be ended, in ms, or -1 if that never happens.
static int end_late_ones(void) {
  uint64_t next = UINT64_MAX, now = tw_nanoseconds_awake();
  for (uint32_t i = 0; i < tw_tests_at_once; i++) {
    struct running *r = &running[i];
    if (!r->process) continue;
    uint64_t last = last_moment(r);
    if (last > now) {
      next = last < next ? last : next;
      continue;
    }
    struct tw_stopped *s = &told[i].stopped;
    if (!s->why) *s = (struct tw_stopped){interrupted_by ? TW_WAS_ASKED : TW_TOOK_LONG, (int64_t)(now - r->started_awake) / 1000, 0};
    kill(-r->process, SIGKILL);
  }
  if (next == UINT64_MAX) return -1;
  uint64_t ms = (next - now) / 1000000 + 1;
  return ms < INT32_MAX ? (int)ms : INT32_MAX;
}

// Sleeps until something happens. Nobody waits for the end of an output, only for that of a process.
static void wait_for_news(void) {
  struct pollfd places[2] = {{.fd = news[0], .events = POLLIN}, {.fd = 0, .events = POLLIN}};
  if (poll(places, 2, end_late_ones()) < 0) {
    if (tw_errno() != EINTR) give_up("cannot wait for the tests", tw_errno());
    return;
  }
  // `twk` sends nothing, so this is the end of it.
  if (places[1].revents) stop_tests();
  char bytes[64];
  for (ssize_t n; (n = read(news[0], bytes, sizeof bytes)) > 0;) {
    for (ssize_t i = 0; i < n; i++) {
      if (bytes[i]) ask_tests(bytes[i]);
    }
  }
  for (uint32_t i = 0; i < tw_tests_at_once; i++) {
    int status;
    struct rusage used;
    if (running[i].process && wait4(running[i].process, &status, WNOHANG, &used) > 0) tell_result(&running[i], status, &used);
  }
}

static void check_may_split(const char *reaches) {
  if (__atomic_load_n(&tw_threads_were_started, __ATOMIC_RELAXED)) tw_die("internal: a program with tests has started a thread before it splits");
  const struct tw_thread *me = TW_STATE->room.thread;
  if (me->has_tasks || me->has_output) tw_die("internal: a program with tests splits while it has a lock");
  if (tw_stopper && strcmp(reaches, "an error")) tw_die("internal: a program with tests splits during a collection");
  if (tw_output_is_left()) tw_die("internal: a program with tests has printed something before it splits");
}

void tw_split_for_tests(const char *reaches) {
  tw_prepares_tests = false;
  check_may_split(reaches);
  char *stats = getenv("TW_TEST_STATS");
  if (stats && strcmp(stats, "0")) tw_say("tests at a time: %u, each goes on from: %s\n", tw_tests_at_once, reaches);
  prepare_to_wait();
  int64_t count = blocks ? blocks : 1;
  for (int64_t next = 0; (next < count && !interrupted_by) || running_count;) {
    bool has_started = false;
    if (next < count && !interrupted_by && running_count < tw_tests_at_once) {
      if (start(blocks ? next : -1, &has_started)) return;
      next += has_started;
    }
    if (!has_started) wait_for_news();
  }
  _exit(interrupted_by ? 128 + interrupted_by : 0);
}

void tw_tests_begin(void) {
  tw_need_room();
  tw_prepares_tests = true;
}

void tw_begin_as_test(void) {
  blocks = tw_program.test_blocks;
  what = WAITS;
  uint32_t processors = tw_usable_processors("");
  if (blocks) tw_tests_at_once = blocks < processors ? (uint32_t)blocks : processors;
}

// ── In `twk` ──────────────────────────────────────────────────────────────────────────────

static struct {
  volatile pid_t process; // 0 for none
  volatile sig_atomic_t pending; // a signal caught before the process is known
  int connection;
  struct sigaction on_interrupt, on_end;
} tests;

// The tests end first, and say which they were. So `twk` goes on until then.
static void hand_on(int signal) {
  int before = tw_errno();
  if (tests.process) kill(tests.process, signal);
  else tests.pending = signal;
  tw_set_errno(before);
}

static int new_connection(int ends[2]) {
  int error = 0;
  tw_lock_new_files();
  if (socketpair(AF_UNIX, SOCK_STREAM, 0, ends) || fcntl(ends[0], F_SETFD, FD_CLOEXEC) || fcntl(ends[1], F_SETFD, FD_CLOEXEC)) error = tw_errno();
  tw_unlock_new_files();
  return error;
}

struct starting {
  const char *program; // 0 for this one, with the image
  struct tw_image_memory image;
  char *const *words;
  int error;
};
// All of it is one call, since the signals that wait are those of the thread, and the task can go on in another one after a call.
static void start_tests(void *c) {
  extern char **environ;
  struct starting *s = c;
  int ends[2];
  struct tw_image_start next = {.words = 0};
  if (!s->program && !tw_prepare_start(&s->image, s->words, &next)) {
    s->error = s->image.error;
    return;
  }
  if ((s->error = new_connection(ends))) {
    tw_set_errno(s->error);
    if (!s->program) tw_image_failed(&s->image, "there is no connection to the tests");
    return free(next.words);
  }
  posix_spawn_file_actions_t actions;
  posix_spawnattr_t attributes;
  posix_spawn_file_actions_init(&actions);
  posix_spawnattr_init(&attributes);
  posix_spawn_file_actions_adddup2(&actions, ends[1], 0);
  // Until there is somebody to hand it on to, a signal waits. The program itself starts with none held back.
  sigset_t held = news_signals(), before;
  pthread_sigmask(SIG_BLOCK, &held, &before);
  posix_spawnattr_setsigmask(&attributes, &before);
  posix_spawnattr_setflags(&attributes, POSIX_SPAWN_SETSIGMASK);
  // Handlers first, so a signal that arrives while the new process is still starting is caught. If it arrives before
  // `tests.process` is known, hand_on keeps it in `pending`.
  struct sigaction action = {.sa_handler = hand_on, .sa_flags = SA_RESTART | SA_ONSTACK};
  sigaction(SIGINT, &action, &tests.on_interrupt);
  sigaction(SIGTERM, &action, &tests.on_end);
  tests.pending = 0;
  pid_t process;
  tw_lock_new_files();
  if (s->program) {
    s->error = posix_spawn(&process, s->program, &actions, &attributes, s->words, environ);
  } else {
    // Only the tests get it, and only here.
    s->error = fcntl(s->image.file, F_SETFD, 0) ? tw_errno() : posix_spawn(&process, next.path, &actions, &attributes, next.words, environ);
    tw_set_errno(s->error);
    if (s->error) tw_image_failed(&s->image, TW_NO_NEW_START);
    else close(s->image.file);
  }
  tw_unlock_new_files();
  free(next.words);
  if (!s->error) {
    tests.process = process;
    tests.connection = ends[0];
    if (tests.pending) {
      int signal = tests.pending;
      tests.pending = 0;
      kill(tests.process, signal);
    }
  } else {
    sigaction(SIGINT, &tests.on_interrupt, 0);
    sigaction(SIGTERM, &tests.on_end, 0);
    tests.pending = 0;
    close(ends[0]);
  }
  pthread_sigmask(SIG_SETMASK, &before, 0);
  posix_spawnattr_destroy(&attributes);
  posix_spawn_file_actions_destroy(&actions);
  close(ends[1]);
}

static struct starting start_them(struct starting s) {
  if (tests.process) tw_die("internal: tests run already");
  tw_need_room();
  // Both write to the same place.
  tw_flush_output();
  tw_call(start_tests, &s);
  return s;
}
int tw_start_tests(const char *program, char *const words[]) {
  return start_them((struct starting){.program = program, .words = words}).error;
}
int tw_start_tests_from_memory(struct tw_image_memory *image, char *const words[]) {
  struct starting s = start_them((struct starting){.image = *image, .words = words});
  *image = s.image;
  return s.error;
}

// All of it, or false if the other side is gone.
static bool read_all(void *to, size_t size) {
  for (char *at = to; size;) {
    ssize_t n = read(tests.connection, at, size);
    if (n < 0 && tw_errno() == EINTR) continue;
    if (n <= 0) return false;
    at += n, size -= (size_t)n;
  }
  return true;
}

struct next {
  struct tw_result result;
  char *texts;
  int code;
  bool found;
};
static void next_result(void *c) {
  struct next *n = c;
  if (read_all(&n->result, sizeof n->result)) {
    size_t size = n->result.printed + n->result.report;
    if (!(n->texts = malloc(size + 1))) return;
    if ((n->found = read_all(n->texts, size))) return;
    free(n->texts);
  }
  int status;
  while (waitpid(tests.process, &status, 0) < 0 && tw_errno() == EINTR) {}
  n->code = WIFSIGNALED(status) ? 128 + WTERMSIG(status) : WEXITSTATUS(status);
}

bool tw_next_result(struct tw_result *result, char **texts, int *code) {
  *code = 0;
  if (!tests.process) return false;
  // Who waits shows what it has printed.
  tw_flush_output();
  tw_need_room();
  struct next n = {0};
  tw_call(next_result, &n);
  *result = n.result, *texts = n.texts, *code = n.code;
  if (!n.found) {
    sigaction(SIGINT, &tests.on_interrupt, 0);
    sigaction(SIGTERM, &tests.on_end, 0);
    tests.process = 0;
    close(tests.connection);
  }
  return n.found;
}
