// Hands a program in memory to a new start of this one, see docs/design/running-from-memory.md. `twinkle_run_image.h` takes it.
#pragma once

#include "twinkle_system.h"

// In front of the number of the open file, as the first argument behind the name of the program.
#define TW_IMAGE_WORD "(image "

#if defined(__APPLE__) && defined(__aarch64__)
#define TW_RUNS_IMAGES 1
#else
#define TW_RUNS_IMAGES 0
#endif

// Memory for this many bytes that only this process can open, as an open file. It has no name that anybody could find, and is never on a disk. `at` is where
// it can be written. What did not work if that gives -1, with the error.
struct tw_image_memory {
  int file;
  void *at;
  size_t size;
  const char *failed;
  int error;
};
struct tw_image_memory tw_new_image_memory(size_t size);

// This program starts once more, in the same process, and gets the memory and these arguments. The first one is its name, and there has to be one.
// Nobody can change the memory any more. Only comes back if that does not work, and then the memory is gone.
void tw_start_with_image(struct tw_image_memory *memory, char *const words[]);
