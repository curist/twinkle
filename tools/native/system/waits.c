// The order in which tasks go on that wait for time, input, connections and other programs, for wait_check.py. The runtime is the
// real one, with its scheduler, and only the system is made up: waits.h leads its calls here.
//
//     waits            prints the names of the cases
//     waits CASE       prints `ok`, or the error that the case is about
//     waits CASE list  prints its list, for times.tw
//
// **Each case is one list** of all that has to happen: what the runtime asks the system, with the answer, and what the tasks
// say. Anything else than the next line of the list ends the program at once, with both lines. So does a program that ends before its
// list. Nothing here waits, and no time passes but what an answer says (`passes`) and what a task needs for itself (`busy`).
//
//     look: 0 in, 11 out              `poll` for these, which has to answer at once
//     wait 5 ms: 0 in                 `poll` for no longer than that
//     wait forever: 0 in
//     read 0, recv 10, send 10 abc, accept 10, connect 10 to 1, result of 10, close 10
//     is it an address: a             `getaddrinfo` as it may be called where tasks run
//     look up a                       the same for a name, which can take long
//
// Numbers of files are given out from 10 on and never twice. Two rules hold for all cases, and are looked at with each call: no
// socket may block, and no other program may get a file of this one.
#include "../twinkle.h"
#include "../twinkle_net.h"
#include "../twinkle_process.h"
#include "../twinkle_scheduler.h"
#include "../twinkle_turns.h"
#include "../twinkle_wait.h"

#include <netinet/in.h>
#include <stdarg.h>

#undef clock_gettime
#undef poll
#undef read
#undef pipe
#undef write
#undef close
#undef fcntl
#undef test_fcntl
#undef socket
#undef connect
#undef accept
#undef recv
#undef send
#undef getsockopt
#undef getaddrinfo
#undef freeaddrinfo
#undef pthread_create
#undef posix_spawnp
#undef waitpid
#undef waitid
#undef _exit

#define MS ((uint64_t)1000000)
#define FOREVER INT64_MAX

struct step {
  const char *what;
  int error;         // the call fails with it
  const char *gives; // to read, "" for the end
  size_t takes;      // of what is written, 0 for all
  int addresses;     // of a host
  uint64_t passes;   // before the answer
  bool finds_names;  // the threads that look up names go on in the meantime
  bool others_run;   // what `in_poll` does
  bool until_told;   // the answer comes when another thread has written into a pipe
  bool takes_long;   // the thread that looks up this name stops here, until others go on another time
  struct {
    int fd;
    short events;
  } ready[3];
  struct {
    pid_t process;
    int status;
  } ends[3];
};

static const char *name_of_case;
static const struct step *steps;
static int step_count, next_step;

static _Noreturn void end_with(const char *what, const char *more) {
  fprintf(stderr, "error: %s, line %d: %s%s\n", name_of_case, next_step + 1, what, more);
  _exit(1);
}

// The next line of the list has to be this one.
static const struct step *asked_for(const char *what) {
  const char *wanted = next_step < step_count ? steps[next_step].what : "the end";
  if (strcmp(wanted, what)) {
    char text[600];
    snprintf(text, sizeof text, "`%s` in place of `%s`", what, wanted);
    end_with(text, "");
  }
  return &steps[next_step++];
}
static __attribute__((format(printf, 1, 2))) const struct step *expect(const char *form, ...) {
  char text[500];
  va_list values;
  va_start(values, form);
  vsnprintf(text, sizeof text, form, values);
  va_end(values);
  return asked_for(text);
}

// ── The system ────────────────────────────────────────────────────────────────────────────

static uint64_t now = 1000000 * MS;
static void busy(double ms) { now += (uint64_t)(ms * (double)MS); }

int test_clock_gettime(clockid_t clock, struct timespec *at) {
  *at = (struct timespec){.tv_sec = (time_t)(now / 1000000000), .tv_nsec = (long)(now % 1000000000)};
  return 0;
}

#define FIRST_FILE 10
static struct file {
  bool open, is_socket, stays_here, never_blocks;
} files[64];
static int file_count = FIRST_FILE, files_that_stay;

#ifdef TW_CHECK_WAITS
extern bool tw_new_files_are_locked;
static void must_be_locked(void) {
  if (!tw_new_files_are_locked) end_with("another program could start between a new file and its mark", "");
}
#else
static void must_be_locked(void) {}
#endif

static int new_file(bool is_socket) {
  must_be_locked();
  if (file_count == 64) end_with("too many files", "");
  files[file_count] = (struct file){.open = true, .is_socket = is_socket};
  return file_count++;
}
static struct file *file(int fd) {
  if (fd < FIRST_FILE || fd >= file_count || !files[fd].open) {
    char number[20];
    snprintf(number, sizeof number, "%d", fd);
    end_with("a call with a file that is not open: ", number);
  }
  return &files[fd];
}
static void must_not_block(int fd) {
  if (!file(fd)->never_blocks) end_with("a call with a socket can stop all tasks", "");
}

// What another thread does while the runtime makes a pipe, or is in a call with a connection. Once.
static void (*meanwhile)(void), (*in_poll)(void);
static void let_others_run(void) {
  void (*others)(void) = meanwhile;
  meanwhile = 0;
  if (others) others();
}
int test_pipe(int ends[2]) {
  let_others_run();
  for (int i = 0; i < 2; i++) ends[i] = new_file(false);
  return 0;
}
int test_socket(void) { return new_file(true); }
int test_fcntl(int fd, int what, int value) {
  if (fd < FIRST_FILE) return fcntl(fd, what, value);
  struct file *f = file(fd);
  if (what == F_SETFD) must_be_locked(), f->stays_here = value & FD_CLOEXEC;
  else if (what == F_SETFL) f->never_blocks = value & O_NONBLOCK;
  else if (what == F_GETFL) return f->never_blocks ? O_NONBLOCK : 0;
  else end_with("an unknown call of fcntl", "");
  return 0;
}
int test_close(int fd) {
  if (fd >= 0 && fd < FIRST_FILE) return close(fd);
  file(fd);
  expect("close %d", fd);
  files[fd].open = false;
  return 0;
}

