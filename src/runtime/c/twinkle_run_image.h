// The start of a program that can run others from memory. The C backend includes this in one file of a program that uses `start_image`, behind the list
// of what the code can use, and calls `tw_run_image` before anything else. See docs/design/running-from-memory.md.
#pragma once

#include "twinkle_start_image.h"

#if TW_RUNS_IMAGES
// Has instructions of the one processor that there is code for.
#include "twinkle_machine_code.h"

#include <sys/stat.h>
#include <unistd.h>

// The whole file, only for reading, and its size. 0 if it is none with an image in it.
static const struct tw_image *tw_open_image(int file, size_t *size) {
  struct stat info;
  if (fstat(file, &info) || info.st_size <= 0) return 0;
  *size = (size_t)info.st_size;
  // macOS refuses a private one.
  void *at = mmap(0, *size, PROT_READ, MAP_SHARED, file, 0);
  return at == MAP_FAILED ? 0 : at;
}

const struct tw_program *tw_load_program(const struct tw_image *image, size_t size) {
  if (size >= sizeof image->agreed && memcmp(image->agreed, TW_FINGERPRINT, sizeof image->agreed)) {
    tw_refuse_image("it was made for another runtime. Either this program was replaced in the meantime, and it helps to start it again, "
                    "or an older compiler has built it, and it helps to build it again with itself");
  }
  const char *problem = tw_problem_of_image(image, size);
  if (problem) tw_refuse_image(problem);

  static struct tw_loaded loaded;
  tw_load_image(image, 0, &loaded);
  tw_seal_code(&loaded);
  return &loaded.program;
}

// Does not come back if there is an image. There is no heap yet, and no other thread.
void tw_run_image(int count, char **words) {
  size_t prefix = sizeof TW_IMAGE_WORD - 1;
  if (count < 2 || strncmp(words[1], TW_IMAGE_WORD, prefix)) return;
  const char *number = words[1] + prefix;
  char *end;
  long file = *number >= '0' && *number <= '9' ? strtol(number, &end, 10) : -1;
  if (file < 0 || file > INT32_MAX || strcmp(end, ")")) tw_refuse_image("the word for it is not complete");
  size_t size;
  const struct tw_image *image = tw_open_image((int)file, &size);
  if (!image) tw_refuse_image("there is none");
  const struct tw_program *program = tw_load_program(image, size);
  munmap((void *)image, size);
  close((int)file);
  // The program does not see the word.
  for (int i = 1; i < count; i++) words[i] = words[i + 1];
  tw_main(count - 1, words, program);
}
#else
void tw_run_image(int count, char **words) { (void)count, (void)words; }
#endif
