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
// **A reader that is slower.** Then the program waits. Usually the system does that. But a pipe or a terminal can be open in a way that gives the
// error EAGAIN instead (O_NONBLOCK). That belongs to the open file and not to this process, so whoever shares it can have done it, and at any
// time: Node, ssh, a service that runs tests. Nobody here may change it back, since the others count on it. So each place that writes waits by itself and goes
// on where it stopped. The C library cannot do that: after this error, those of Linux throw away what they have not written yet. So it only
// keeps what is printed, in a buffer of ours, and `empty` writes it from there.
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
#include <stdarg.h>
#ifndef __APPLE__
#include <stdio_ext.h>
#endif
#include <sys/select.h>
#include <sys/uio.h>
#include <unistd.h>

#define ROOM ((size_t)1 << 16)
// Some libraries use a few bytes of it for themselves.
#define USED_ROOM (ROOM - 64)
static bool is_over;
// Whether somebody looks at it, so that nothing is collected.
static bool in_terminal;
// How much was printed since `stdout` was empty. At least what is in there, unless a C library prints too.
static size_t printed;

// ── Writing ───────────────────────────────────────────────────────────────────────────────

void tw_wait_for_file(int fd, bool writes) {
  struct pollfd question = {.fd = fd, .events = writes ? POLLOUT : POLLIN};
  // Whatever the answer is, and also if a signal comes: the next try tells.
  if (poll(&question, 1, -1) <= 0 || !(question.revents & POLLNVAL) || fd >= FD_SETSIZE) return;
  // macOS cannot do that for /dev/tty, but this.
  fd_set files;
  FD_ZERO(&files);
  FD_SET(fd, &files);
  select(fd + 1, writes ? 0 : &files, writes ? &files : 0, 0, 0);
}

// No system takes more at once.
#define MOST_AT_ONCE ((size_t)1 << 30)
static int write_parts(int fd, struct iovec *part, int count) {
  while (count) {
    if (!part->iov_len) {
      part++, count--;
      continue;
    }
    ssize_t n = part->iov_len > MOST_AT_ONCE ? write(fd, part->iov_base, MOST_AT_ONCE) : writev(fd, part, count);
    if (n < 0) {
      int error = tw_errno();
      if (error == EAGAIN) tw_wait_for_file(fd, true);
      else if (error != EINTR) return error;
      continue;
    }
    for (size_t rest = (size_t)n; rest;) {
      size_t done = rest < part->iov_len ? rest : part->iov_len;
      part->iov_base = (char *)part->iov_base + done;
      part->iov_len -= done;
      rest -= done;
      if (rest) part++, count--;
    }
  }
  return 0;
}
int tw_write_all(int fd, const char *bytes, size_t length) {
  return write_parts(fd, &(struct iovec){.iov_base = (char *)bytes, .iov_len = length}, 1);
}
static int write_line(int fd, const char *bytes, size_t length, bool line) {
  struct iovec parts[] = {{.iov_base = (char *)bytes, .iov_len = length}, {.iov_base = "\n", .iov_len = 1}};
  return write_parts(fd, parts, line ? 2 : 1);
}

void tw_say(const char *format, ...) {
  char text[1500];
  va_list values;
  va_start(values, format);
  int length = vsnprintf(text, sizeof text, format, values);
  va_end(values);
  if (length > 0) tw_write_all(2, text, (size_t)length < sizeof text ? (size_t)length : sizeof text - 1);
}

// ── What the C library keeps ──────────────────────────────────────────────────────────────

// A size that nobody else would choose. So it shows whether a library has given `stdout` another buffer, which only the C library can write.
static char room[ROOM + 24];
// Where its first byte goes. Some libraries use those before it for themselves.
static char *kept;

#ifdef __APPLE__
static size_t count_kept(void) { return stdout->_bf._base == (unsigned char *)room ? (size_t)(stdout->_p - stdout->_bf._base) : 0; }
static void forget_kept(void) { fpurge(stdout); }
// More than fits into the buffer, which the C library writes in the middle of a call. Here it can be told how.
static int write_for_library(void *stream, const char *bytes, int length) {
  int error = tw_write_all(fileno(stream), bytes, (size_t)length);
  if (!error) return length;
  tw_set_errno(error);
  return -1;
}
static void prepare_stream(FILE *stream) { stream->_write = write_for_library; }
#else
static size_t buffer_size;
static size_t count_kept(void) { return __fbufsize(stdout) == buffer_size ? __fpending(stdout) : 0; }
static void forget_kept(void) { __fpurge(stdout); }
// There is no way to tell it. See `tw_others_print`.
static void prepare_stream(FILE *stream) {}
#endif

