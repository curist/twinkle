// How many processors the program may use, for the number of threads that run tasks.
//
// A machine, a container and a service can each give fewer than there are: the system can keep a process on some of them, and a group
// (see `tw_least_in_groups`) can have a share of the time of all. A share of two and a half is three threads: with two, half a
// processor would never be used.
#pragma once

#ifndef _GNU_SOURCE
#define _GNU_SOURCE // for sched_getaffinity
#endif
#include "twinkle_system.h"

#ifdef __linux__
#include <sched.h>
#endif

// In a file with `max 100000` or `250000 100000`: how much of each so many microseconds. In the older form these are two files, and -1 is no limit.
static uint64_t tw_processors_of_group(const char *folder, bool is_old) {
  char path[4300], text[64] = "";
  long long share = -1, of = 0;
  snprintf(path, sizeof path, is_old ? "%s/cpu.cfs_quota_us" : "%s/cpu.max", folder);
  FILE *file = fopen(path, "re");
  if (!file) return UINT64_MAX;
  if (!fgets(text, sizeof text, file)) text[0] = 0;
  fclose(file);
  int found = sscanf(text, "%lld %lld", &share, &of);
  if (is_old && found == 1) {
    snprintf(path, sizeof path, "%s/cpu.cfs_period_us", folder);
    uint64_t period = tw_limit_in_file(path);
    of = period > INT64_MAX ? 0 : (long long)period;
  }
  return share > 0 && of > 0 ? ((uint64_t)share + (uint64_t)of - 1) / (uint64_t)of : UINT64_MAX;
}

// `root` is empty, except in tests.
static uint32_t tw_usable_processors(const char *root) {
  long there = sysconf(_SC_NPROCESSORS_ONLN);
  uint64_t count = there > 0 ? (uint64_t)there : 1;
#ifdef __linux__
  // Not every library looks at this for the number above.
  cpu_set_t ours;
  if (!sched_getaffinity(0, sizeof ours, &ours)) count = (uint64_t)CPU_COUNT(&ours);
#endif
  uint64_t limit = tw_least_in_groups(root, "cpu", tw_processors_of_group);
  if (limit < count) count = limit;
  return count ? (uint32_t)count : 1;
}