// Those that have ended, and nobody has asked yet.
static struct {
  pid_t process;
  int status;
} ended[8];
static int ended_count, started_count, interrupted;
#define FIRST_PROCESS 100

int test_posix_spawnp(pid_t *process) {
  must_be_locked();
  *process = FIRST_PROCESS + started_count++;
  return 0;
}
static int place_of(pid_t process) {
  for (int i = 0; i < ended_count; i++) {
    if (ended[i].process == process) return i;
  }
  return -1;
}
pid_t test_waitpid(pid_t process, int *status) {
  if (interrupted++ % 2 == 0) {
    errno = EINTR;
    return -1;
  }
  int i = place_of(process);
  if (i < 0) return 0;
  *status = ended[i].status;
  ended[i] = ended[--ended_count];
  return process;
}
int test_waitid(pid_t process, siginfo_t *about) {
  about->si_pid = place_of(process) < 0 ? 0 : process;
  return 0;
}

// What a thread does that looks up names happens at a line of the list, while the runtime waits for the system. Either one of the two
// runs, or the other.
static void *(*looks_up)(void *);
static int waiting_threads;
static pthread_mutex_t hand = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t handed = PTHREAD_COND_INITIALIZER;
static bool has_thread, thread_runs;

static void hand_over_to(bool thread) {
  pthread_mutex_lock(&hand);
  thread_runs = thread;
  pthread_cond_broadcast(&handed);
  while (thread_runs == thread) pthread_cond_wait(&handed, &hand);
  pthread_mutex_unlock(&hand);
}
static void *runs_apart(void *nothing) {
  // It may be there before the one that makes it has handed over.
  pthread_mutex_lock(&hand);
  while (!thread_runs) pthread_cond_wait(&handed, &hand);
  pthread_mutex_unlock(&hand);
  looks_up(0);
  pthread_mutex_lock(&hand);
  has_thread = thread_runs = false;
  waiting_threads--;
  pthread_cond_broadcast(&handed);
  pthread_mutex_unlock(&hand);
  return nothing;
}
// Until all have ended, or one stops in the middle.
static void let_threads_run(void) {
  while (waiting_threads) {
    if (!has_thread) {
      has_thread = true;
      pthread_t thread;
      if (pthread_create(&thread, 0, runs_apart, 0) || pthread_detach(thread)) end_with("the system gives no thread", "");
    }
    hand_over_to(true);
    if (has_thread) return;
  }
}
// Most cases have only one thread that runs tasks, and what others do is in the list. With this there are as many as the program is built for.
static bool has_other_threads;
int test_pthread_create(const char *name, void *(*f)(void *), void *value) {
  if (strcmp(name, "look_up_names")) {
    // The one that ends turns (twinkle_turns.c) has nothing to say: no turn is long, and only the list lets time pass. It gets no value.
    pthread_t thread;
    return value && has_other_threads ? pthread_create(&thread, 0, f, value) || pthread_detach(thread) : 0;
  }
  looks_up = f;
  waiting_threads++;
  return 0;
}

static int compare(const void *a, const void *b) { return ((const struct pollfd *)a)->fd - ((const struct pollfd *)b)->fd; }

// One thread is in `poll`, and another one goes on when it is, and tells it to come back.
static bool is_in_poll, is_told;
static pthread_mutex_t poll_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t poll_changed = PTHREAD_COND_INITIALIZER;
static void set(bool *what) {
  pthread_mutex_lock(&poll_lock);
  *what = true;
  pthread_cond_broadcast(&poll_changed);
  pthread_mutex_unlock(&poll_lock);
}
static void wait_until(const bool *what) {
  pthread_mutex_lock(&poll_lock);
  while (!*what) pthread_cond_wait(&poll_changed, &poll_lock);
  pthread_mutex_unlock(&poll_lock);
}
ssize_t test_write(int fd, const void *from, size_t length) {
  if (fd < FIRST_FILE) return write(fd, from, length);
  file(fd);
  set(&is_told);
  return (ssize_t)length;
}

int test_poll(struct pollfd *asked, nfds_t count, int ms) {
  for (int fd = FIRST_FILE; fd < file_count; fd++) {
    if (files[fd].open && !files[fd].stays_here) end_with("a new program would get a file of this one", "");
  }
  char text[400];
  int at = ms < 0 ? snprintf(text, sizeof text, "wait forever") : ms ? snprintf(text, sizeof text, "wait %d ms", ms) : snprintf(text, sizeof text, "look");
  // The order among them means nothing.
  struct pollfd sorted[64];
  if (count > 64) end_with("too many files to wait for", "");
  if (count) memcpy(sorted, asked, count * sizeof *asked);
  qsort(sorted, count, sizeof *sorted, compare);
  for (nfds_t i = 0; i < count; i++) {
    at += snprintf(text + at, sizeof text - (size_t)at, "%s%d%s%s", i ? ", " : ": ", sorted[i].fd, sorted[i].events & POLLIN ? " in" : "",
                   sorted[i].events & POLLOUT ? " out" : "");
  }
  const struct step *step = asked_for(text);
  now += step->passes;
  if (step->others_run) in_poll();
  if (step->until_told) {
    set(&is_in_poll);
    wait_until(&is_told);
  }
  if (step->finds_names) {
    let_threads_run();
  }
  for (int i = 0; i < 3 && step->ends[i].process; i++) {
    ended[ended_count].process = step->ends[i].process;
    ended[ended_count++].status = step->ends[i].status;
  }
  int found = 0;
  for (nfds_t i = 0; i < count; i++) {
    asked[i].revents = 0;
    for (int j = 0; j < 3 && step->ready[j].events; j++) {
      if (step->ready[j].fd == asked[i].fd) asked[i].revents = step->ready[j].events;
    }
    found += asked[i].revents != 0;
  }
  errno = step->error;
  return step->error ? -1 : found;
}

