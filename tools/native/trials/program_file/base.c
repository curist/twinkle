// A finished program that only misses its code. `put_together.py` adds that, without compiler, linker or `codesign`.
// macOS: the segments __TWCODE and __TWDATA grow. Linux: the code is behind the end of the program.
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef int code(uint64_t *variables);

static int run(const uint8_t *image, size_t size, uint64_t *variables, size_t room) {
  uint64_t length;
  memcpy(&length, image + 32, 8);
  if (size < 64 || memcmp(image, "TWINKLE1", 8) || length > size) return puts("no code in this program"), 1;
  variables[room / 8 - 1] = 7;  // the last one can be written
  int got = ((code *)(image + 64))(variables);
  printf("code of %zu bytes, %zu for variables: %d, last byte %d\n", (size_t)length, room, got, image[length - 1]);
  return got != 42 || variables[0] != 42 || image[length - 1] != 77;
}

#ifdef __APPLE__
#include <mach-o/getsect.h>
#include <mach-o/ldsyms.h>
int main(void) {
  unsigned long size, room;
  uint8_t *image = getsegmentdata(&_mh_execute_header, "__TWCODE", &size);
  uint64_t *variables = (void *)getsegmentdata(&_mh_execute_header, "__TWDATA", &room);
  return run(image, size, variables, room);
}
#else
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
int main(void) {
  int fd = open("/proc/self/exe", O_RDONLY | O_CLOEXEC);
  struct stat s;
  uint64_t end[2];  // where the code begins, and a mark
  if (fd < 0 || fstat(fd, &s) || pread(fd, end, 16, s.st_size - 16) != 16 || end[1] != 0x31444e45454c5754) return puts("no code in this program"), 1;
  size_t size = s.st_size - 16 - end[0], room = 1 << 20;
  uint8_t *image = mmap(0, size, PROT_READ | PROT_EXEC, MAP_PRIVATE, fd, end[0]);
  uint64_t *variables = mmap(0, room, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  close(fd);
  if (image == MAP_FAILED || variables == MAP_FAILED) return perror("mmap"), 1;
  return run(image, size, variables, room);
}
#endif
