// What a program prints. All of it goes through here, and so does each error that the system has with it.
//
// - Nobody reads it any more, as with `prog | head`: the program ends at once, without a word and with the exit code 0. The rest
//   of what it would do is of no use to anybody.
// - Anything else, such as a full disk: the program ends with an error. What was printed is not all there, so it must not
//   look like success.
//
// Wasm does the same. But output is collected here, so an error can come later than the line that it is about: when there is
// enough, when the program waits or prints an error, or at its end. So nobody knows whose it is, and a task cannot catch it.
//
// A person who looks at a terminal sees all of it at once, also a line that is not complete yet.
//
// **Several threads.** What one call prints stays in one piece, with the end of its line, and in order with what others write to
// the other stream. The lock for that is the one that the C library has for `stdout`, so that a library which prints as well fits in. The system may let us
// wait for whoever reads the output, so what goes to the system is written while the thread is outside. As is waiting for the lock.
#include "twinkle_on_thread.h"

#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <unistd.h>

#define ROOM ((size_t)1 << 16)
// Some libraries use a few bytes of it for themselves.
#define USED_ROOM (ROOM - 64)
static bool is_over;
// Whether somebody looks at it, so that nothing is collected.
static bool in_terminal;
// How much was printed since `stdout` was empty. At least what is in there, unless a C library prints too.
static size_t printed;

_Noreturn static void failed(int error) {
  tw_only_one_ends();
  is_over = true;
  // This was the message of an error, and there is no other place to show it.
  if (tw_report.message) tw_exit(1);
  if (error == EPIPE) tw_exit(0);
  static char message[200];
  snprintf(message, sizeof message, "cannot write the output: %s", strerror(error));
  tw_report = (struct tw_report){.message = message, .length = strlen(message)};
  tw_report_plainly();
}

static void on_broken_pipe(int signal) { (void)signal; }

void tw_start_output(void) {
  // A function that does nothing, so that writing gives an error instead. Programs that this one starts do not inherit it, as
  // they would if the signal were ignored.
  struct sigaction action = {.sa_handler = on_broken_pipe, .sa_flags = SA_RESTART | SA_ONSTACK};
#ifdef TW_TSAN
  // The sanitizer ends the program with an error of its own if this signal comes while it does something else for the thread.
  action.sa_handler = SIG_IGN;
#endif
  sigaction(SIGPIPE, &action, 0);

  // If one of the three is closed, the next file that the program opens would take its place, and get what it prints.
  for (int fd = 0; fd <= 2; fd++) {
    if (fcntl(fd, F_GETFD) < 0 && open("/dev/null", O_RDWR) != fd) tw_die("there is no /dev/null in place of a closed input or output");
  }

  // Not every system makes a buffer of the size that it is asked for.
  static char output[ROOM];
  in_terminal = isatty(1);
  // What a library prints does not go through here. It shows its lines at once, as in a program in C.
  setvbuf(stdout, output, in_terminal ? _IOLBF : _IOFBF, sizeof output);
}

// Whether a C library ran since then, which may have printed to `stdout` as well. Nobody can ask how much.
static bool others_printed;
void tw_others_print(void) {
  if (!__atomic_load_n(&others_printed, __ATOMIC_RELAXED)) __atomic_store_n(&others_printed, true, __ATOMIC_RELAXED);
}

bool tw_output_is_left(void) { return __atomic_load_n(&printed, __ATOMIC_RELAXED) || __atomic_load_n(&others_printed, __ATOMIC_RELAXED); }

// The next three are for who has the lock, and give the error, or 0.
static int empty(void) {
  __atomic_store_n(&printed, 0, __ATOMIC_RELAXED);
  __atomic_store_n(&others_printed, false, __ATOMIC_RELAXED);
  if (fflush(stdout)) return tw_errno();
  // A library can have had the error and said nothing, and what it printed may be gone. Then nobody knows the reason any more, but
  // whether there is still a reader can be asked.
  if (!ferror(stdout)) return 0;
  struct pollfd reader = {.fd = fileno(stdout), .events = POLLOUT};
  return poll(&reader, 1, 0) > 0 && reader.revents & (POLLERR | POLLHUP) ? EPIPE : EIO;
}
static int put(FILE *stream, const char *bytes, size_t length, bool line) {
  if (length && fwrite(bytes, 1, length, stream) != length) return tw_errno();
  if (line && putc('\n', stream) == EOF) return tw_errno();
  return 0;
}
static bool fits(size_t size) { return printed + size <= USED_ROOM; }
static int put_in_room(const char *bytes, size_t length, bool line) {
  __atomic_store_n(&printed, printed + length + line, __ATOMIC_RELAXED);
  return put(stdout, bytes, length, line);
}

#ifdef TW_CHECK_STOPS
static bool is_kept;
static void check_may_print(void) {
  if (is_kept && !tw_ends_program(TW_STATE->room.thread)) tw_wrong("a thread prints while another one ends the program");
}
#else
#define check_may_print() ((void)0)
#endif
// For whoever ends the program. The lock is never given back, so nobody else prints any more.
void tw_keep_output(void) {
  flockfile(stdout);
#ifdef TW_CHECK_STOPS
  is_kept = true;
#endif
}
// For one that wanted to end it as well, in the middle of what it prints.
void tw_give_output(void) {
  struct tw_thread *me = TW_STATE->room.thread;
  if (!me->has_output) return;
  me->has_output = false;
  funlockfile(stdout);
}

// All that can wait for the reader. Gives the error, or 0.
struct writing {
  FILE *stream;
  const char *bytes;
  size_t length;
  bool line;
  int error;
};
static void write_outside(void *c) {
  struct writing *w = c;
  FILE *stream = w->stream;
  const char *bytes = w->bytes;
  size_t length = w->length;
  bool line = w->line;
  int error = 0;
  tw_check_outside();
  flockfile(stdout);
  TW_STATE->room.thread->has_output = true;
  check_may_print();
  if (stream == stdout) {
    if (!fits(length + line) || others_printed) error = empty();
    if (!error && fits(length + line)) {
      error = put_in_room(bytes, length, line);
      if (!error && in_terminal) error = empty();
    } else if (!error) {
      error = put(stdout, bytes, length, line);
      if (!error) error = empty();
    }
  } else {
    // The two streams can lead to the same place, where the order has to be right.
    error = empty();
    if (!error) error = put(stream, bytes, length, line);
  }
  TW_STATE->room.thread->has_output = false;
  funlockfile(stdout);
  w->error = error;
}

static void empty_outside(void *error) {
  flockfile(stdout);
  *(int *)error = empty();
  funlockfile(stdout);
}
void tw_flush_output(void) {
  if (is_over) return;
  int error = 0;
  tw_call(empty_outside, &error);
  if (error) failed(error);
}

void tw_write(FILE *stream, const char *bytes, size_t length, bool line) {
  tw_need_room();
  // What fits goes nowhere yet, and nobody waits for it.
  if (stream == stdout && !in_terminal && !__atomic_load_n(&others_printed, __ATOMIC_RELAXED) && !ftrylockfile(stdout)) {
    TW_STATE->room.thread->has_output = true;
    check_may_print();
    int error = 0;
    bool is_done = fits(length + line);
    if (is_done) error = put_in_room(bytes, length, line);
    TW_STATE->room.thread->has_output = false;
    funlockfile(stdout);
    if (error) failed(error);
    if (is_done) return;
  }
  struct writing w = {.stream = stream, .bytes = bytes, .length = length, .line = line};
  tw_call_with(bytes, write_outside, &w);
  if (w.error) failed(w.error);
}