static ssize_t give(const struct step *step, void *to, size_t most) {
  errno = step->error;
  if (step->error) return -1;
  size_t length = strlen(step->gives);
  if (length > most) end_with("a read with too little room", "");
  memcpy(to, step->gives, length);
  return (ssize_t)length;
}
ssize_t test_read(int fd, void *to, size_t most) {
  if (fd && fd < FIRST_FILE) return read(fd, to, most);
  if (fd) file(fd);
  return give(expect("read %d", fd), to, most);
}
ssize_t test_recv(int fd, void *to, size_t most) {
  must_not_block(fd);
  const struct step *step = expect("recv %d", fd);
  let_others_run();
  return give(step, to, most);
}
ssize_t test_send(int fd, const void *from, size_t length) {
  must_not_block(fd);
  const struct step *step = expect("send %d %.*s", fd, (int)length, (const char *)from);
  let_others_run();
  errno = step->error;
  return step->error ? -1 : step->takes ? (ssize_t)step->takes : (ssize_t)length;
}
static int answer(const struct step *step) {
  errno = step->error;
  return step->error ? -1 : 0;
}
int test_accept(int fd) {
  must_not_block(fd);
  return answer(expect("accept %d", fd)) ? -1 : new_file(true);
}
int test_connect(int fd, const struct sockaddr *address) {
  must_not_block(fd);
  return answer(expect("connect %d to %d", fd, ntohs(((const struct sockaddr_in *)address)->sin_port)));
}
int test_getsockopt(int fd, int *error) {
  *error = expect("result of %d", fd)->error;
  return 0;
}

static int lists_of_addresses;
int test_getaddrinfo(const char *host, const struct addrinfo *hints, struct addrinfo **found) {
  const struct step *step = expect("%s%s", hints->ai_flags & AI_NUMERICHOST ? "is it an address: " : "look up ", host);
  if (step->takes_long) hand_over_to(false);
  if (step->error) return step->error;
  // The addresses are 1, 2 and so on.
  struct place {
    struct addrinfo info;
    struct sockaddr_in at;
  } *places = calloc((size_t)step->addresses, sizeof *places);
  for (int i = 0; i < step->addresses; i++) {
    places[i].at.sin_port = htons((uint16_t)(i + 1));
    places[i].info = (struct addrinfo){.ai_family = AF_INET, .ai_addr = (struct sockaddr *)&places[i].at, .ai_addrlen = sizeof places[i].at};
    if (i) places[i - 1].info.ai_next = &places[i].info;
  }
  *found = &places->info;
  lists_of_addresses++;
  return 0;
}
void test_freeaddrinfo(struct addrinfo *found) {
  lists_of_addresses--;
  free(found);
}

_Noreturn void test_exit(int code) {
  if (!code) {
    if (next_step < step_count) end_with("the program ended before `", steps[next_step].what);
    int open = 0;
    for (int fd = FIRST_FILE; fd < file_count; fd++) open += files[fd].open;
    if (open != files_that_stay) end_with("the wrong number of files stays open", "");
    if (lists_of_addresses) end_with("the addresses of a host are not freed", "");
    puts("ok");
  }
  fflush(stdout);
  _exit(code);
}

// ── Tasks ─────────────────────────────────────────────────────────────────────────────────

static __attribute__((format(printf, 1, 2))) void say(const char *form, ...) {
  char text[200];
  va_list values;
  va_start(values, form);
  vsnprintf(text, sizeof text, form, values);
  va_end(values);
  asked_for(text);
}

// Tasks start in the order in which they were made, so the next one that starts gets the next work.
static struct work {
  void (*f)(int64_t, const char *);
  int64_t n;
  const char *text;
} works[32];
static int work_count, works_begun;
static void start(void (*f)(int64_t, const char *), int64_t n, const char *text) {
  works[work_count++] = (struct work){f, n, text};
  tw_task_create(0);
}
static tw_ref run_work(tw_ref unused) {
  struct work w = works[works_begun++];
  w.f(w.n, w.text);
  return 0;
}

// The others come to where they wait, and then the outside has a turn, as when the turn of this task is over.
static void others_wait(void) {
  tw_yield();
  tw_let_others_go();
}

static void sleeps(int64_t ms, const char *name) {
  tw_sleep(ms);
  say("%s", name);
}
static void reads_input(int64_t ms, const char *name) {
  size_t length;
  char *bytes = tw_read_input(100, ms, &length);
  if (!bytes) say("%s got nothing", name);
  else say("%s got %.*s", name, length ? (int)length : 7, length ? bytes : "the end");
  free(bytes);
}

// ── Time ──────────────────────────────────────────────────────────────────────────────────

static const struct step in_order_steps[] = {
    {"top"}, {"wait 1 ms", .passes = MS}, {"short"}, {"wait 499 ms", .passes = 499 * MS}, {"long"},
};
static void in_order(void) {
  start(sleeps, 500, "long");
  start(sleeps, 1, "short");
  say("top");
}

// Zero and less are the shortest time.
static const struct step same_time_steps[] = {
    {"wait 1 ms", .passes = MS}, {"zero"}, {"less"}, {"wait 2 ms", .passes = 2 * MS}, {"first"}, {"second"}, {"third"},
};
static void same_time(void) {
  start(sleeps, 3, "first");
  start(sleeps, 3, "second");
  start(sleeps, 0, "zero");
  start(sleeps, 3, "third");
  start(sleeps, -5, "less");
}

