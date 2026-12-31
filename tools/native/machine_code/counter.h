// How many instructions this process has run so far.
#include <libproc.h>
#include <stdint.h>
#include <sys/resource.h>
#include <unistd.h>

static int64_t retired(void) {
  struct rusage_info_v4 u;
  proc_pid_rusage(getpid(), RUSAGE_INFO_V4, (rusage_info_t *)&u);
  return (int64_t)u.ri_instructions;
}
