// For parallel_check.py and suite_check.py, in each file of a program (`-include`): who opened each number of a file, and who uses it. The system gives a number
// that is closed to the next one who asks, so a thread that closes a number twice, or while another one uses it, does harm to somebody
// else, once in a thousand times. Here the program ends as soon as that could have happened. Before each use of a socket others get a
// turn of the processor, which makes such moments frequent.
// It also writes down why a connection broke, in the file that TW_SHOW_BROKEN names. A program only learns that it did, and the system can have
// done it because of the time.
// build.sh gives the option also to what it assembles, and to what shows traces.
#pragma once
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#if !defined(__ASSEMBLER__) && !defined(TW_RENDERER)
#include <fcntl.h>
#include <errno.h>
#include <sched.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#define NUMBERS 4096
// One for all files: 1 for a number that is open, and how many use it now.
__attribute__((weak)) int numbers_open[NUMBERS], numbers_used[NUMBERS];

static inline _Noreturn void number_is_wrong(const char *what, int fd) {
  char text[120];
  int length = snprintf(text, sizeof text, "error: number %d %s\n", fd, what);
  if (write(2, text, (size_t)length) < 0) {}
  _exit(1);
}
// When each number was opened, and when somebody last read or wrote there.
__attribute__((weak)) uint64_t numbers_opened_at[NUMBERS], numbers_used_at[NUMBERS];
static inline uint64_t number_clock(void) {
  struct timespec now;
  clock_gettime(CLOCK_MONOTONIC, &now);
  return (uint64_t)now.tv_sec * 1000000000 + (uint64_t)now.tv_nsec;
}
// `n` is what `call` gave.
__attribute__((unused)) static ssize_t number_answered(int fd, const char *call, ssize_t n) {
  int error = errno;
  uint64_t now = number_clock(), opened = __atomic_load_n(&numbers_opened_at[fd], __ATOMIC_RELAXED);
  uint64_t before = __atomic_exchange_n(&numbers_used_at[fd], now, __ATOMIC_RELAXED);
  const char *path = getenv("TW_SHOW_BROKEN");
  if (n < 0 && error != EAGAIN && error != EINTR && path) {
    char text[300];
    int length = snprintf(text, sizeof text, "%s with number %d: %s, %.1f s after it was opened and %.1f s after the last call with it\n",
                          call, fd, strerror(error), (double)(now - opened) / 1e9, (double)(now - before) / 1e9);
    // One call for each line, so those of several threads do not get mixed.
    int to = open(path, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0666);
    if (to < 0 || write(to, text, (size_t)length) < 0) number_is_wrong("broke, and nobody can write down why", fd);
    close(to);
  }
  errno = error;
  return n;
}
__attribute__((unused)) static int number_opened(int fd) {
  if (fd >= NUMBERS) number_is_wrong("is more than this test has room for", fd);
  if (fd >= 0 && __atomic_exchange_n(&numbers_open[fd], 1, __ATOMIC_SEQ_CST)) number_is_wrong("was closed behind the back of its owner", fd);
  if (fd >= 0) numbers_opened_at[fd] = numbers_used_at[fd] = number_clock();
  return fd;
}
// Those that the program has from the one who started it, like the image that it runs. It may close them.
__attribute__((weak)) bool numbers_inherited;
__attribute__((constructor, unused)) static void find_inherited_numbers(void) {
  if (numbers_inherited) return;
  numbers_inherited = true;
  for (int fd = 3; fd < NUMBERS; fd++) if (fcntl(fd, F_GETFD) >= 0) number_opened(fd);
}
__attribute__((unused)) static int number_closed(int fd) {
  if (__atomic_load_n(&numbers_used[fd], __ATOMIC_SEQ_CST)) number_is_wrong("is closed while another thread uses it", fd);
  if (!__atomic_exchange_n(&numbers_open[fd], 0, __ATOMIC_SEQ_CST)) number_is_wrong("is closed, but nobody has it", fd);
  return fd;
}
__attribute__((unused)) static int number_used(int fd) {
  __atomic_add_fetch(&numbers_used[fd], 1, __ATOMIC_SEQ_CST);
  if (!__atomic_load_n(&numbers_open[fd], __ATOMIC_SEQ_CST)) number_is_wrong("is used after it was closed", fd);
  for (int i = 0; i < 4; i++) sched_yield();
  return fd;
}
// `call` is about `fd_`, which is the number `used`.
#define WITH_NUMBER(used, call)                                                  \
  ({                                                                             \
    int fd_ = number_used(used);                                                 \
    __auto_type r_ = (call);                                                     \
    int error_ = errno;                                                          \
    __atomic_sub_fetch(&numbers_used[fd_], 1, __ATOMIC_SEQ_CST);                 \
    errno = error_;                                                              \
    r_;                                                                          \
  })
__attribute__((unused)) static int numbered_pipe(int ends[2]) {
  int failed = pipe(ends);
  for (int i = 0; !failed && i < 2; i++) number_opened(ends[i]);
  return failed;
}
__attribute__((unused)) static int numbered_accept(int fd, struct sockaddr *at, socklen_t *size) { return number_opened(WITH_NUMBER(fd, accept(fd_, at, size))); }
__attribute__((unused)) static ssize_t numbered_recv(int fd, void *to, size_t size, int how) { return WITH_NUMBER(fd, number_answered(fd_, "recv", recv(fd_, to, size, how))); }
__attribute__((unused)) static ssize_t numbered_send(int fd, const void *from, size_t size, int how) { return WITH_NUMBER(fd, number_answered(fd_, "send", send(fd_, from, size, how))); }
__attribute__((unused)) static int numbered_bind(int fd, const struct sockaddr *at, socklen_t size) { return WITH_NUMBER(fd, bind(fd_, at, size)); }
__attribute__((unused)) static int numbered_listen(int fd, int count) { return WITH_NUMBER(fd, listen(fd_, count)); }
__attribute__((unused)) static int numbered_connect(int fd, const struct sockaddr *at, socklen_t size) { return WITH_NUMBER(fd, connect(fd_, at, size)); }
#define pipe(ends) numbered_pipe(ends)
#define open(...) number_opened(open(__VA_ARGS__))
#define openat(...) number_opened(openat(__VA_ARGS__))
#define mkstemp(path) number_opened(mkstemp(path))
#define shm_open(...) number_opened(shm_open(__VA_ARGS__))
#define memfd_create(name, flags) number_opened(memfd_create(name, flags))
#define mkostemp(...) number_opened(mkostemp(__VA_ARGS__))
#define socket(...) number_opened(socket(__VA_ARGS__))
#define accept numbered_accept
#define close(fd) close(number_closed(fd))
#define recv numbered_recv
#define send numbered_send
#define bind numbered_bind
#define listen numbered_listen
#define connect numbered_connect
#endif