// Whoever was woken comes to its end, with all that it starts, before the next one is woken.
static void says(int64_t unused, const char *name) { say("%s", name); }
static void wakes_and_starts(int64_t ms, const char *name) {
  tw_sleep(ms);
  say("%s", name);
  start(says, 0, "what it started");
}
static const struct step one_at_a_time_steps[] = {
    {"wait 5 ms", .passes = 9 * MS}, {"first"}, {"what it started"}, {"second"}, {"what it started"},
};
static void one_at_a_time(void) {
  start(wakes_and_starts, 5, "first");
  start(wakes_and_starts, 5, "second");
}

// The system is asked for whole milliseconds, may answer too early, and may be interrupted. No wait gets shorter or
// starts anew.
static const struct step whole_time_steps[] = {
    {"wait 5 ms", .passes = 4200000}, {"wait 1 ms", .error = EINTR}, {"wait 1 ms", .passes = 299999},
    {"wait 1 ms", .error = EAGAIN},   {"wait 1 ms", .passes = 1},    {"over"},
};
static void whole_time(void) {
  start(sleeps, 5, "over");
  tw_yield();
  busy(0.5);
}

static const struct step very_long_steps[] = {
    {"wait 2147483647 ms", .passes = 2147483647 * MS}, {"wait 852516353 ms", .passes = 852516353 * MS}, {"over"},
    {"wait forever", .error = EINVAL}, // the end: see `wait_check.py`
};
static void very_long(void) {
  start(sleeps, 3000000000, "over");
  start(sleeps, INT64_MAX, "never");
}

// Tasks that never wait let time and input pass. With a seed the runtime counts, see twinkle_wait.c.
static void yields(int64_t rounds, const char *name) {
  for (int64_t i = 1; i <= rounds; i++) {
    busy(1);
    tw_yield();
#ifndef TW_TASK_SEED
    say("%s %d", name, (int)i);
#endif
  }
  say("%s ends", name);
}
static const struct step yielding_steps[] = {
#ifdef TW_TASK_SEED
    {"look: 0 in"}, {"look: 0 in", .ready = {{0, POLLIN}}},
    {"read 0", .gives = "input"}, {"reader got input"}, {"slept"}, {"yielding ends"},
#else
    {"look: 0 in"}, {"yielding 1"}, {"yielding 2"}, {"yielding 3"}, {"yielding 4"}, {"look: 0 in", .ready = {{0, POLLIN}}},
    {"read 0", .gives = "input"}, {"reader got input"}, {"slept"}, {"yielding 5"}, {"yielding 6"}, {"yielding ends"},
#endif
};
static void yielding(void) {
  start(reads_input, -1, "reader");
  start(sleeps, 3, "slept");
#ifdef TW_TASK_SEED
  start(yields, 66, "yielding");
#else
  start(yields, 6, "yielding");
#endif
}

// Input is always there, so whoever reads never has to wait, and each read takes half a millisecond. One that yields is due a millisecond after it
// stepped back. Reads that began before that go first, and no others, however many follow.
static void reads_often(int64_t reads, const char *name) {
  for (int64_t i = 0; i < reads; i++) {
    reads_input(-1, name);
    busy(0.5);
  }
}
static const struct step yield_beside_input_steps[] = {
    {"look: 0 in", .ready = {{0, POLLIN}}}, {"read 0", .gives = "1"}, {"reader got 1"},
    {"look: 0 in", .ready = {{0, POLLIN}}}, {"read 0", .gives = "2"}, {"reader got 2"},
    {"look: 0 in", .ready = {{0, POLLIN}}}, {"yielding goes on"},
    {"read 0", .gives = "3"}, {"reader got 3"},
    {"wait forever: 0 in", .ready = {{0, POLLIN}}}, {"read 0", .gives = "4"}, {"reader got 4"},
};
static void yields_once(int64_t unused, const char *name) {
  tw_yield();
  say("%s goes on", name);
}
static void yield_beside_input(void) {
  start(reads_often, 4, "reader");
  start(yields_once, 0, "yielding");
}

#ifndef TW_TASK_SEED
// Always a task is ready, and each turn is short but for the clock. The thread that looks at turns comes once in each. Then all go on that are due,
// also if it was the same the time before, and get behind the one that is ready.
static void short_turns(int64_t left, const char *unused) {
  say("%d left", (int)left);
  if (left) start(short_turns, left - 1, 0);
  busy(10);
  tw_lock_tasks();
  tw_look_at_turns();
  tw_unlock_tasks();
}
static const struct step short_turns_steps[] = {
    {"3 left"}, {"look: 0 in", .ready = {{0, POLLIN}}}, {"2 left"}, {"read 0", .gives = "x"}, {"reader got x"}, {"first"}, {"third"},
    {"1 left"}, {"second"}, {"0 left"}, {"wait 60 ms", .passes = 60 * MS}, {"last"},
};
static void many_short_turns(void) {
  start(sleeps, 3, "first");
  start(sleeps, 15, "second");
  start(sleeps, 3, "third");
  start(sleeps, 100, "last");
  // Its time is over as well when somebody looks. What came counts more.
  start(reads_input, 5, "reader");
  start(short_turns, 3, 0);
}
#endif

// ── Input ─────────────────────────────────────────────────────────────────────────────────

// What came while the program was busy is no timeout.
static const struct step busy_program_steps[] = {
    {"look: 0 in", .ready = {{0, POLLIN}}}, {"read 0", .gives = "x"}, {"reader got x"},
};
static void busy_program(void) {
  start(reads_input, 50, "reader");
  tw_yield();
  busy(60);
}

// Who has an answer comes before those who only wait for a time, and none of these wakes too early.
static const struct step answer_first_steps[] = {
    {"wait 4 ms: 0 in", .passes = 3 * MS, .ready = {{0, POLLIN}}}, {"read 0", .gives = "x"}, {"reader got x"},
    {"wait 1 ms: 0 in", .passes = 9 * MS, .ready = {{0, POLLIN}}}, {"read 0", .gives = "y"}, {"next reader got y"}, {"slept"},
};
static void answer_first(void) {
  start(reads_input, -1, "reader");
  start(reads_input, 100, "next reader");
  start(sleeps, 4, "slept");
}

