// For waits.c: the system calls of twinkle_wait.c, twinkle_net.c and twinkle_process.c go to functions there, which answer from
// a list. wait_check.py puts this before the text of twinkle_system.h, in a copy of the runtime, so it is in every file. Nothing
// else changes: the scheduler, the lists of those that wait and the connections are the real ones.
#pragma once
#ifndef TW_RENDERER
#include <errno.h>
#include <fcntl.h>
#include <netdb.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <spawn.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

int test_clock_gettime(clockid_t clock, struct timespec *now);
int test_poll(struct pollfd *asked, nfds_t count, int ms);
ssize_t test_read(int fd, void *to, size_t most);
int test_pipe(int ends[2]);
int test_close(int fd);
int test_fcntl(int fd, int what, int value);
int test_socket(void);
int test_connect(int fd, const struct sockaddr *address);
int test_accept(int fd);
ssize_t test_recv(int fd, void *to, size_t most);
ssize_t test_send(int fd, const void *from, size_t length);
int test_getsockopt(int fd, int *error);
int test_getaddrinfo(const char *host, const struct addrinfo *hints, struct addrinfo **found);
void test_freeaddrinfo(struct addrinfo *found);
ssize_t test_write(int fd, const void *from, size_t length);
int test_pthread_create(const char *name, void *(*f)(void *), void *value);
int test_posix_spawnp(pid_t *process);
pid_t test_waitpid(pid_t process, int *status);
int test_waitid(pid_t process, siginfo_t *about);
_Noreturn void test_exit(int code);

#define clock_gettime(clock, now) test_clock_gettime(clock, now)
#define poll(asked, count, ms) test_poll(asked, count, ms)
#define read(fd, to, most) test_read(fd, to, most)
#define write(fd, from, length) test_write(fd, from, length)
#define pipe(ends) test_pipe(ends)
#define close(fd) test_close(fd)
#define fcntl(fd, ...) test_fcntl(fd, __VA_ARGS__, 0)
#define test_fcntl(fd, what, value, ...) test_fcntl(fd, what, value)
#define socket(family, type, protocol) test_socket()
#define setsockopt(fd, level, option, value, size) ((void)(fd), 0)
#define bind(fd, address, size) ((void)(fd), 0)
#define listen(fd, most) ((void)(fd), 0)
#define connect(fd, address, size) test_connect(fd, address)
#define accept(fd, address, size) test_accept(fd)
#define recv(fd, to, most, how) test_recv(fd, to, most)
#define send(fd, from, length, how) test_send(fd, from, length)
#define getsockopt(fd, level, option, error, size) test_getsockopt(fd, error)
#define getaddrinfo(host, port, hints, found) test_getaddrinfo(host, hints, found)
#define freeaddrinfo(found) test_freeaddrinfo(found)
#define pthread_create(thread, options, f, value) test_pthread_create(#f, f, value)
#define posix_spawnp(process, ...) test_posix_spawnp(process)
#define waitpid(process, status, how) test_waitpid(process, status)
#define waitid(kind, process, about, how) test_waitid((pid_t)(process), about)
// Programs end with this.
#define _exit(code) test_exit(code)
#endif
