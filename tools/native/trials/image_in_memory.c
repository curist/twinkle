// Hands bytes to the next program purely in memory, in the steps of docs/design/running-from-memory.md.
// Linux: memfd_create, sealed. macOS: shm_open without rights, its name removed at once.
//   cc -O2 image_in_memory.c -o t && ./t [MB]
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

static void must(int ok, const char *what) {
  printf("%s %s%s%s\n", ok ? "ok    " : "FAILED", what, ok ? "" : ": ", ok ? "" : strerror(errno));
  fflush(stdout);
  if (!ok) exit(1);
}

static int new_memory(void) {
#ifdef __linux__
  return memfd_create("twinkle", MFD_CLOEXEC | MFD_ALLOW_SEALING);
#else
  char name[32];
  snprintf(name, sizeof name, "/twinkle-%08x", arc4random());
  int fd = shm_open(name, O_RDWR | O_CREAT | O_EXCL, 0);
  must(fd >= 0, "a new object without rights");
  must(shm_open(name, O_RDWR, 0) < 0 && errno == EACCES, "nobody else can open it while it has a name");
  must(!shm_unlink(name), "its name is removed");
  must(shm_open(name, O_RDWR, 0) < 0 && errno == ENOENT, "nobody finds it any more");
  return fd;
#endif
}

int main(int argc, char **argv) {
  if (argc == 4 && !strcmp(argv[1], "(image")) {
    int fd = atoi(argv[2]);
    size_t size = strtoull(argv[3], 0, 10);
    struct stat s;
    must(!fstat(fd, &s) && (size_t)s.st_size >= size, "the next program has it");
    unsigned char *m = mmap(0, size, PROT_READ, MAP_SHARED, fd, 0);
    must(m != MAP_FAILED, "it can read it");
    size_t wrong = 0;
    for (size_t i = 0; i < size; i += 4096) wrong += m[i] != (unsigned char)(i >> 12);
    must(!wrong && m[size - 1] == 77, "all bytes are right");
#ifdef __linux__
    must(write(fd, "x", 1) < 0 && errno == EPERM, "nobody can write to it");
    must(mmap(0, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0) == MAP_FAILED, "nobody can map it for writing");
    must(ftruncate(fd, 1) < 0, "nobody can make it shorter");
#endif
    return 0;
  }
  size_t size = (argc > 1 ? atoi(argv[1]) : 13) * (size_t)1048576 + 4100;
  int fd = new_memory();
  must(fd >= 0, "memory for the image");
  must(!ftruncate(fd, size), "its size");
  unsigned char *m = mmap(0, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
  must(m != MAP_FAILED, "it can be written");
  for (size_t i = 0; i < size; i += 4096) m[i] = i >> 12;
  m[size - 1] = 77;
  munmap(m, size);
#ifdef __linux__
  must(!fcntl(fd, F_ADD_SEALS, F_SEAL_WRITE | F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_SEAL), "it is sealed");
#endif
  must(fcntl(fd, F_GETFD) & FD_CLOEXEC, "other programs do not get it");
  must(!fcntl(fd, F_SETFD, 0), "the next program gets it");
  char number[16], length[32];
  snprintf(number, sizeof number, "%d", fd);
  snprintf(length, sizeof length, "%zu", size);
  execv(argv[0], (char *[]){argv[0], "(image", number, length, 0});
  must(0, "exec");
}