// One that has its answer has not read yet when the system could be asked again. That must not wake the other one, whose read would
// stop the whole program.
static void takes_long(int64_t unused, const char *name) { tw_let_others_go(); }
static const struct step two_readers_steps[] = {
    {"look: 0 in", .ready = {{0, POLLIN}}}, {"read 0", .gives = "one"}, {"first got one"}, {"look: 0 in"},
    {"wait forever: 0 in", .ready = {{0, POLLIN}}}, {"read 0", .gives = ""}, {"second got the end"},
};
static void two_readers(void) {
  start(reads_input, -1, "first");
  start(reads_input, -1, "second");
  start(takes_long, 0, "one");
  start(takes_long, 0, "other");
}

// The one behind another one has less time.
static const struct step late_reader_steps[] = {
    {"wait 1 ms: 0 in", .passes = MS}, {"second got nothing"}, {"wait forever: 0 in", .ready = {{0, POLLIN}}},
    {"read 0", .gives = "x"}, {"first got x"}, {"wait forever: 0 in", .ready = {{0, POLLHUP}}}, {"read 0", .error = EIO}, {"third got the end"},
};
static void late_reader(void) {
  start(reads_input, -1, "first");
  start(reads_input, 1, "second");
  start(reads_input, -1, "third");
}

// Another process has the same input and was faster, or a signal came. The time goes on, and so does the place in the line.
static const struct step stolen_input_steps[] = {
    {"wait 10 ms: 0 in", .passes = 4 * MS, .ready = {{0, POLLIN}}}, {"read 0", .error = EAGAIN},
    {"wait 6 ms: 0 in", .passes = 5 * MS, .ready = {{0, POLLIN}}}, {"read 0", .error = EINTR},
    {"wait 1 ms: 0 in", .ready = {{0, POLLIN}}}, {"read 0", .gives = "x"}, {"first got x"},
    {"wait forever: 0 in", .ready = {{0, POLLIN}}}, {"read 0", .gives = "y"}, {"second got y"},
    {"wait forever: 0 in", .ready = {{0, POLLIN}}}, {"read 0", .gives = "z"}, {"third got z"},
};
static void stolen_input(void) {
  start(reads_input, 10, "first");
  start(reads_input, -1, "second");
  start(reads_input, -1, "third");
}

// ── Connections ───────────────────────────────────────────────────────────────────────────

// Lines for a connection to `address`, which is there at once.
#define CONNECTED(fd) {"is it an address: a", .addresses = 1}, {"connect " #fd " to 1"}

static int64_t connected(void) {
  const char *failure;
  int64_t id = tw_net_connect("a", "1", FOREVER, &failure);
  if (failure) say("%s", failure);
  return id;
}
static int64_t conn, others[2];
static void reads(int64_t id, const char *name) {
  const char *failure;
  size_t length;
  char *bytes = tw_net_read(id, 100, FOREVER, &length, &failure);
  if (failure) say("%s: %s", name, failure);
  else say("%s got %.*s", name, length ? (int)length : 7, length ? bytes : "the end");
  free(bytes);
}
static void reads_for(int64_t ms, const char *name) {
  const char *failure;
  size_t length;
  char *bytes = tw_net_read(conn, 100, ms, &length, &failure);
  say("%s: %s", name, failure ? failure : "something");
  free(bytes);
}
static void writes(int64_t ms, const char *text) {
  const char *failure = tw_net_write(conn, text, strlen(text), ms);
  say("wrote %s: %s", text, failure ? failure : "ok");
}
static void closes(int64_t id, const char *unused) { tw_net_close(id); }

// The time of a reader is over, and before it has its turn another task closes the connection.
static const struct step closed_after_the_time_steps[] = {
    CONNECTED(10), {"recv 10", .error = EAGAIN}, {"look: 10 in"}, {"close 10"}, {"reader: timeout"},
};
static void closed_after_the_time(void) {
  conn = connected();
  start(reads_for, 1, "reader");
  tw_yield();
  start(closes, conn, 0);
  busy(10);
  tw_let_others_go();
}

// The system is asked about several, and each has its place there. One leaves from the middle and one from the start.
static const struct step several_connections_steps[] = {
    CONNECTED(10), CONNECTED(11), CONNECTED(12),
    {"recv 10", .error = EAGAIN}, {"recv 11", .error = EAGAIN}, {"recv 12", .error = EAGAIN},
    {"wait forever: 10 in, 11 in, 12 in", .ready = {{11, POLLIN}}}, {"recv 11", .gives = "b"}, {"second got b"},
    {"wait forever: 10 in, 12 in", .ready = {{10, POLLIN}, {12, POLLHUP}}},
    {"recv 10", .gives = "a"}, {"first got a"}, {"recv 12", .error = ECONNRESET}, {"third: ECONNRESET"},
};
static void several_connections(void) {
  files_that_stay = 3;
  conn = connected();
  for (int i = 0; i < 2; i++) others[i] = connected();
  start(reads, conn, "first");
  start(reads, others[0], "second");
  start(reads, others[1], "third");
}

// The other side has sent something and closed, and the reader comes more than a minute later. macOS has given up the connection by then: what came
// is still there, and in place of the end there is an error, only once. This must not look like an end, since a connection that broke in the middle looks the same.
static const struct step given_up_steps[] = {
    CONNECTED(10), {"recv 10", .gives = "all", .passes = 61000 * MS}, {"late got all"}, {"recv 10", .error = ECONNRESET}, {"late: ECONNRESET"}, {"close 10"},
};
static void given_up(void) {
  conn = connected();
  reads(conn, "late");
  reads(conn, "late");
  tw_net_close(conn);
}

