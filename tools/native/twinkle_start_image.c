// Hands a program in memory to a new start of this one, see twinkle_start_image.h. tools/native/trials/image_in_memory.c has tried the steps.
#include "twinkle.h"
#include "twinkle_start_image.h"
#include "twinkle_files.h"
#include "twinkle_on_thread.h"

#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#ifdef __APPLE__
#include <mach-o/dyld.h>
#endif

static void failed(struct tw_image_memory *m, const char *what) {
  m->error = tw_errno(), m->failed = what;
  if (m->at) munmap(m->at, m->size);
  if (m->file >= 0) close(m->file);
  m->at = 0, m->file = -1;
}

// Both are made with the mark that no other program gets them.
#ifdef __linux__
static int new_file(struct tw_image_memory *m) {
  int file = memfd_create("twinkle", MFD_CLOEXEC | MFD_ALLOW_SEALING);
  if (file < 0) {
    failed(m, "there is no memory for the program");
  } else if (fchmod(file, 0)) {
    // The system gives rights to all, for whoever may look into /proc.
    m->file = file;
    failed(m, "the memory for the program keeps its rights");
    return -1;
  }
  return file;
}
// From here on nobody can write to it, or change its size.
static bool close_for_changes(int file) { return !fcntl(file, F_ADD_SEALS, F_SEAL_WRITE | F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_SEAL); }
static bool own_path(char path[PATH_MAX]) { return strcpy(path, "/proc/self/exe"); }
#else
static int new_file(struct tw_image_memory *m) {
  // It has a name for a moment, and nobody has the right to open it.
  char name[32];
  int file;
  do {
    snprintf(name, sizeof name, "/twinkle-%08x", arc4random());
    file = shm_open(name, O_RDWR | O_CREAT | O_EXCL, 0);
  } while (file < 0 && tw_errno() == EEXIST);
  if (file < 0) {
    failed(m, "there is no memory for the program");
  } else if (shm_unlink(name)) {
    m->file = file;
    failed(m, "the memory for the program keeps its name");
    return -1;
  }
  return file;
}
static bool close_for_changes(int file) { return (void)file, true; }
static bool own_path(char path[PATH_MAX]) {
  uint32_t size = PATH_MAX;
  return !_NSGetExecutablePath(path, &size);
}
#endif

static void make_outside(void *c) {
  struct tw_image_memory *m = c;
  m->file = new_file(m);
  if (m->file < 0) return;
  if (ftruncate(m->file, (off_t)m->size)) return failed(m, "there is no memory for the program");
  void *at = mmap(0, m->size, PROT_READ | PROT_WRITE, MAP_SHARED, m->file, 0);
  if (at == MAP_FAILED) return failed(m, "there is no memory for the program");
  m->at = at;
}

struct tw_image_memory tw_new_image_memory(size_t size) {
  struct tw_image_memory m = {.file = -1, .size = size};
  tw_call(make_outside, &m);
  return m;
}

struct start {
  struct tw_image_memory memory;
  char *const *words;
};
static void start_outside(void *c) {
  struct start *s = c;
  struct tw_image_memory *m = &s->memory;
  size_t count = 0;
  while (s->words[count]) count++;
  char path[PATH_MAX], word[sizeof TW_IMAGE_WORD + 12];
  const char **words = malloc((count + 2) * sizeof *words);
  if (!words) return failed(m, "there is no memory for the arguments");
  snprintf(word, sizeof word, TW_IMAGE_WORD "%d)", m->file);
  words[0] = s->words[0], words[1] = word;
  for (size_t i = 1; i <= count; i++) words[i + 1] = s->words[i];

  munmap(m->at, m->size);
  m->at = 0;
  if (!close_for_changes(m->file)) {
    failed(m, "the memory for the program cannot be closed for changes");
  } else if (!own_path(path)) {
    failed(m, "this program does not know where it is");
  } else {
    // No other thread starts a program while this one can be inherited.
    tw_lock_new_files();
    if (!fcntl(m->file, F_SETFD, 0)) execv(path, (char *const *)words);
    failed(m, "this program does not start again");
    tw_unlock_new_files();
  }
  free(words);
}

void tw_start_with_image(struct tw_image_memory *memory, char *const words[]) {
  tw_need_room();
  tw_flush_output();
  struct start s = {.memory = *memory, .words = words};
  tw_call(start_outside, &s);
  *memory = s.memory;
}
