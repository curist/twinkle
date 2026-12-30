// In a folder of its own, and with a path from the root of the project.
#include "native/things.h"

#include <sys/resource.h>

// The most memory that the program had so far.
long peak_kilobytes(void) {
  struct rusage usage;
  getrusage(RUSAGE_SELF, &usage);
#ifdef __APPLE__
  return usage.ru_maxrss / 1024;
#else
  return usage.ru_maxrss;
#endif
}
