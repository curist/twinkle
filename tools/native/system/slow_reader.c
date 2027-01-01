// Runs a program whose output nobody reads at first, for output_check.py. What it prints goes to a pipe or a terminal that is full and
// gives an error instead of letting the program wait (O_NONBLOCK).
//
//   slow_reader pipe|terminal|/dev/tty reads|goes|asks|answers|parts PROGRAM ARG ...
//
// Nothing here depends on time: the program says when it waits for the first time (slow_reader.h), and only then the reader
//
//   reads     everything
//   goes      reads a little and goes away
//   asks      lets another task of the program do something, and reads only when that is done
//   answers   the same as `reads`, and the program gets its input only now
//   parts     the same as `reads`, and the system never takes a long text at once (slow_reader.h)
//
// The program gets two more arguments: the number of a file that ends when the other task may go on, and of one that it then writes to.
// What the program printed comes out here. How it ended goes to the other output, and what else was wrong.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/wait.h>
#include <termios.h>
#include <unistd.h>
#ifdef __APPLE__
#include <util.h>
#else
#include <pty.h>
#endif

static _Noreturn void give_up(const char *what) {
  fprintf(stderr, "slow_reader: %s: %s\n", what, strerror(errno));
  exit(99);
}
static void must(bool is_so, const char *what) {
  if (!is_so) give_up(what);
}
static void stays_here(int fd) { must(!fcntl(fd, F_SETFD, FD_CLOEXEC), "fcntl"); }
static void never_blocks(int fd) { must(!fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) | O_NONBLOCK), "fcntl"); }

// What was there before the program.
static size_t filled;
static void fill(int fd) {
  char filler[1000] = {0};
  // The last bytes one by one, since a pipe takes a small piece only as a whole.
  for (size_t size = sizeof filler; size; size = size == 1 ? 0 : 1) {
    for (ssize_t n; (n = write(fd, filler, size)) > 0;) filled += (size_t)n;
    must(errno == EAGAIN, "the place does not get full");
  }
}
static void show(const char *bytes, size_t length) {
  size_t first = length < filled ? length : filled;
  filled -= first;
  fwrite(bytes + first, 1, length - first, stdout);
}
// False if there is nothing now, or never will be.
static bool pass_on(int from) {
  char bytes[1 << 14];
  ssize_t n = read(from, bytes, sizeof bytes);
  if (n > 0) show(bytes, (size_t)n);
  return n > 0;
}

int main(int argc, char **argv) {
  must(argc > 3, "no program");
  const char *place = argv[1], *then = argv[2];
  bool is_pipe = !strcmp(place, "pipe"), has_name = !strcmp(place, "/dev/tty");
  int ends[2], told[2], go[2], input[2];
  if (is_pipe) {
    must(!pipe(ends), "pipe");
  } else {
    struct termios raw;
    must(!openpty(&ends[0], &ends[1], 0, 0, 0), "openpty");
    // So that nothing changes the ends of lines.
    must(!tcgetattr(ends[1], &raw), "tcgetattr");
    cfmakeraw(&raw);
    must(!tcsetattr(ends[1], TCSANOW, &raw), "tcsetattr");
  }
  must(!pipe(told) && !pipe(go) && !pipe(input), "pipe");
  stays_here(ends[0]), stays_here(ends[1]), stays_here(told[0]), stays_here(go[1]), stays_here(input[0]), stays_here(input[1]);
  never_blocks(ends[1]), never_blocks(input[0]);
  fill(ends[1]);
#ifdef __linux__
  // The system moves the first bytes of a terminal on to who reads it, a little later and as many as fit there. Then there is room once more.
  for (int ready = 0; !is_pipe && ready < 4095;) {
    must(!ioctl(ends[0], FIONREAD, &ready), "ioctl");
    poll(0, 0, 1);
  }
  fill(ends[1]);
#endif

  pid_t program = fork();
  must(program >= 0, "fork");
  if (!program) {
    int out = ends[1];
    if (has_name) {
      must(setsid() > 0 && !ioctl(out, TIOCSCTTY, 0), "no terminal for the program");
      out = open("/dev/tty", O_RDWR | O_NONBLOCK);
      must(out >= 0, "/dev/tty");
    }
    must(dup2(input[0], 0) == 0 && dup2(out, 1) == 1 && dup2(out, 2) == 2, "dup2");
    char names[2][20], **words = calloc((size_t)argc + 1, sizeof *words);
    for (int i = 3; i < argc; i++) words[i - 3] = argv[i];
    snprintf(names[0], sizeof names[0], "/dev/fd/%d", go[0]);
    snprintf(names[1], sizeof names[1], "/dev/fd/%d", told[1]);
    words[argc - 3] = names[0];
    words[argc - 2] = names[1];
    setenv("TW_TELLS", names[1] + strlen("/dev/fd/"), 1);
    if (!strcmp(then, "parts")) setenv("TW_TAKES_PARTS", "1", 1);
    execv(words[0], words);
    give_up("exec");
  }
  close(told[1]), close(go[0]), close(input[0]);

  char byte;
  const char *wrong = "";
  if (read(told[0], &byte, 1) != 1) wrong = ", and never waited";
  if (!strcmp(then, "answers")) must(write(input[1], "an answer", 9) == 9, "write");
  close(input[1]);
  if (!strcmp(then, "asks")) {
    close(go[1]);
    if (read(told[0], &byte, 1) != 1) wrong = ", and the other task did nothing";
  }
  if (!strcmp(then, "goes")) {
    must(read(ends[0], &(char[100]){0}, 100) > 0, "read");
    close(ends[0]), close(ends[1]);
  } else {
    // Nobody writes there any more when the program has ended.
    struct pollfd from[] = {{.fd = ends[0], .events = POLLIN}, {.fd = told[0], .events = POLLIN}};
    while (poll(from, 2, -1) < 0 || !(from[1].revents & POLLHUP)) {
      if (from[0].revents) pass_on(ends[0]);
    }
    if (!(fcntl(ends[1], F_GETFL) & O_NONBLOCK)) wrong = ", and the place is not as it was";
    // What is left can get lost on macOS when nobody has the terminal open any more, and can still be on its way on Linux.
    never_blocks(ends[0]);
    while (pass_on(ends[0])) {}
    fcntl(ends[0], F_SETFL, 0);
    close(ends[1]);
    while (pass_on(ends[0])) {}
  }
  int status;
  must(waitpid(program, &status, 0) == program, "waitpid");
  fflush(stdout);
  fprintf(stderr, "%d%s", WIFSIGNALED(status) ? 128 + WTERMSIG(status) : WEXITSTATUS(status), wrong);
  return 0;
}