static void start_keeping(void) {
  setvbuf(stdout, room, in_terminal ? _IOLBF : _IOFBF, sizeof room);
  prepare_stream(stdout);
  prepare_stream(stderr);
#ifndef __APPLE__
  buffer_size = __fbufsize(stdout);
#endif
  // No function says where the first byte is, but it can be seen.
  putc(1, stdout);
  kept = memchr(room, 1, sizeof room);
  if (!kept || count_kept() != 1) tw_die("internal: the C library does not keep the output where it should");
  forget_kept();
}

// ── Errors ────────────────────────────────────────────────────────────────────────────────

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

  in_terminal = isatty(1);
  // What a library prints does not go through here. In a terminal it shows its lines at once, as in a program in C.
  start_keeping();
}

// ── What a program prints ─────────────────────────────────────────────────────────────────

// Whether a C library ran since then, which may have printed to `stdout` as well. Nobody can ask how much.
static bool others_printed;
void tw_others_print(void) {
  if (!__atomic_load_n(&others_printed, __ATOMIC_RELAXED)) __atomic_store_n(&others_printed, true, __ATOMIC_RELAXED);
#ifndef __APPLE__
  // So that many calls that print a little do not fill the buffer. Only one that prints more than what is free here makes the C library
  // write, which then does not wait for the reader, and says so with an error.
  if (TW_UNLIKELY(__fpending(stdout) > ROOM / 2)) tw_flush_output();
#endif
}

bool tw_output_is_left(void) { return __atomic_load_n(&printed, __ATOMIC_RELAXED) || __atomic_load_n(&others_printed, __ATOMIC_RELAXED); }

// The next three are for who has the lock, and give the error, or 0.
static int empty(void) {
  __atomic_store_n(&printed, 0, __ATOMIC_RELAXED);
  __atomic_store_n(&others_printed, false, __ATOMIC_RELAXED);
  int fd = fileno(stdout);
  size_t count = count_kept();
  if (count) {
    int error = tw_write_all(fd, kept, count);
    if (error) return error;
    forget_kept();
  }
  // Does nothing, unless a library has chosen another buffer.
  if (fflush(stdout)) return tw_errno();
  // A library can have had the error and said nothing, and what it printed may be gone. Then nobody knows the reason any more, but
  // whether there is still a reader can be asked, and whether the C library had to write without waiting.
  if (!ferror(stdout)) return 0;
  struct pollfd reader = {.fd = fd, .events = POLLOUT};
  if (poll(&reader, 1, 0) > 0 && reader.revents & (POLLERR | POLLHUP)) return EPIPE;
  return fcntl(fd, F_GETFL) & O_NONBLOCK ? EAGAIN : EIO;
}
static bool fits(size_t size) { return printed + size <= USED_ROOM; }
static int put_in_room(const char *bytes, size_t length, bool line) {
  __atomic_store_n(&printed, printed + length + line, __ATOMIC_RELAXED);
  if (length && fwrite(bytes, 1, length, stdout) != length) return tw_errno();
  if (line && putc('\n', stdout) == EOF) return tw_errno();
  return 0;
}

#ifdef TW_CHECK_STOPS
static bool is_over_for_others;
static void check_may_print(void) {
  if (is_over_for_others && !tw_ends_program(TW_STATE->room.thread)) tw_wrong("a thread prints while another one ends the program");
}
#else
#define check_may_print() ((void)0)
#endif
// For whoever ends the program. The lock is never given back, so nobody else prints any more.
void tw_keep_output(void) {
  flockfile(stdout);
#ifdef TW_CHECK_STOPS
  is_over_for_others = true;
#endif
}
// For one that wanted to end it as well, in the middle of what it prints.
void tw_give_output(void) {
  struct tw_thread *me = TW_STATE->room.thread;
  if (!me->has_output) return;
  me->has_output = false;
  funlockfile(stdout);
}

void tw_take_output(int ms) {
  for (; ftrylockfile(stdout); ms--) {
    if (!ms) {
      is_over = true;
      return;
    }
    nanosleep(&(struct timespec){.tv_nsec = 1000000}, 0);
  }
#ifdef TW_CHECK_STOPS
  is_over_for_others = true;
#endif
  // Who ends the program has no other use for an error here.
  if (empty()) {}
  is_over = true;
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
  bool is_kept = stream == stdout && !in_terminal;
  // The two streams can lead to the same place, where the order has to be right.
  if (!is_kept || !fits(length + line) || others_printed) error = empty();
  if (!error) error = is_kept && fits(length + line) ? put_in_room(bytes, length, line) : write_line(fileno(stream), bytes, length, line);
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
  if (TW_UNLIKELY(is_over) && tw_ends_program(TW_STATE->room.thread)) {
    write_line(fileno(stream), bytes, length, line);
    return;
  }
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
