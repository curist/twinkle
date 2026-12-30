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
// **Several threads.** What one call prints stays in one piece, with the end of its line, and in order with what others write to
// the other stream. The lock for that is the one that the C library has for `stdout`, so that a library which prints as well fits in. The system may let us
// wait for whoever reads the output, so what goes to the system is written while the thread is outside. As is waiting for the lock.
#include "twinkle_threads.h"

#include <fcntl.h>
#include <signal.h>
#include <unistd.h>

#define ROOM ((size_t)1 << 16)
// Some libraries use a few bytes of it for themselves.
#define USED_ROOM (ROOM - 64)
static bool is_over;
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
  sigaction(SIGPIPE, &action, 0);

  // If one of the three is closed, the next file that the program opens would take its place, and get what it prints.
  for (int fd = 0; fd <= 2; fd++) {
    if (fcntl(fd, F_GETFD) < 0 && open("/dev/null", O_RDWR) != fd) tw_die("there is no /dev/null in place of a closed input or output");
  }

  // Not every system makes a buffer of the size that it is asked for.
  static char output[ROOM];
  setvbuf(stdout, output, _IOFBF, sizeof output);
}

bool tw_output_is_left(void) { return __atomic_load_n(&printed, __ATOMIC_RELAXED); }

// All that can wait for the reader. Gives the error, or 0. The bytes are in an object that the caller holds.
static __attribute__((noinline)) int write_outside(FILE *stream, const char *bytes, size_t length, bool line) {
  int error = 0;
  // Whoever ends the program may have the lock for stops, and nobody needs to go on without it.
  bool goes_outside = !tw_ends_program(TW_STATE->room.thread), is_short = length + line <= USED_ROOM;
  if (goes_outside) tw_outside_begin();
  flockfile(stdout);
  TW_STATE->room.thread->has_output = true;
  // The two streams can lead to the same place, where the order has to be right.
  if (fflush(stdout)) error = tw_errno();
  __atomic_store_n(&printed, stream == stdout && is_short ? length + line : 0, __ATOMIC_RELAXED);
  if (!error && length && fwrite(bytes, 1, length, stream) != length) error = tw_errno();
  if (!error && line && putc('\n', stream) == EOF) error = tw_errno();
  if (!error && stream == stdout && !is_short && fflush(stdout)) error = tw_errno();
  TW_STATE->room.thread->has_output = false;
  funlockfile(stdout);
  if (goes_outside) tw_outside_end();
  return error;
}

void tw_flush_output(void) {
  if (is_over) return;
  int error = write_outside(stdout, "", 0, false);
  if (error) failed(error);
}

void tw_write(FILE *stream, const char *bytes, size_t length, bool line) {
  tw_need_room();
  if (stream == stdout && !ftrylockfile(stdout)) {
    TW_STATE->room.thread->has_output = true;
    bool fits = printed + length + line <= USED_ROOM;
    if (fits) {
      __atomic_store_n(&printed, printed + length + line, __ATOMIC_RELAXED);
      fwrite(bytes, 1, length, stdout);
      if (line) putc('\n', stdout);
    }
    TW_STATE->room.thread->has_output = false;
    funlockfile(stdout);
    if (fits) return;
  }
  int error = write_outside(stream, bytes, length, line);
  if (error) failed(error);
}

// For whoever ends the program. The lock is never given back, so nobody else prints any more.
void tw_keep_output(void) { flockfile(stdout); }
