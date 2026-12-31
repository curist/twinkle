// See twinkle_files.h.
#include "twinkle_files.h"
#include "twinkle_threads.h"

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

int tw_new_socket(int family, int type, int protocol, int *error) {
  tw_outside_begin();
  tw_lock_new_files();
  int fd = marked(socket(family, type, protocol), error);
  tw_unlock_new_files();
  tw_outside_end();
  return fd;
}

int tw_new_connection(int listener, int *error) {
  tw_outside_begin();
  tw_lock_new_files();
  int fd = marked(accept(listener, 0, 0), error);
  tw_unlock_new_files();
  tw_outside_end();
  return fd;
}

bool tw_new_pipe(int ends[2], int *error) {
  tw_outside_begin();
  tw_lock_new_files();
  bool made = !pipe(ends);
  *error = made ? 0 : tw_errno();
  for (int i = 0; made && i < 2; i++) marked(ends[i], error);
  tw_unlock_new_files();
  tw_outside_end();
  return made;
}

static int without_name(int *error) {
  tw_check_outside();
  const char *folder = getenv("TMPDIR");
  if (!folder || !*folder) folder = "/tmp";
  size_t size = strlen(folder) + 32;
  char *path = malloc(size);
  if (!path) tw_die("the system has no more memory");
  int fd;
  do {
    uint64_t number;
    tw_random_bytes(&number, sizeof number);
    snprintf(path, size, "%s/twinkle-%016" PRIx64, folder, number);
    fd = open(path, O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
    *error = fd < 0 ? tw_errno() : 0;
  } while (*error == EEXIST || *error == EINTR);
  if (fd >= 0) unlink(path);
  free(path);
  return fd;
}
int tw_new_file_without_name(int *error) {
  tw_need_room();
  tw_outside_begin();
  int fd = without_name(error);
  tw_outside_end();
  return fd;
}
