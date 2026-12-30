// Prints the limit for memory of the groups that the files below a folder describe, for system_check.py.
#include "../twinkle.h"

int main(int argc, char **argv) {
  if (argc != 2) return 2;
  uint64_t limit = tw_group_limit(argv[1]);
  if (limit == UINT64_MAX) puts("none");
  else printf("%" PRIu64 "\n", limit);
}
