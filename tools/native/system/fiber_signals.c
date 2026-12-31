// Linked into programs with the thread sanitizer, for parallel_check.py. The runtime calls these in place of the functions of the sanitizer that change a fiber. No
// signal may come during them, see WITHOUT_SIGNALS in twinkle_scheduler.h. Whether one does come is a matter of luck, so this looks whether it could.
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <unistd.h>

#undef __tsan_create_fiber
#undef __tsan_destroy_fiber
#undef __tsan_switch_to_fiber
#include <sanitizer/tsan_interface.h>

static void look(void) {
  sigset_t now;
  pthread_sigmask(SIG_SETMASK, 0, &now);
  if (sigismember(&now, SIGTERM) && sigismember(&now, SIGPROF)) return;
  fputs("error: internal: a signal can come while the sanitizer changes a fiber\n", stderr);
  _exit(70);
}

void *twt_create_fiber(unsigned flags) {
  look();
  return __tsan_create_fiber(flags);
}
void twt_destroy_fiber(void *fiber) {
  look();
  __tsan_destroy_fiber(fiber);
}
// Not noted by the sanitizer, which keeps the calls of each fiber: this one returns on another one.
__attribute__((disable_sanitizer_instrumentation)) void twt_switch_to_fiber(void *fiber, unsigned flags) {
  look();
  __tsan_switch_to_fiber(fiber, flags);
}
