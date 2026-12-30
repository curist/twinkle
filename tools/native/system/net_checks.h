// For net_check.py, in each file of a program (`-include`): names that take until a file is there, and a look at
// what would be left open for another program that this one starts. With TW_COUNT_POLLS it says how often the system was
// asked, and about how many connections together.
// build.sh gives the option also to what it assembles, and to what shows traces.
#pragma once
#if !defined(__ASSEMBLER__) && !defined(TW_RENDERER)
#include <fcntl.h>
#include <netdb.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

__attribute__((unused)) static int slow_getaddrinfo(const char *host, const char *port, const struct addrinfo *hints, struct addrinfo **found) {
  const char *file = getenv("TW_NAMES_FROM");
  while (file && !(hints->ai_flags & AI_NUMERICHOST) && access(file, F_OK)) usleep(1000);
  return getaddrinfo(host, port, hints, found);
}
#define getaddrinfo slow_getaddrinfo

// One for all files.
__attribute__((weak)) unsigned long long test_polls, test_entries;

__attribute__((unused)) static int counted_poll(struct pollfd *asked, nfds_t count, int ms) {
  test_polls++;
  test_entries += count;
  return poll(asked, count, ms);
}
#define poll(asked, count, ms) counted_poll(asked, count, ms)

__attribute__((unused)) static void look_at_the_end(void) {
  if (getenv("TW_COUNT_POLLS")) fprintf(stderr, "polls: %llu, entries: %llu\n", test_polls, test_entries);
  if (!getenv("TW_SHOW_OPEN")) return;
  for (int fd = 3; fd < 1000; fd++) {
    struct stat s;
    struct sockaddr_storage at;
    socklen_t size = sizeof at;
    if (fstat(fd, &s)) continue;
    // Looking up a name leaves sockets of the system open, which are of another kind.
    if (!S_ISFIFO(s.st_mode) && (getsockname(fd, (struct sockaddr *)&at, &size) || (at.ss_family != AF_INET && at.ss_family != AF_INET6))) continue;
    if (!(fcntl(fd, F_GETFD) & FD_CLOEXEC)) printf("a new program would get %s %d\n", S_ISFIFO(s.st_mode) ? "pipe" : "socket", fd);
    if (!(fcntl(fd, F_GETFL) & O_NONBLOCK) && S_ISSOCK(s.st_mode)) printf("%d can block\n", fd);
  }
  fflush(stdout);
}
// Programs end with this.
#define _exit(code) (look_at_the_end(), _exit(code))
#endif
