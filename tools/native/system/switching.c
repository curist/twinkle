// Several stacks that take turns, for task_check.py. First two, with a number in each register that a function has to leave as it was, which
// all have to be there again after a switch. Then real work: calls of different depth on each, with many numbers in use at every switch.
#include "../twinkle.h"
#include "../twinkle_processor.h"

#include <unistd.h>

#define STACKS 5
#define SIZE ((size_t)1 << 20)
// How deep the calls on this stack are, and how often all of them give up the turn. A stack that has done its work comes back once more.
#define DEPTH(stack) (40 * (stack))
#define ROUNDS 3
#define TURNS (uint64_t)((ROUNDS + 1) * (STACKS + DEPTH(STACKS * (STACKS - 1) / 2)))

// ── Each register ─────────────────────────────────────────────────────────────────────────

// Without those for frames and returns. A wrong one of these ends the program right away.
#if defined(__aarch64__)
#define EACH(X) X(x19) X(x20) X(x21) X(x22) X(x23) X(x24) X(x25) X(x26) X(x27) X(x28)
#define EACH_FLOAT(X) X(d8) X(d9) X(d10) X(d11) X(d12) X(d13) X(d14) X(d15)
#define SWITCH "blr %[f]"
#define FIRST "x0"
#define SECOND "x1"
#define OTHERS "x2", "x3", "x4", "x5", "x6", "x7", "x8", "x10", "x11", "x12", "x13", "x14", "x15", "x16", "x17", "x30" X18, "v0", "v1", "v2", "v3", \
  "v4", "v5", "v6", "v7", "v16", "v17", "v18", "v19", "v20", "v21", "v22", "v23", "v24", "v25", "v26", "v27", "v28", "v29", "v30", "v31"
#define FUNCTION "x9"
// Belongs to the system on macOS, and on Linux to whoever wants it.
#ifdef __APPLE__
#define X18
#else
#define X18 , "x18"
#endif
#else
#define EACH(X) X(rbx) X(r12) X(r13) X(r14) X(r15)
#define EACH_FLOAT(X)
// Clang may use so many bytes behind the end of the stack.
#define SWITCH "subq $128, %%rsp\n callq *%[f]\n addq $128, %%rsp"
#define FIRST "rdi"
#define SECOND "rsi"
#define OTHERS "rcx", "rdx", "r8", "r9", "r10", "r11", "cc", "xmm0", "xmm1", "xmm2", "xmm3", "xmm4", "xmm5", "xmm6", "xmm7", "xmm8", "xmm9", \
  "xmm10", "xmm11", "xmm12", "xmm13", "xmm14", "xmm15"
#define FUNCTION "rax"
#endif
#define FILL(name) register uint64_t name __asm__(#name) = numbers + i++;
#define FILL_FLOAT(name) register double name __asm__(#name) = tw_from_bits((int64_t)(numbers + i++));
#define KEEPS(name) , "+r"(name)
#define KEEPS_FLOAT(name) , "+w"(name)
#define AFTER(name) name,
#define AFTER_FLOAT(name) (uint64_t)tw_bits(name),
#define NAME(name) #name,

static __attribute__((noinline)) void switch_with(uint64_t numbers, void **from, void *to) {
  static const char *const names[] = {EACH(NAME) EACH_FLOAT(NAME)};
  uint64_t i = 0;
  register void **first __asm__(FIRST) = from;
  register void *second __asm__(SECOND) = to;
  register void (*f)(void **, void *) __asm__(FUNCTION) = tw_switch;
  EACH(FILL)
  EACH_FLOAT(FILL_FLOAT)
  __asm__ volatile(SWITCH : "+r"(first), "+r"(second), [f] "+r"(f) EACH(KEEPS) EACH_FLOAT(KEEPS_FLOAT) : : "memory", OTHERS);
  uint64_t after[] = {EACH(AFTER) EACH_FLOAT(AFTER_FLOAT)};
  bool same = true;
  for (uint64_t j = 0; j < sizeof names / sizeof *names; j++) {
    if (after[j] == numbers + j) continue;
    fprintf(stderr, "%s%s", same ? "error: a switch does not keep " : " ", names[j]);
    same = false;
  }
  if (same) return;
  fputc('\n', stderr);
  _exit(1);
}
static void *here, *there;
static void other_numbers(void) {
  for (;;) switch_with(2000, &there, here);
}
static void each_register(void) {
  there = tw_new_place((char *)malloc(SIZE) + SIZE, other_numbers);
  for (int i = 0; i < 3; i++) switch_with(1000, &here, there);
}

// ── Work ──────────────────────────────────────────────────────────────────────────────────

static void *places[STACKS], *back;
static int running, wrong;
static bool done[STACKS];
static uint64_t sums[STACKS], switches, turns;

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
  for (int round = 0; round < ROUNDS; round++) {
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
  sums[me] = work((uint64_t)me + 1, DEPTH(me), true);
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
    // A switch that goes to the wrong place could go on forever.
    if (++turns > TURNS + STACKS) {
      fputs("error: more switches than there is work\n", stderr);
      _exit(1);
    }
    tw_switch(&back, places[running]);
  }
  return more;
}

int main(void) {
  each_register();
  for (int i = 0; i < STACKS; i++) places[i] = tw_new_place((char *)malloc(SIZE) + SIZE, start);
  for (int round = 0; everywhere(round % 90);) round++;
  for (int i = 0; i < STACKS; i++) {
    if (sums[i] != work((uint64_t)i + 1, DEPTH(i), false)) wrong++;
  }
  if (switches != TURNS) wrong++;
  printf("%" PRIu64 " switches, %d wrong\n", switches, wrong);
}
