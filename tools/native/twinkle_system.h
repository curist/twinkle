// Time, and the memory that there is. As everywhere in the runtime, these are POSIX calls or others that
// macOS and Linux share. So there is one version for all systems and no #ifdef, and what a system refuses
// ends the program with a message.
#pragma once

#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

// A clock that nobody sets.
static inline uint64_t tw_nanoseconds(void) {
  struct timespec now;
  clock_gettime(CLOCK_MONOTONIC, &now);
  return (uint64_t)now.tv_sec * 1000000000 + (uint64_t)now.tv_nsec;
}

// The error of the last call. Everyone else asks this function, which cannot be inlined: `errno` belongs to the thread, and a
// function that waits for something can go on in another one. Clang may keep the address from before,
// because it takes a function to stay in its thread.
__attribute__((noinline)) static int tw_errno(void) { return errno; }
// For the handler of a signal: what was interrupted may be about to read it.
__attribute__((noinline, unused)) static void tw_set_errno(int error) { errno = error; }

// ── Memory ────────────────────────────────────────────────────────────────────────────────

// The number in a file that a program can only read, or the largest one if there is none.
static uint64_t tw_limit_in_file(const char *path) {
  FILE *file = fopen(path, "re");
  if (!file) return UINT64_MAX;
  unsigned long long limit;
  int found = fscanf(file, "%llu", &limit);
  fclose(file);
  return found == 1 ? limit : UINT64_MAX;
}

// What a container or a service may use. Each process is in a group, in two forms: a line `0::/group`, or the older `7:memory:/group`,
// which has a folder for each kind of limit. The groups above can have a lower limit. In a container the path can be one that is only
// visible outside, and then the files are at the top. No call tells this, and a system without such files has no such limit.
// `limit_in` gives the limit of one group from the files in its folder, and UINT64_MAX is none. `root` is empty, except in tests.
static uint64_t tw_least_in_groups(const char *root, const char *kind, uint64_t (*limit_in)(const char *folder, bool is_old)) {
  char line[4096], path[4200];
  snprintf(path, sizeof path, "%s/proc/self/cgroup", root);
  FILE *groups = fopen(path, "re");
  if (!groups) return UINT64_MAX;
  uint64_t least = UINT64_MAX;
  while (fgets(line, sizeof line, groups)) {
    line[strcspn(line, "\n")] = 0;
    char *controllers = strchr(line, ':');
    char *group = controllers ? strchr(controllers + 1, ':') : 0;
    if (!group) continue;
    *controllers++ = 0;
    *group++ = 0;
    bool is_old = *controllers;
    if (is_old) {
      bool is_this = false;
      for (char *c = strtok(controllers, ","); c; c = strtok(0, ",")) is_this |= !strcmp(c, kind);
      if (!is_this) continue;
    }
    for (;;) {
      size_t end = strlen(group);
      while (end && group[end - 1] == '/') group[--end] = 0;
      if (snprintf(path, sizeof path, "%s/sys/fs/cgroup%s%s%s", root, is_old ? "/" : "", is_old ? kind : "", group) < (int)sizeof path) {
        uint64_t limit = limit_in(path, is_old);
        if (limit < least) least = limit;
      }
      char *last = strrchr(group, '/');
      if (!last) break;
      *last = 0;
    }
  }
  fclose(groups);
  return least;
}

static uint64_t tw_memory_of_group(const char *folder, bool is_old) {
  char path[4300];
  snprintf(path, sizeof path, is_old ? "%s/memory.limit_in_bytes" : "%s/memory.max", folder);
  return tw_limit_in_file(path);
}
static uint64_t tw_group_limit(const char *root) { return tw_least_in_groups(root, "memory", tw_memory_of_group); }

// The memory that this process can use, in bytes. 0 if the system does not tell.
static uint64_t tw_usable_memory(void) {
  long pages = sysconf(_SC_PHYS_PAGES), size = sysconf(_SC_PAGESIZE);
  if (pages <= 0 || size <= 0) return 0;
  uint64_t memory = (uint64_t)pages * (uint64_t)size, limit = tw_group_limit("");
  return limit < memory ? limit : memory;
}
