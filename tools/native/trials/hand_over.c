// Trial: how does machine code get from the compiler into the process that was started? The results are in
// docs/design/running-from-memory.md. For macOS on arm64 and Linux on arm64.
//
//   clang -O2 -DPAD hand_over.c -o hand_over        PAD makes the program as large as `twk`
//   hand_over exec KIND DIRTY IMAGE     uses DIRTY MB as a compiler does, makes an image of IMAGE MB, and starts itself again with it.
//                                       KIND is `shm`, `file` (one that was removed) or `memfd` (Linux)
//   hand_over fork DIRTY IMAGE          splits first. The child does that work, the parent waits and runs the code
//   hand_over limit KIND MB             only makes an image, writes all of it and reads it after `exec`
//   hand_over tests                     code from memory, with a page for variables behind it, that a child runs after `fork`, as `twk test` needs it
//   hand_over leaves KIND               stops between making the name and removing it, for `kill -9`
//
// `exec` and `fork` print microseconds: from the end of the work until the code can begin, until it has run, and the processor time of that.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#ifdef __APPLE__
#include <libkern/OSCacheControl.h>
#include <mach-o/dyld.h>
#endif
#ifdef PAD
__asm__(".data\n.globl _pad\n.globl pad\n_pad:\npad:\n.fill 12000000, 1, 7\n");
extern char pad[];
#endif

static double us(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1e6 + t.tv_nsec / 1e3; }
static double cpu(void) {
  struct rusage r; getrusage(RUSAGE_SELF, &r);
  return (r.ru_utime.tv_sec + r.ru_stime.tv_sec) * 1e6 + r.ru_utime.tv_usec + r.ru_stime.tv_usec;
}
_Noreturn static void fail(const char *what) { printf("%s: %s\n", what, strerror(errno)); exit(1); }

static const uint32_t code[] = {0x91000400, 0xd65f03c0}; // add x0, x0, #1; ret
typedef int64_t (*function)(int64_t);