// A place in the line stays the first one if the system was wrong or interrupted, and no time starts anew.
static const struct step repeated_read_steps[] = {
    CONNECTED(10), {"recv 10", .error = EINTR}, {"recv 10", .error = EAGAIN},
    {"wait 20 ms: 10 in", .passes = 5 * MS, .ready = {{10, POLLIN}}}, {"recv 10", .error = EINTR}, {"recv 10", .error = EAGAIN},
    {"wait 15 ms: 10 in", .error = EINTR, .passes = 5 * MS}, {"wait 10 ms: 10 in", .ready = {{10, POLLIN}}},
    {"recv 10", .gives = "x"}, {"first: something"},
    {"wait forever: 10 in", .ready = {{10, POLLIN}}}, {"recv 10", .gives = ""}, {"second got the end"}, {"close 10"},
};
static void reads_and_closes(int64_t id, const char *name) {
  reads(id, name);
  tw_net_close(id);
}
static void repeated_read(void) {
  conn = connected();
  start(reads_for, 20, "first");
  start(reads_and_closes, conn, "second");
}

// The bytes of each writer stay together, however many the system takes, and all go in turn.
static const struct step writers_steps[] = {
    CONNECTED(10), {"send 10 abcd", .takes = 1}, {"send 10 bcd", .error = EINTR}, {"send 10 bcd", .error = EAGAIN},
    {"wait forever: 10 out", .ready = {{10, POLLOUT}}}, {"send 10 bcd", .takes = 2}, {"send 10 d", .error = EAGAIN},
    {"wait forever: 10 out", .ready = {{10, POLLOUT}}}, {"send 10 d"}, {"wrote abcd: ok"},
    {"wait forever: 10 out", .ready = {{10, POLLOUT}}}, {"send 10 ef"}, {"wrote ef: ok"},
    {"wait forever: 10 out", .ready = {{10, POLLOUT | POLLERR | POLLHUP}}}, {"send 10 gh", .error = EPIPE}, {"wrote gh: EPIPE"},
};
static void writers(void) {
  files_that_stay = 1;
  conn = connected();
  start(writes, FOREVER, "abcd");
  start(writes, FOREVER, "ef");
  start(writes, FOREVER, "gh");
}

// Both sides of a connection, which the system tells in one answer.
static const struct step both_ways_steps[] = {
    CONNECTED(10), {"recv 10", .error = EAGAIN}, {"send 10 ab", .error = EAGAIN},
    {"wait forever: 10 in out", .ready = {{10, POLLOUT}}}, {"send 10 ab"}, {"wrote ab: ok"}, {"send 10 cd", .error = EAGAIN},
    {"wait forever: 10 in out", .ready = {{10, POLLIN | POLLOUT}}}, {"recv 10", .gives = "x"}, {"reader got x"}, {"send 10 cd"}, {"wrote cd: ok"},
};
static void writes_two(int64_t ms, const char *text) {
  writes(ms, text);
  writes(ms, "cd");
}
static void both_ways(void) {
  files_that_stay = 1;
  conn = connected();
  start(reads, conn, "reader");
  start(writes_two, FOREVER, "ab");
}

// Nobody can tell how much of it arrived. So the connection is closed, also for those that wait there, and nobody asks the system
// about it any more.
static const struct step late_write_steps[] = {
    CONNECTED(10), {"recv 10", .error = EAGAIN}, {"send 10 abc", .takes = 1}, {"send 10 bc", .error = EAGAIN},
    {"wait 20 ms: 10 in out", .passes = 20 * MS}, {"close 10"}, {"wrote abc: timeout"}, {"reader: closed"}, {"wrote cd: closed"},
};
static void late_write(void) {
  conn = connected();
  start(reads, conn, "reader");
  start(writes_two, 20, "abc");
}

// Closing wakes all that wait, on both sides. Its number never means another connection.
static const struct step closing_steps[] = {
    CONNECTED(10), {"recv 10", .error = EAGAIN}, {"send 10 abc", .error = EAGAIN}, {"look: 10 in out"}, {"close 10"},
    CONNECTED(11), {"first: closed"}, {"second: closed"}, {"wrote abc: closed"}, {"wrote de: closed"}, {"top: closed"}, {"recv 11", .gives = "x"},
    {"new got x"}, {"close 11"},
};
static void closing(void) {
  conn = connected();
  start(reads, conn, "first");
  start(reads, conn, "second");
  start(writes, FOREVER, "abc");
  start(writes, FOREVER, "de");
  others_wait();
  tw_net_close(conn);
  tw_net_close(conn);
  int64_t new = connected();
  tw_net_close(conn);
  reads(conn, "top");
  reads(new, "new");
  tw_net_close(new);
}

// Another thread closes the connection while one is in a call with it. The number has to stay until the call is over, or it could
// be that of another connection by then.
static void close_meanwhile(void) {
  say("another one closes it");
  tw_net_close(conn);
  say("and goes on");
}
static const struct step closed_in_a_call_steps[] = {
    CONNECTED(10), {"recv 10", .gives = "x"}, {"another one closes it"}, {"and goes on"}, {"close 10"}, {"reader got x"},
    CONNECTED(11), {"recv 11", .error = EAGAIN}, {"another one closes it"}, {"and goes on"}, {"close 11"}, {"reader: closed"},
    CONNECTED(12), {"send 12 abc", .takes = 1}, {"another one closes it"}, {"and goes on"}, {"send 12 bc", .error = EAGAIN}, {"close 12"}, {"wrote abc: closed"},
};
static void closed_in_a_call(void) {
  for (int i = 0; i < 3; i++) {
    conn = connected();
    meanwhile = close_meanwhile;
    if (i < 2) reads(conn, "reader");
    else writes(FOREVER, "abc");
  }
}

// ── Listeners ─────────────────────────────────────────────────────────────────────────────

