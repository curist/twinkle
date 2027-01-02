// Whether child processes can run code that the loader has put into memory, for code_after_fork.py:
//
//   children ROUNDS
//
// `fork` can give a child the rights that the thread had before (see `tw_close_code`). So the system takes the processor from this thread while the code
// is open, and after that there is nothing to wait for until the fork. Each round is a process that opens and seals the code. Its child, and the child of
// that one, run it. Two other threads run it as well, and allocate. Prints how many rounds ended with which code.
#include "twinkle.h"

#include "agreed.h"
#undef TW_FOR_TESTS

#include "twinkle_machine_code.h"

#include <signal.h>
#include <sys/wait.h>

enum { SIZE = 1 << 20, NUMBER = 42 };

static uint32_t *code;
static void write_code(void) {
  // mov w0, 42; ret
  for (size_t i = 0; i < SIZE / 4; i += 2) code[i] = UINT32_C(0x52800000) | NUMBER << 5, code[i + 1] = UINT32_C(0xd65f03c0);
}

// A function at the start of each page.
static bool runs(void) {
  for (size_t at = 0; at < SIZE / 4; at += TW_PAGE_OF_IMAGE / 4) {
    if (((int (*)(void))(void *)(code + at))() != NUMBER) return false;
  }
  return true;
}

static _Atomic bool is_sealed;
static void *busy(void *nothing) {
  for (;;) {
    void *volatile some = malloc(1 << 16);
    free(some);
    if (is_sealed && !runs()) _exit(3);
  }
  return nothing;
}

// The code with which a child ended, and after 128 the signal.
static int end_of(pid_t child) {
  int status;
  if (child < 0 || waitpid(child, &status, 0) != child) _exit(4);
  return WIFSIGNALED(status) ? 128 + WTERMSIG(status) : WEXITSTATUS(status);
}

static int one_round(void) {
  for (int i = 0; i < 2; i++) {
    pthread_t thread;
    if (pthread_create(&thread, 0, busy, 0)) return 5;
  }
  code = mmap(0, SIZE, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANON | MAP_JIT, -1, 0);
  if (code == MAP_FAILED) return 6;
  // More than once, as in a process that loads several images.
  for (int i = 0; i < 2; i++) {
    tw_open_code();
    write_code();
    usleep(1);
    tw_seal_code(&(struct tw_loaded){.code = (char *)code, .code_size = SIZE});
  }
  is_sealed = true;
  pid_t child = fork();
  if (child) return end_of(child);
  if (!runs()) _exit(7);
  pid_t of_child = fork();
  if (of_child) _exit(end_of(of_child));
  _exit(runs() ? 0 : 7);
}

int main(int count, char **words) {
  int rounds = count > 1 ? atoi(words[1]) : 0, ends[256] = {0};
  for (int i = 0; i < rounds; i++) {
    pid_t child = fork();
    if (!child) _exit(one_round());
    ends[end_of(child)]++;
  }
  for (int i = 0; i < 256; i++) {
    if (ends[i]) printf("%d: %d\n", i, ends[i]);
  }
}
