// Starts other programs, see twinkle_process.h.
//
// The system tells the end of a process with a signal, which can come at any time. Its handler only writes to a
// pipe, which twinkle_wait.c looks at together with everything else that it waits for. Only processes
// from here are asked for, each by its number, so those of a C library are left alone.
#include "twinkle.h"
#include "twinkle_process.h"
#include "twinkle_files.h"
#include "twinkle_on_thread.h"

#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <spawn.h>
#include <sys/wait.h>
#include <unistd.h>

// Newer systems have the function without `_np`, and macOS warns of this one. It is the one that all have.
#pragma clang diagnostic ignored "-Wdeprecated-declarations"

extern char **environ;
static int ended[2] = {-1, -1};

static void on_end(int signal) {
  (void)signal;
  int before = errno;
  // The only place that touches `errno` itself: what was interrupted may be about to read it.
  // A full pipe says enough already.
  if (write(ended[1], "", 1) < 0) {}
  errno = before;
}

// For who can make new files (twinkle_files.h).
static int prepare(void) {
  static bool ready;
  if (ready) return 0;
  if (ended[0] < 0 && pipe(ended)) return tw_errno();
  for (int i = 0; i < 2; i++) {
    if (fcntl(ended[i], F_SETFD, FD_CLOEXEC) || fcntl(ended[i], F_SETFL, O_NONBLOCK)) return tw_errno();
  }
  // On the stack for faults, since a task may be at the end of its own. Nothing else notices it.
  struct sigaction action = {.sa_handler = on_end, .sa_flags = SA_RESTART | SA_ONSTACK | SA_NOCLDSTOP};
  if (sigaction(SIGCHLD, &action, 0)) return tw_errno();
  ready = true;
  return 0;
}

int tw_ended_processes(void) { return ended[0]; }

void tw_forget_ended_processes(void) {
  char bytes[64];
  while (read(ended[0], bytes, sizeof bytes) > 0) {}
}

bool tw_process_has_ended(pid_t process, int *status) {
  int found;
  pid_t answer;
  while ((answer = waitpid(process, &found, WNOHANG)) < 0 && tw_errno() == EINTR) {}
  if (!answer) return false;
  if (answer < 0) tw_die("internal: a process that was started is not there");
  *status = WIFSIGNALED(found) ? 128 + WTERMSIG(found) : WEXITSTATUS(found);
  return true;
}

static bool has_name(const char *variable, const char *name) {
  size_t length = strlen(name);
  return !strncmp(variable, name, length) && variable[length] == '=';
}

// Those of this process, without the ones that have another value. The first `*made` were allocated.
static char **variables(char *const env[], size_t *made) {
  size_t own = 0, count = 0;
  while (environ && environ[own]) own++;
  *made = 0;
  while (env[2 * *made]) ++*made;
  char **all = malloc((own + *made + 1) * sizeof *all);
  if (!all) tw_die("the system has no more memory");
  for (; count < *made; count++) {
    const char *name = env[2 * count], *value = env[2 * count + 1];
    size_t size = strlen(name) + strlen(value) + 2;
    all[count] = malloc(size);
    if (!all[count]) tw_die("the system has no more memory");
    snprintf(all[count], size, "%s=%s", name, value);
  }
  for (size_t i = 0; i < own; i++) {
    bool other = false;
    for (size_t j = 0; j < *made; j++) other |= has_name(environ[i], env[2 * j]);
    if (!other) all[count++] = environ[i];
  }
  all[count] = 0;
  return all;
}

struct start {
  const char *path; // Or a name to look for, without `/`.
  // 0 for other programs.
  struct tw_image_memory *image;
  char *const *words;
  const char *folder;
  char *const *env;
  int out, err;
  pid_t process;
  int error;
};
static int start(struct start *s) {
  int error;
  posix_spawn_file_actions_t actions;
  if ((error = posix_spawn_file_actions_init(&actions))) return error;
  // The files themselves close, and only the copies of their numbers stay.
  error = posix_spawn_file_actions_addopen(&actions, 0, "/dev/null", O_RDONLY, 0);
  if (!error) error = posix_spawn_file_actions_adddup2(&actions, s->out, 1);
  if (!error) error = posix_spawn_file_actions_adddup2(&actions, s->err, 2);
  if (!error) error = posix_spawn_file_actions_addchdir_np(&actions, s->folder);
  if (!error) {
    size_t made;
    char **all = variables(s->env, &made);
    tw_lock_new_files();
    error = prepare();
    // Nobody else gets the image, since the lock holds all others that start a program.
    if (!error && s->image && fcntl(s->image->file, F_SETFD, 0)) error = tw_errno();
    if (!error) error = posix_spawnp(&s->process, s->path, &actions, 0, s->words, all);
    if (s->image) fcntl(s->image->file, F_SETFD, FD_CLOEXEC);
    tw_unlock_new_files();
    for (size_t i = 0; i < made; i++) free(all[i]);
    free(all);
  }
  posix_spawn_file_actions_destroy(&actions);
  return error;
}
static void start_outside(void *c) {
  struct start *s = c;
  s->error = start(s);
}

struct becoming {
  const char *path;
  char *const *words;
  int error;
};
static void become(void *c) {
  struct becoming *b = c;
  // No other thread starts a program meanwhile, or has just made a file without a mark.
  tw_lock_new_files();
  execv(b->path, b->words);
  b->error = tw_errno();
  tw_unlock_new_files();
}
// Handlers of signals do not come along, and neither do files, which are all marked. No task runs on a thread that holds
// back signals.
int tw_become_program(const char *path, char *const words[]) {
  tw_need_room();
  tw_flush_output();
  struct becoming b = {.path = path, .words = words};
  tw_call(become, &b);
  return b.error;
}

int tw_start_process(char *const words[], const char *folder, char *const env[], int out, int err, pid_t *process) {
  struct start s = {.path = words[0], .words = words, .folder = folder, .env = env, .out = out, .err = err};
  tw_call(start_outside, &s);
  *process = s.process;
  return s.error;
}

static void start_image_outside(void *c) {
  struct start *s = c;
  struct tw_image_start next;
  if (!tw_prepare_start(s->image, s->words, &next)) return;
  s->path = next.path, s->words = next.words;
  int error = start(s);
  free(next.words);
  tw_set_errno(error);
  if (error) tw_image_failed(s->image, TW_NO_NEW_START);
  else close(s->image->file);
}
int tw_start_process_with_image(struct tw_image_memory *image, char *const words[], int out, int err, pid_t *process) {
  struct start s = {.image = image, .words = words, .folder = ".", .env = (char *const[]){0}, .out = out, .err = err};
  tw_call(start_image_outside, &s);
  *process = s.process;
  return image->error;
}
