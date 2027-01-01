// Gives parts of a range back to the system, and prints what is wrong after that, for system_check.py. Each
// byte has to be 0 in the part and the same as before outside, and no whole page of the part may have
// memory. Reading a byte can get memory for its page, so the memory comes first.
#include "../twinkle.h"
#include <sys/mman.h>
#include <unistd.h>

#define SIZE ((int64_t)1 << 20)

static void give_back(int64_t first, int64_t last) {
  int64_t start = twinkle_raw__reserve(SIZE);
  char *at = (char *)start;
  for (int64_t i = 0; i < SIZE; i++) at[i] = (char)(i % 251 + 1);
  twinkle_raw__give_back(start + first, last - first);

  int64_t page = sysconf(_SC_PAGESIZE), whole = 0;
  for (int64_t p = 0; p < SIZE; p += page) {
    unsigned char in_memory = 0;
    if (mincore(at + p, (size_t)page, (void *)&in_memory)) puts("the system does not say what is in memory");
    if (p < first || p + page > last) continue;
    whole++;
    if (in_memory & 1) {
      printf("%" PRId64 " to %" PRId64 ": there is memory at %" PRId64 "\n", first, last, p);
      break;
    }
  }
  if (last - first >= 2 * page && !whole) puts("no page was looked at");
  for (int64_t i = 0; i < SIZE; i++) {
    if (at[i] != (i >= first && i < last ? 0 : (char)(i % 251 + 1))) {
      printf("%" PRId64 " to %" PRId64 ": wrong byte at %" PRId64 "\n", first, last, i);
      break;
    }
  }
  at[first] = 1;
  if (at[first] != 1) puts("it cannot be used again");
}

int main(void) {
  // Not from the start of the range, so that a mistake cannot reach what lies before it.
  give_back(1 << 16, SIZE);
  // A block of the collector, and a row.
  give_back(1 << 15, 2 << 15);
  give_back(3 << 15, 20 << 15);
  // Parts of pages, whatever their size is.
  give_back(1000, 700000);
  give_back(8, 16);
  give_back(65528, 65544);
  puts("end");
}
