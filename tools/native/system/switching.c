// Several stacks that take turns, for task_check.py: calls of different depth on each, with so many numbers in use
// at every switch that all registers which a function has to leave as they were hold one. Prints the wrong ones.
#include "../twinkle.h"
#include "../twinkle_processor.h"

#define STACKS 5
#define SIZE ((size_t)1 << 20)

static void *places[STACKS], *back;
static int running, wrong;
static bool done[STACKS];
static uint64_t sums[STACKS], switches;

static __attribute__((noinline)) void turn(bool really) {
  if (!really) return;
  switches++;
  tw_switch(&places[running], back);
}

// The same numbers with and without switches.
static __attribute__((noinline)) uint64_t work(uint64_t seed, int depth, bool really) {
  uint64_t a = seed * 3, b = seed ^ 5, c = seed + 7, d = seed * 11, e = seed ^ 13, f = seed + 17, g = seed * 19, h = seed ^ 23;
  uint64_t i = seed + 29, j = seed * 31, k = seed ^ 37;
  double l = (double)seed, m = l + 0.5, n = l * 1.5, o = l / 3, p = l - 7, q = l * 0.25, r = l + 11, s = l / 7, t = l + 13;
  for (int round = 0; round < 3; round++) {
    turn(really);
    a += b, b ^= c, c += d * 3, d ^= e, e += f, f ^= g * 5, g += h, h ^= i, i += j * 7, j ^= k, k += a;
    l += m, m -= n / 3, n += o, o -= p / 5, p += q, q -= r / 7, r += s, s -= t / 9, t += l / 11;
  }
  uint64_t below = depth ? work(a ^ k, depth - 1, really) : 0;
  turn(really);
  uint64_t bits = 0;
  double all[] = {l, m, n, o, p, q, r, s, t};
  for (int x = 0; x < 9; x++) bits = bits * 31 + (uint64_t)tw_bits(all[x]);
  return below * 31 + (a ^ b) + (c ^ d) + (e ^ f) + (g ^ h) + (i ^ j) + k + bits;
}

static void start(void) {
  int me = running;
  // The system's own functions want the stack to be where they expect it, and use much of it.
  char text[64];
  snprintf(text, sizeof text, "%.3f %d", 1.5 + me, me);
  char expected[64] = "0.500 0";
  expected[0] = (char)('1' + me), expected[6] = (char)('0' + me);
  if (strcmp(text, expected)) wrong++;
  sums[me] = work((uint64_t)me + 1, 40 * me, true);
  done[me] = true;
  tw_switch(&places[me], back);
  __builtin_unreachable();
}

static bool everywhere(int depth) {
  // The loop is at another depth in each round.
  volatile char room[100];
  room[depth] = 1;
  if (depth) return everywhere(depth - 1) & room[depth];
  bool more = false;
  for (running = 0; running < STACKS; running++) {
    if (done[running]) continue;
    more = true;
    tw_switch(&back, places[running]);
  }
  return more;
}

int main(void) {
  for (int i = 0; i < STACKS; i++) places[i] = tw_new_place((char *)malloc(SIZE) + SIZE, start);
  for (int round = 0; everywhere(round % 90);) round++;
  for (int i = 0; i < STACKS; i++) {
    if (sums[i] != work((uint64_t)i + 1, 40 * i, false)) wrong++;
  }
  printf("%" PRIu64 " switches, %d wrong\n", switches, wrong);
}
