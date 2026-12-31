// Prints the limit for memory of the groups that the files below a folder describe, or the number of processors, for system_check.py.
#define _GNU_SOURCE // for the processors that a process may use
#include "../twinkle.h"
#include "../twinkle_processors.h"

int main(int argc, char **argv) {
  if (argc != 3) return 2;
  if (!strcmp(argv[2], "processors")) {
    printf("%u\n", tw_usable_processors(argv[1]));
    return 0;
  }
  uint64_t limit = tw_group_limit(argv[1]);
  if (limit == UINT64_MAX) puts("none");
  else printf("%" PRIu64 "\n", limit);
}