static void work(size_t mb) {
  if (!mb) return;
  char *p = mmap(0, mb << 20, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
  for (size_t i = 0; i < mb << 20; i += 4096) p[i] = 1;
}
static void fill(char *to, size_t size) { for (size_t i = 0; i + 8 <= size; i += 8) memcpy(to + i, code, 8); }

static char *place(const char *image, size_t size) {
#ifdef __APPLE__
  char *p = mmap(0, size, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANON | MAP_JIT, -1, 0);
  if (p == MAP_FAILED) fail("MAP_JIT");
  pthread_jit_write_protect_np(0); memcpy(p, image, size); pthread_jit_write_protect_np(1);
  sys_icache_invalidate(p, size);
#else
  char *p = mmap(0, size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
  memcpy(p, image, size);
  if (mprotect(p, size, PROT_READ | PROT_EXEC)) fail("mprotect");
  __builtin___clear_cache(p, p + size);
#endif
  return p;
}
// As the loader does it: ordinary memory in place of the last pages of the code.
static void add_variables(char *at) {
  if (mmap(at, 65536, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_FIXED, -1, 0) == MAP_FAILED) fail("variables behind the code");
  *(volatile int64_t *)at = 1;
}
static int64_t run(char *p, size_t size) { return ((function)(void *)p)(1) + ((function)(void *)(p + size - 8))(1); }

static int new_image(const char *kind, size_t size, int stops) {
  int fd = -1; char name[64];
  snprintf(name, sizeof name, "%s/twinkle-%d", strcmp(kind, "shm") ? "/tmp" : "", getpid());
  if (!strcmp(kind, "shm")) {
    if ((fd = shm_open(name, O_RDWR | O_CREAT | O_EXCL, 0600)) < 0) fail("shm_open");
    if (stops) { printf("%s\n", name); fflush(stdout); pause(); }
    if (shm_unlink(name)) fail("shm_unlink");
  } else if (!strcmp(kind, "file")) {
    if ((fd = open(name, O_RDWR | O_CREAT | O_EXCL, 0600)) < 0) fail("open");
    if (stops) { printf("%s\n", name); fflush(stdout); pause(); }
    if (unlink(name)) fail("unlink");
  } else {
#ifdef __linux__
    if ((fd = memfd_create("image", MFD_CLOEXEC)) < 0) fail("memfd_create");
#endif
  }
  if (ftruncate(fd, (off_t)size)) fail("ftruncate");
  return fd;
}

static void become(char **v, char *how, int fd, double end, double used) {
  char number[16], at[40], spent[40], path[4096];
  snprintf(number, sizeof number, "%d", fd); snprintf(at, sizeof at, "%.0f", end); snprintf(spent, sizeof spent, "%.0f", used);
#ifdef __APPLE__
  uint32_t most = sizeof path; _NSGetExecutablePath(path, &most);
#else
  strcpy(path, "/proc/self/exe");
#endif
  fcntl(fd, F_SETFD, 0);
  execv(path, (char *[]){v[0], how, number, at, spent, 0});
  fail("execv");
}

int main(int c, char **v) {
  double begun = us();
  char *how = c > 1 ? v[1] : "";
  if (!strcmp(how, "again") || !strcmp(how, "check")) {
    double used = atof(v[4]); int fd = atoi(v[2]); struct stat s;
    if (fstat(fd, &s)) fail("fstat");
    size_t size = (size_t)s.st_size;
    if (!strcmp(how, "check")) {
      volatile char *p = mmap(0, size, PROT_READ, MAP_SHARED, fd, 0); size_t wrong = 0;
      if (p == MAP_FAILED) fail("mmap after exec");
      for (size_t i = 0; i < size; i += 4096) wrong += p[i] != 1;
      printf("%zu MB after exec, %zu wrong pages\n", size >> 20, wrong); return 0;
    }
#ifdef __APPLE__
    size = size & ~(size_t)16383;
#endif
    char *image = mmap(0, size, PROT_READ, MAP_SHARED, fd, 0);
    if (image == MAP_FAILED) fail("mmap");
    char *p = place(image, size); munmap(image, size); close(fd);
    int64_t r = run(p, size); double end = atof(v[3]);
    printf("%.0f %.0f %.0f%s\n", begun - end, us() - end, cpu() - used, r == 4 ? "" : " WRONG"); return 0;
  }
  if (!strcmp(how, "exec")) {
    size_t size = strtoull(v[4], 0, 10) << 20; work(strtoull(v[3], 0, 10));
    double end = us(), used = cpu(); int fd = new_image(v[2], size, 0);
    char *p = mmap(0, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (p == MAP_FAILED) fail("mmap");
    fill(p, size); become(v, "again", fd, end, used);
  }
  if (!strcmp(how, "fork")) {
    size_t size = strtoull(v[3], 0, 10) << 20; int ends[2]; double *said;
    char *image = mmap(0, (size_t)1 << 32, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANON | MAP_NORESERVE, -1, 0);
    said = mmap(0, 16384, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANON, -1, 0);
    if (image == MAP_FAILED || pipe(ends)) fail("mmap");
    double before = us(); pid_t child = fork();
    if (!child) { work(strtoull(v[2], 0, 10)); said[0] = us(); said[1] = cpu(); fill(image, size); write(ends[1], "", 1); said[2] = cpu(); _exit(0); }
    double split = us() - before, mine = cpu(); char byte; close(ends[1]);
    if (read(ends[0], &byte, 1) != 1) return 1;
    double told = us(); char *p = place(image, size); int64_t r = run(p, size); double ran = us(), used = cpu() - mine + said[2] - said[1];
    int status; waitpid(child, &status, 0);
    printf("%.0f %.0f %.0f split %.0f, child gone after %.0f%s\n", told - said[0], ran - said[0], used, split, us() - said[0], r == 4 ? "" : " WRONG"); return 0;
  }
  if (!strcmp(how, "limit")) {
    size_t size = strtoull(v[3], 0, 10) << 20; int fd = new_image(v[2], size, 0);
    char *p = mmap(0, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (p == MAP_FAILED) fail("mmap");
    memset(p, 1, size); become(v, "check", fd, 0, 0);
  }
  if (!strcmp(how, "leaves")) new_image(v[2], 1 << 20, 1);
  if (!strcmp(how, "tests")) {
    static char some[1 << 20]; fill(some, sizeof some); char *p = place(some, sizeof some);
    size_t size = sizeof some - 65536; add_variables(p + size);
    printf("before fork: %d\n", (int)run(p, size)); fflush(stdout);
    pid_t child = fork(); if (!child) _exit(run(p, size) + *(int64_t *)(p + size) == 5 ? 0 : 1);
    int status; waitpid(child, &status, 0);
    if (WIFSIGNALED(status)) printf("the child ends with signal %d\n", WTERMSIG(status));
    else printf("in the child: %s\n", WEXITSTATUS(status) ? "wrong" : "right");
    return 0;
  }
  return 2;
}