static int64_t listening(void) {
  const char *failure;
  return tw_net_listen("a", "1", &failure);
}
static void accepts(int64_t id, const char *name) {
  int64_t got = tw_net_accept(id);
  say("%s %s", name, got ? "accepted" : "has ended");
  if (got) tw_net_close(got);
}

// With too many files open, a listener asks nothing for 100 ms, however many wait there. Clients that are gone already count for nothing.
static const struct step resting_steps[] = {
    {"is it an address: a", .addresses = 1}, {"accept 10", .error = EMFILE},
    {"wait 100 ms", .error = EINTR, .passes = 60 * MS}, {"wait 40 ms", .passes = 40 * MS},
    {"accept 10", .error = ENFILE}, {"wait 100 ms", .passes = 100 * MS},
    {"accept 10", .error = ECONNABORTED}, {"accept 10", .error = EINTR}, {"accept 10", .error = EAGAIN},
    {"wait forever: 10 in", .ready = {{10, POLLIN}}}, {"accept 10"}, {"first accepted"}, {"close 11"},
    {"wait forever: 10 in", .ready = {{10, POLLIN}}}, {"accept 10"}, {"second accepted"}, {"close 12"}, {"close 10"},
};
static void accepts_and_stops(int64_t id, const char *name) {
  accepts(id, name);
  tw_net_close(id);
}
static void resting(void) {
  int64_t l = listening();
  start(accepts, l, "first");
  start(accepts_and_stops, l, "second");
}

static const struct step stopping_steps[] = {
    {"is it an address: a", .addresses = 1}, {"accept 10", .error = EAGAIN}, {"look: 10 in"}, {"close 10"}, {"first has ended"}, {"second has ended"}, {"top has ended"},
};
static void stopping(void) {
  int64_t l = listening();
  start(accepts, l, "first");
  start(accepts, l, "second");
  others_wait();
  tw_net_close(l);
  tw_yield();
  accepts(l, "top");
}

// ── Connecting ────────────────────────────────────────────────────────────────────────────

static void connects(int64_t ms, const char *name) {
  const char *failure;
  int64_t id = tw_net_connect(name, "1", ms, &failure);
  say("%s: %s", name, failure ? failure : "ok");
  if (id) tw_net_close(id);
}

// An address that does not answer leaves time for the others.
static const struct step addresses_steps[] = {
    {"is it an address: a", .addresses = 3}, {"connect 10 to 1", .error = EINPROGRESS},
    {"wait 30 ms: 10 out", .passes = 30 * MS}, {"close 10"}, {"connect 11 to 2", .error = EINTR},
    {"wait 30 ms: 11 out", .error = EINTR, .passes = 10 * MS}, {"wait 20 ms: 11 out", .ready = {{11, POLLOUT | POLLHUP}}},
    {"result of 11", .error = ECONNREFUSED}, {"close 11"}, {"connect 12 to 3", .error = EINPROGRESS},
    {"wait 50 ms: 12 out", .ready = {{12, POLLOUT}}}, {"result of 12"}, {"a: ok"}, {"close 12"},
    {"is it an address: a", .addresses = 2}, {"connect 13 to 1", .error = ENETUNREACH}, {"close 13"}, {"connect 14 to 2", .error = EINPROGRESS},
    {"wait 90 ms: 14 out", .passes = 90 * MS}, {"close 14"}, {"a: timeout"},
};
static void addresses(void) {
  connects(90, "a");
  busy(10);
  connects(90, "a");
}

// A name is looked up by a thread, and others go on. Whoever does not wait any more leaves it to the thread to free what it finds.
static const struct step names_steps[] = {
    {"is it an address: a", .error = EAI_NONAME}, {"is it an address: b", .error = EAI_NONAME}, {"is it an address: c", .error = EAI_NONAME},
    {"others go on"}, {"wait 1 ms: 10 in, 12 in, 14 in", .passes = MS}, {"close 10"}, {"a: timeout"},
    {"wait forever: 12 in, 14 in", .finds_names = true, .ready = {{12, POLLHUP}, {14, POLLHUP}}},
    // The first thread does it for all.
    {"close 11"}, {"look up b", .addresses = 1}, {"close 13"}, {"look up c", .error = EAI_NONAME}, {"close 15"},
    {"close 12"}, {"connect 16 to 1"}, {"b: ok"}, {"close 16"}, {"close 14"}, {"c: ENOTFOUND"},
};
static void names(void) {
  start(connects, 1, "a");
  start(connects, FOREVER, "b");
  start(connects, FOREVER, "c");
  start(says, 0, "others go on");
}

// The name is found while the time runs out. The system can say so or not. Both ways the program gets it, once.
static const struct step name_in_time_steps[] = {
    {"is it an address: a", .error = EAI_NONAME}, {"wait 1 ms: 10 in", .passes = MS, .finds_names = true, .ready = {{10, POLLHUP}}},
    {"look up a", .addresses = 1}, {"close 11"}, {"close 10"}, {"connect 12 to 1"}, {"a: ok"}, {"close 12"},
    {"is it an address: b", .error = EAI_NONAME}, {"wait 1 ms: 13 in", .passes = MS, .finds_names = true},
    {"look up b", .addresses = 1}, {"close 14"}, {"close 13"}, {"connect 15 to 1"}, {"b: ok"}, {"close 15"},
};
static void name_in_time(void) {
  connects(1, "a");
  connects(1, "b");
}

// The thread is in the middle of it when the task gives up, and frees what it finds afterwards.
static const struct step name_comes_too_late_steps[] = {
    {"is it an address: a", .error = EAI_NONAME}, {"wait 1 ms: 10 in", .passes = MS, .finds_names = true},
    {"look up a", .addresses = 2, .takes_long = true}, {"close 10"}, {"a: timeout"},
    {"wait 4 ms", .passes = 4 * MS, .finds_names = true}, {"close 11"}, {"later"},
};
static void name_comes_too_late(void) {
  start(sleeps, 5, "later");
  start(connects, 1, "a");
}

