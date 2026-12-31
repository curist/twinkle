// For parallel_check.py, in each file of a program (`-include`): who opened each number of a file, and who uses it. The system gives a number
// that is closed to the next one who asks, so a thread that closes a number twice, or while another one uses it, does harm to somebody
// else, once in a thousand times. Here the program ends as soon as that could have happened. Before each use of a socket others get a
// turn of the processor, which makes such moments frequent.
// build.sh gives the option also to the C around assembly, where all of this is a part of the assembly, and to what shows traces.
#pragma once
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#if !defined(TW_ASSEMBLY) && !defined(TW_RENDERER)
#include <fcntl.h>
#include <errno.h>
#include <sched.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/socket.h>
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
__attribute__((unused)) static int number_opened(int fd) {
  if (fd >= NUMBERS) number_is_wrong("is more than this test has room for", fd);
  if (fd >= 0 && __atomic_exchange_n(&numbers_open[fd], 1, __ATOMIC_SEQ_CST)) number_is_wrong("was closed behind the back of its owner", fd);
  return fd;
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
__attribute__((unused)) static ssize_t numbered_recv(int fd, void *to, size_t size, int how) { return WITH_NUMBER(fd, recv(fd_, to, size, how)); }
__attribute__((unused)) static ssize_t numbered_send(int fd, const void *from, size_t size, int how) { return WITH_NUMBER(fd, send(fd_, from, size, how)); }
__attribute__((unused)) static int numbered_bind(int fd, const struct sockaddr *at, socklen_t size) { return WITH_NUMBER(fd, bind(fd_, at, size)); }
__attribute__((unused)) static int numbered_listen(int fd, int count) { return WITH_NUMBER(fd, listen(fd_, count)); }
__attribute__((unused)) static int numbered_connect(int fd, const struct sockaddr *at, socklen_t size) { return WITH_NUMBER(fd, connect(fd_, at, size)); }
#define pipe(ends) numbered_pipe(ends)
#define open(...) number_opened(open(__VA_ARGS__))
#define openat(...) number_opened(openat(__VA_ARGS__))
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
