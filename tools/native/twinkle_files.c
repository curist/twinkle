// See twinkle_files.h.
#include "twinkle_files.h"
#include "twinkle_on_thread.h"

#include <fcntl.h>
#include <sys/socket.h>
#include <unistd.h>
#undef errno
#pragma GCC poison errno // tw_errno is the way to it

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
#ifdef TW_CHECK_WAITS
bool tw_new_files_are_locked; // for system/waits.c
#define LOCKED(so) (tw_new_files_are_locked = (so))
#else
#define LOCKED(so) ((void)0)
#endif

void tw_lock_new_files(void) {
  tw_check_outside();
  pthread_mutex_lock(&lock);
  LOCKED(true);
}
void tw_unlock_new_files(void) {
  LOCKED(false);
  pthread_mutex_unlock(&lock);
}

// With the lock. Gives the error of the call that made it.
static int marked(int fd, int *error) {
  *error = fd < 0 ? tw_errno() : 0;
  if (fd >= 0) fcntl(fd, F_SETFD, FD_CLOEXEC);
  return fd;
}

struct new_file {
  int family, type, protocol, listener; // what it is made from
  int fd, ends[2], error;
};

static void socket_outside(void *c) {
  struct new_file *f = c;
  tw_lock_new_files();
  f->fd = marked(socket(f->family, f->type, f->protocol), &f->error);
  tw_unlock_new_files();
}
int tw_new_socket(int family, int type, int protocol, int *error) {
  struct new_file f = {.family = family, .type = type, .protocol = protocol};
  tw_call(socket_outside, &f);
  *error = f.error;
  return f.fd;
}

static void accept_outside(void *c) {
  struct new_file *f = c;
  tw_lock_new_files();
  f->fd = marked(accept(f->listener, 0, 0), &f->error);
  tw_unlock_new_files();
}
int tw_new_connection(int listener, int *error) {
  struct new_file f = {.listener = listener};
  tw_call(accept_outside, &f);
  *error = f.error;
  return f.fd;
}

static void pipe_outside(void *c) {
  struct new_file *f = c;
  tw_lock_new_files();
  bool made = !pipe(f->ends);
  f->error = made ? 0 : tw_errno();
  for (int i = 0; made && i < 2; i++) marked(f->ends[i], &f->error);
  tw_unlock_new_files();
}
bool tw_new_pipe(int ends[2], int *error) {
  struct new_file f = {0};
  tw_call(pipe_outside, &f);
  memcpy(ends, f.ends, sizeof f.ends);
  *error = f.error;
  return !f.error;
}

static void without_name(void *c) {
  struct new_file *f = c;
  tw_check_outside();
  const char *folder = getenv("TMPDIR");
  if (!folder || !*folder) folder = "/tmp";
  size_t size = strlen(folder) + 32;
  char *path = malloc(size);
  if (!path) tw_die("the system has no more memory");
  do {
    uint64_t number;
    tw_random_bytes(&number, sizeof number);
    snprintf(path, size, "%s/twinkle-%016" PRIx64, folder, number);
    f->fd = open(path, O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
    f->error = f->fd < 0 ? tw_errno() : 0;
  } while (f->error == EEXIST || f->error == EINTR);
  if (f->fd >= 0) unlink(path);
  free(path);
}
int tw_new_file_without_name(int *error) {
  struct new_file f = {0};
  tw_call(without_name, &f);
  *error = f.error;
  return f.fd;
}