// ── Other programs ────────────────────────────────────────────────────────────────────────

static void runs(int64_t unused, const char *name) {
  pid_t process;
  char *const words[] = {"program", 0}, *const none[] = {0};
  int error = tw_start_process(words, "/", none, 1, 2, &process);
  if (error) say("%s does not start", name);
  int code = tw_wait_for_process(process);
  say("%s ended with %d", name, code);
}
// One answer of the system can be for several, and not for the one that waits longest.
static const struct step programs_steps[] = {
    {"wait forever: 10 in", .ready = {{10, POLLIN}}, .ends = {{101, 3 << 8}, {103, 0}, {102, SIGTERM}}},
    {"read 10", .gives = "!"}, {"read 10", .error = EAGAIN}, {"second ended with 3"}, {"third ended with 143"}, {"fourth ended with 0"},
    {"wait forever: 10 in", .ready = {{10, POLLIN}}, .ends = {{100, 7 << 8}}},
    {"read 10", .gives = "!!"}, {"read 10", .error = EAGAIN}, {"first ended with 7"},
};
static void programs(void) {
  files_that_stay = 2; // the pipe of the signal
  start(runs, 0, "first");
  start(runs, 0, "second");
  start(runs, 0, "third");
  start(runs, 0, "fourth");
}

// ── Several threads ───────────────────────────────────────────────────────────────────────

// The first wait of the program ends because of another thread, while the one that will ask the system makes the pipe for that. Then nobody
// waits, and nobody would ever tell it to come back. There is only one thread here, and the other one is what `meanwhile` does: it
// closes what the task waits for, gives it its turn, in which it ends, and is idle.
static struct tw_source closed = {.fd = 9};
static void close_it(void) {
  tw_lock_tasks();
  tw_stop_waiting(&closed);
  tw_unlock_tasks();
  say("the only wait ends");
  tw_lock_tasks();
  take(&tw_tasks.ready);
  tw_tasks.busy--;
  tw_unlock_tasks();
}
static void waits_for_it(int64_t unused, const char *name) {
  tw_lock_tasks();
  tw_wait_for(&closed, &closed.in, TW_NEVER, false);
  tw_unlock_tasks();
  say("%s goes on", name);
}
static const struct step first_wait_steps[] = {{"the only wait ends"}};
static void first_wait(void) {
  files_that_stay = 2;
  meanwhile = close_it;
  start(waits_for_it, 0, "somebody");
}

// The same while the system is asked. That comes back, and must not be asked again when nobody waits any more.
static const struct step last_wait_steps[] = {{"wait forever: 9 in, 10 in", .others_run = true}, {"the only wait ends"}};
static void last_wait(void) {
  files_that_stay = 2;
  in_poll = close_it;
  start(waits_for_it, 0, "somebody");
}

// A connection is closed while another thread asks the system about it. That one is told, and closes the number when it has come back, and only then the
// one that closes goes on.
static const struct step closed_in_poll_steps[] = {
    CONNECTED(10), {"recv 10", .error = EAGAIN}, {"wait forever: 10 in, 11 in", .until_told = true, .ready = {{11, POLLIN}}}, {"the top level closes"},
    {"close 10"}, {"read 11", .gives = "!"}, {"read 11", .error = EAGAIN},
};
// Says nothing, since it can go on before or after the one that closes.
static void must_be_closed(int64_t id, const char *unused) {
  const char *failure;
  size_t length;
  free(tw_net_read(id, 100, FOREVER, &length, &failure));
  if (!failure || strcmp(failure, "closed")) end_with("the reader does not hear that the connection is closed", "");
}
static void closed_in_poll(void) {
  has_other_threads = true;
  files_that_stay = 2;
  conn = connected();
  start(must_be_closed, conn, 0);
  wait_until(&is_in_poll);
  say("the top level closes");
  tw_net_close(conn);
  if (files[10].open) end_with("the connection is still open", "");
}

// ── All of them ───────────────────────────────────────────────────────────────────────────

#define CASE(name) {#name, name, name##_steps, sizeof name##_steps / sizeof *name##_steps}
static const struct {
  const char *name;
  void (*run)(void);
  const struct step *steps;
  size_t count;
} cases[] = {
#if TW_THREADS > 1
    CASE(first_wait), CASE(last_wait), CASE(closed_in_poll),
#else
#ifndef TW_TASK_SEED
    {"short_turns", many_short_turns, short_turns_steps, sizeof short_turns_steps / sizeof *short_turns_steps},
#endif
    CASE(in_order), CASE(same_time), CASE(one_at_a_time), CASE(whole_time), CASE(very_long), CASE(yielding), CASE(yield_beside_input),
    CASE(busy_program), CASE(answer_first), CASE(two_readers), CASE(late_reader), CASE(stolen_input),
    CASE(closed_after_the_time), CASE(several_connections), CASE(given_up), CASE(repeated_read), CASE(writers), CASE(both_ways), CASE(late_write), CASE(closing), CASE(closed_in_a_call),
    CASE(resting), CASE(stopping), CASE(addresses), CASE(names), CASE(name_in_time), CASE(name_comes_too_late), CASE(programs),
#endif
};
static void (*chosen)(void);
static void program(void) { chosen(); }

int main(int argc, char **argv) {
  for (size_t i = 0; i < sizeof cases / sizeof *cases; i++) {
    if (argc < 2) {
      puts(cases[i].name);
    } else if (!strcmp(argv[1], cases[i].name)) {
      name_of_case = cases[i].name, steps = cases[i].steps, step_count = (int)cases[i].count;
      chosen = cases[i].run;
      if (argc > 2) {
        for (int j = 0; j < step_count; j++) puts(steps[j].what);
        return 0;
      }
      tw_main(argc, argv, &(struct tw_program){.run = program, .run_task = run_work});
    }
  }
  return argc < 2 ? 0 : 2;
}
