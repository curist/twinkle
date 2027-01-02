// A program that hands bytes to a new start of itself, which looks at what it got. For tools/checks/native/run_from_memory_check.py, on each system.
// `tw_start_with_image` is all that is tried here, so the bytes are no image that could run.
#include "twinkle.h"
#include "twinkle_start_image.h"

#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

enum { SIZE = 1000003 };
static unsigned char byte(size_t i) { return (unsigned char)(i * 31 + i / 4096); }

static void hand_over(void) {
  struct tw_image_memory m = tw_new_image_memory(SIZE);
  if (m.at) {
    for (size_t i = 0; i < SIZE; i++) ((unsigned char *)m.at)[i] = byte(i);
    tw_start_with_image(&m, (char *[]){"name", "", "(image 1)", "a b", 0});
  }
  // Each system has its own texts. Nothing is left of it.
  const char *error = m.error == ENOMEM ? "ENOMEM" : m.error == ENOENT ? "ENOENT" : m.error == EPERM ? "EPERM" : m.error == EEXIST ? "EEXIST" : "another error";
  printf("%s: %s%s\n", m.failed, error, m.at || m.file >= 0 ? ", and it is still there" : "");
}

static int look(int count, char **words) {
  int file = atoi(words[1] + strlen(TW_IMAGE_WORD));
  struct stat info;
  unsigned char *at = mmap(0, SIZE, PROT_READ, MAP_SHARED, file, 0);
  if (fstat(file, &info) || info.st_size < SIZE || at == MAP_FAILED) return puts("there is no file with the bytes"), 1;
  size_t wrong = 0;
  for (size_t i = 0; i < SIZE; i++) wrong += at[i] != byte(i);
  if (wrong) puts("other bytes");
  if (info.st_mode & 0077) puts("others have rights");
  for (int i = 0; i < count; i++) printf("[%s]", i == 1 ? "word" : words[i]);
#ifdef __linux__
  bool closed = write(file, "x", 1) < 0 && errno == EPERM && mmap(0, SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, file, 0) == MAP_FAILED && ftruncate(file, 1) < 0;
  if (!closed) printf(" can still be changed");
#endif
  puts("");
  return 0;
}

int main(int count, char **words) {
  if (count > 1 && !strncmp(words[1], TW_IMAGE_WORD, strlen(TW_IMAGE_WORD))) return look(count, words);
  tw_main(count, words, &(struct tw_program){.run = hand_over});
}
