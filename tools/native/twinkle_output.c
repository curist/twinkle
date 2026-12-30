// What a program prints. All of it goes through here, and so does each error that the system has with it.
//
// - Nobody reads it any more, as with `prog | head`: the program ends at once, without a word and with the exit code 0. The rest
//   of what it would do is of no use to anybody.
// - Anything else, such as a full disk: the program ends with an error. What was printed is not all there, so it must not
//   look like success.
//
// Wasm does the same. But output is collected here, so an error can come later than the line that it is about: when there is
// enough, when the program waits or prints an error, or at its end. So nobody knows whose it is, and a task cannot catch it.
#include "twinkle.h"

#include <fcntl.h>
#include <signal.h>
#include <unistd.h>

static bool is_over;

_Noreturn static void failed(int error) {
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
  static char output[1 << 16];
  setvbuf(stdout, output, _IOFBF, sizeof output);
}

void tw_flush_output(void) {
  if (!is_over && fflush(stdout)) failed(tw_errno());
}

void tw_write(FILE *stream, const char *bytes, size_t length, bool line) {
  tw_need_room();
  // The two streams can lead to the same place, where the order has to be right.
  if (stream == stderr) tw_flush_output();
  if (length && fwrite(bytes, 1, length, stream) != length) failed(tw_errno());
  if (line && putc('\n', stream) == EOF) failed(tw_errno());
}
