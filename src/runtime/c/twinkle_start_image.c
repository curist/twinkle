// Hands a program in memory to a new start of this one, see twinkle_start_image.h. A trial before this work tried the steps.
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
#include "twinkle_sign.h"
#endif

void tw_image_failed(struct tw_image_memory *m, const char *what) {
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
    tw_image_failed(m, "there is no memory for the program");
  } else if (fchmod(file, 0)) {
    // The system gives rights to all, for whoever may look into /proc.
    m->file = file;
    tw_image_failed(m, "the memory for the program keeps its rights");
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
    tw_image_failed(m, "there is no memory for the program");
  } else if (shm_unlink(name)) {
    m->file = file;
    tw_image_failed(m, "the memory for the program keeps its name");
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
  if (ftruncate(m->file, (off_t)m->size)) return tw_image_failed(m, "there is no memory for the program");
  void *at = mmap(0, m->size, PROT_READ | PROT_WRITE, MAP_SHARED, m->file, 0);
  if (at == MAP_FAILED) return tw_image_failed(m, "there is no memory for the program");
  m->at = at;
}

struct tw_image_memory tw_new_image_memory(size_t size) {
  struct tw_image_memory m = {.file = -1, .size = size};
  tw_call(make_outside, &m);
  return m;
}

bool tw_prepare_start(struct tw_image_memory *m, char *const words[], struct tw_image_start *to) {
  size_t count = 0;
  while (words[count]) count++;
  to->words = malloc((count + 2) * sizeof *to->words);
  if (!to->words) return tw_image_failed(m, "there is no memory for the arguments"), false;
  snprintf(to->word, sizeof to->word, TW_IMAGE_WORD "%d)", m->file);
  to->words[0] = words[0], to->words[1] = to->word;
  for (size_t i = 1; i <= count; i++) to->words[i + 1] = words[i];

  munmap(m->at, m->size);
  m->at = 0;
  if (!close_for_changes(m->file)) {
    tw_image_failed(m, "the memory for the program cannot be closed for changes");
  } else if (!own_path(to->path)) {
    tw_image_failed(m, "this program does not know where it is");
  } else {
    return true;
  }
  free(to->words);
  return false;
}

struct start {
  struct tw_image_memory memory;
  char *const *words;
};
static void start_outside(void *c) {
  struct start *s = c;
  struct tw_image_start next;
  if (!tw_prepare_start(&s->memory, s->words, &next)) return;
  // No other thread starts a program while this one can be inherited.
  tw_lock_new_files();
  if (!fcntl(s->memory.file, F_SETFD, 0)) execv(next.path, next.words);
  tw_image_failed(&s->memory, TW_NO_NEW_START);
  tw_unlock_new_files();
  free(next.words);
}

void tw_start_with_image(struct tw_image_memory *memory, char *const words[]) {
  tw_need_room();
  tw_flush_output();
  struct start s = {.memory = *memory, .words = words};
  tw_call(start_outside, &s);
  *memory = s.memory;
}

// A compiler built through C carries the launcher as read-only data. A compiler
// built by the direct backend reuses just its own launcher, never its old image.
static const unsigned char *launcher;
static size_t launcher_size, slot;

void tw_set_launcher(const void *bytes, size_t size) {
  launcher = bytes;
  launcher_size = size;
  for (size_t i = 0; i + sizeof(struct tw_location) <= size; i += 8) {
    if (memcmp(launcher + i, TW_LOCATION, sizeof TW_LOCATION)) continue;
    struct tw_location record;
    memcpy(&record, launcher + i, sizeof record);
    if (record.offset == UINT64_MAX) {
      slot = i;
      break;
    }
  }
}

const void *tw_program_image(const struct tw_location *location) {
  char path[PATH_MAX];
  if (!own_path(path)) return NULL;
  int file = open(path, O_RDONLY | O_CLOEXEC);
  if (file < 0) return NULL;
  struct stat info;
  if (fstat(file, &info) || info.st_size < 0 || location->offset > (uint64_t)info.st_size ||
      location->size > (uint64_t)info.st_size - location->offset || location->offset % 16) {
    close(file);
    return NULL;
  }
  void *at = mmap(NULL, location->offset + location->size, PROT_READ, MAP_PRIVATE, file, 0);
  close(file);
  if (at == MAP_FAILED) return NULL;
  launcher = at;
  launcher_size = location->offset;
  // The patched record in this file also gives its own position.
  slot = location->slot;
  if (!slot || launcher_size < sizeof *location || slot > launcher_size - sizeof *location ||
      memcmp(launcher + slot, location, sizeof *location)) return NULL;
  return launcher + location->offset;
}

static int write_all_bytes(int file, const void *data, size_t size) {
  const char *at = data;
  while (size) {
    ssize_t n = write(file, at, size);
    if (n < 0 && tw_errno() == EINTR) continue;
    if (n <= 0) return n < 0 ? tw_errno() : EIO;
    size -= (size_t)n;
    at += n;
  }
  return 0;
}

struct writing_program {
  const char *path;
  const void *image;
  size_t size;
  bool starts_images;
  int error;
};

static int put_program(int file, struct writing_program *p) {
  size_t start = (launcher_size + 15) & ~(size_t)15;
  struct tw_location location = { TW_LOCATION, start, p->size, p->starts_images, slot };
  int error = write_all_bytes(file, launcher, slot);
  if (!error) error = write_all_bytes(file, &location, sizeof location);
  size_t after = slot + sizeof location;
  if (!error) error = write_all_bytes(file, launcher + after, launcher_size - after);
  if (!error) error = write_all_bytes(file, (char[16]){0}, start - launcher_size);
  if (!error) error = write_all_bytes(file, p->image, p->size);
#ifdef __APPLE__
  if (!error) error = sign_program(file, start + p->size);
#endif
  return error;
}

static void write_outside(void *context) {
  struct writing_program *p = context;
  size_t size = strlen(p->path) + sizeof ".XXXXXXXX";
  char *temporary = malloc(size);
  if (!temporary) { p->error = ENOMEM; return; }
  snprintf(temporary, size, "%s.XXXXXXXX", p->path);
  int file = mkstemp(temporary);
  if (file < 0) p->error = tw_errno();
  else {
    p->error = put_program(file, p);
    if (!p->error && fchmod(file, 0700)) p->error = tw_errno();
    if (close(file) && !p->error) p->error = tw_errno();
    if (!p->error && rename(temporary, p->path)) p->error = tw_errno();
    if (p->error) unlink(temporary);
  }
  free(temporary);
}

int tw_write_program(const char *path, const void *image, size_t size, bool starts_images) {
  if (!slot) return ENOEXEC;
  struct writing_program p = {path, image, size, starts_images, 0};
  tw_call_with(image, write_outside, &p);
  return p.error;
}
