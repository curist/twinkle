// Apart from the header, which the runtime does not let use `errno`: this one needs headers of macOS that do.
#ifdef __APPLE__
#include <malloc/malloc.h>
#endif

void with_memory(void) {
#ifdef __APPLE__
  // The functions that the system calls around `fork`.
  malloc_zone_t *zone = malloc_default_zone();
  zone->introspect->force_lock(zone);
#endif
  for (volatile int i = 0;; i++) {}
}
