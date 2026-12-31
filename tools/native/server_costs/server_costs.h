// What `server_costs.tw` asks about itself. cost_check.py adds the first two functions to its copy of the runtime.
#include <libproc.h>
#include <stdint.h>
#include <unistd.h>

void tw_ask_to_collect(void);
// The bytes of the objects that this collection left, and 0 before it.
int64_t tw_in_use(void);

static inline int64_t instructions(void) {
  struct rusage_info_v4 used;
  return proc_pid_rusage(getpid(), RUSAGE_INFO_V4, (rusage_info_t *)&used) ? -1 : (int64_t)used.ri_instructions;
}
