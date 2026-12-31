// For net_check.py, in each file of a program (`-include`): names that take until the program writes to a pipe, and a look at
// what would be left open for another program that this one starts. With TW_COUNT_POLLS it says how often the system was
// asked, and about how many connections together.
// build.sh gives the option also to what it assembles, and to what shows traces.
#pragma once

// As in twinkle.h, which comes behind this file: what the first header of the system hides stays hidden.
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#if !defined(__ASSEMBLER__) && !defined(TW_RENDERER)
#include <errno.h>
#include <fcntl.h>
#include <netdb.h>
#include <poll.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>

// The thread that runs the tasks is the first one, and its number is that of the process.
static inline bool runs_tasks(void) {
#ifdef __APPLE__
  return pthread_main_np();
#else
  return syscall(SYS_gettid) == getpid();
#endif
}
static inline _Noreturn void end_with(const char *message) {
  fflush(stdout);
  fprintf(stderr, "error: %s\n", message);
  _exit(1);
}

__attribute__((unused)) static int slow_getaddrinfo(const char *host, const char *port, const struct addrinfo *hints, struct addrinfo **found) {
  bool is_name = !(hints->ai_flags & AI_NUMERICHOST);
  if (is_name && runs_tasks()) end_with("a name is looked up where tasks run, and stops all of them");
  // A thread opens the pipe, which takes until the program does so too, and the others wait for that thread.
  static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
  static bool there;
  const char *names = getenv("TW_NAMES_FROM");
  if (names && is_name) {
    pthread_mutex_lock(&lock);
    if (!there) {
      int fd = open(names, O_RDONLY | O_CLOEXEC);
      if (fd < 0) end_with("there is no pipe for the names");
      close(fd);
      there = true;
    }
    pthread_mutex_unlock(&lock);
  }
  return getaddrinfo(host, port, hints, found);
}
#define getaddrinfo slow_getaddrinfo

// One for all files.
__attribute__((weak)) unsigned long long test_polls, test_entries;

// The pipe of a name is there as long as somebody waits for the name. At the end of the program it may be gone already.
static void look_for_pipes(void) {
  for (int fd = 3; fd < 1000; fd++) {
    struct stat s;
    if (!fstat(fd, &s) && S_ISFIFO(s.st_mode) && !(fcntl(fd, F_GETFD) & FD_CLOEXEC)) end_with("a new program would get a pipe");
  }
}

__attribute__((unused)) static int counted_poll(struct pollfd *asked, nfds_t count, int ms) {
  if (getenv("TW_SHOW_OPEN")) look_for_pipes();
  test_polls++;
  test_entries += count;
  return poll(asked, count, ms);
}
#define poll(asked, count, ms) counted_poll(asked, count, ms)

// If there are too many files open, another try makes sense only after somebody has waited. From twinkle_wait_check.h.
extern unsigned long long tw_times_waited;
__attribute__((unused)) static int counted_accept(int fd, struct sockaddr *address, socklen_t *size) {
  static unsigned long long refused_at;
  int accepted = accept(fd, address, size);
  int error = errno;
  if (accepted < 0 && (error == EMFILE || error == ENFILE)) {
    if (refused_at == tw_times_waited + 1) end_with("a listener asks again and again although there are too many files open");
    refused_at = tw_times_waited + 1;
  }
  errno = error;
  return accepted;
}
#define accept(fd, address, size) counted_accept(fd, address, size)

__attribute__((unused)) static void look_at_the_end(void) {
  if (getenv("TW_COUNT_POLLS")) fprintf(stderr, "polls: %llu, entries: %llu\n", test_polls, test_entries);
  if (!getenv("TW_SHOW_OPEN")) return;
  for (int fd = 3; fd < 1000; fd++) {
    struct sockaddr_storage at;
    socklen_t size = sizeof at;
    // Looking up a name leaves sockets of the system open, which are of another kind.
    if (getsockname(fd, (struct sockaddr *)&at, &size) || (at.ss_family != AF_INET && at.ss_family != AF_INET6)) continue;
    if (!(fcntl(fd, F_GETFD) & FD_CLOEXEC)) printf("a new program would get socket %d\n", fd);
    if (!(fcntl(fd, F_GETFL) & O_NONBLOCK)) printf("%d can block\n", fd);
  }
  fflush(stdout);
}
// Programs end with this.
#define _exit(code) (look_at_the_end(), _exit(code))
#endif
