// For slow_reader.c, in each file of a program (`-include`): when the system does not take or give anything, and the program waits for that for
// the first time, this writes to the file with the number in TW_TELLS. Who tries again and again without waiting ends with the code 71.
// build.sh gives the option also to what it assembles.
#pragma once

// As in twinkle.h, which comes behind this file.
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#ifndef __ASSEMBLER__
#include <errno.h>
#include <poll.h>
#include <stdbool.h>
#include <stdlib.h>
#include <sys/select.h>
#include <sys/uio.h>
#include <unistd.h>

// Much more than what a system needs that says too early that there is room.
#define MOST_REFUSALS 1000
// One of each for all files.
__attribute__((weak)) int count_of_refusals;
__attribute__((weak)) bool has_told;
__attribute__((unused, noinline)) static ssize_t note_refusal(ssize_t n) {
  if (n >= 0 || errno != EAGAIN) __atomic_store_n(&count_of_refusals, 0, __ATOMIC_RELAXED);
  else if (__atomic_add_fetch(&count_of_refusals, 1, __ATOMIC_RELAXED) > MOST_REFUSALS) _exit(71);
  return n;
}
__attribute__((unused, noinline)) static void tell_of_wait(void) {
  const char *fd = getenv("TW_TELLS");
  if (fd && __atomic_load_n(&count_of_refusals, __ATOMIC_RELAXED) && !__atomic_exchange_n(&has_told, true, __ATOMIC_RELAXED) && write(atoi(fd), "", 1) < 0) _exit(72);
}
__attribute__((unused, noinline)) static int told_poll(struct pollfd *files, nfds_t count, int ms) {
  // That is no wait.
  if (poll(files, count, 0) <= 0 || !(files->revents & POLLNVAL)) tell_of_wait();
  return poll(files, count, ms);
}
// With TW_TAKES_PARTS the system takes no more than this at once. Without it nobody knows: a reader that is fast enough makes room while the
// system takes a long text, and then it takes all. What a test prints repeats itself after another number of bytes.
#define PART 1000
__attribute__((unused, noinline)) static ssize_t write_part(int fd, const void *bytes, size_t length) {
  return write(fd, bytes, length > PART && getenv("TW_TAKES_PARTS") ? PART : length);
}
// The first of them is never empty.
__attribute__((unused, noinline)) static ssize_t write_part_of(int fd, const struct iovec *parts, int count) {
  return getenv("TW_TAKES_PARTS") ? write_part(fd, parts->iov_base, parts->iov_len) : writev(fd, parts, count);
}
#define write(...) note_refusal(write_part(__VA_ARGS__))
#define writev(...) note_refusal(write_part_of(__VA_ARGS__))
#define read(...) note_refusal(read(__VA_ARGS__))
#define poll(...) told_poll(__VA_ARGS__)
#define select(...) (tell_of_wait(), select(__VA_ARGS__))
#endif
