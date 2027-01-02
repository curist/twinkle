// Hands a program in memory to a new start of this one, see docs/design/running-from-memory.md. `twinkle_run_image.h` takes it.
#pragma once

#include "twinkle_system.h"

#include <limits.h>

// In front of the number of the open file, as the first argument behind the name of the program.
#define TW_IMAGE_WORD "(image "

#if (defined(__APPLE__) && defined(__aarch64__)) || (defined(__linux__) && (defined(__x86_64__) || defined(__aarch64__)))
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

// ── For a start in another process, outside of the stack of a task ────────────────────────

#define TW_NO_NEW_START "this program does not start again"

struct tw_image_start {
  char path[PATH_MAX], word[sizeof TW_IMAGE_WORD + 12];
  // Freed by the caller.
  char **words;
};
// The path and the arguments of a start that gets the memory, which nobody can change any more. False if that does not work, and then the memory is gone.
// The file still has the mark that no other program gets it.
bool tw_prepare_start(struct tw_image_memory *memory, char *const words[], struct tw_image_start *to);
// Gives the memory back, and keeps what has failed and the error of the system.
void tw_image_failed(struct tw_image_memory *memory, const char *what);

// A fixed-size slot in the initialized data of the standalone launcher.
#define TW_LOCATION "Twinkle program image v1:offset"
struct tw_location {
  char mark[32];
  uint64_t offset, size, starts_images, slot;
};
void tw_set_launcher(const void *bytes, size_t size);
const void *tw_program_image(const struct tw_location *location);
int tw_write_program(const char *path, const void *image, size_t size, bool starts_images);
