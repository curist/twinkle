// Counts how often each block of code runs, for tools/bench/native/machine_code_gap.py. At the end the counters go to the file COUNTED, 8 bytes each.
//
// Compiled alone, it is part of a program that machine_code/counting_clang.py makes. program.c includes it to count in our code: at the
// start of each block it puts a jump to a place that counts, does what the jump has replaced, and goes back. BLOCKS is the file with the
// starts, 4 bytes each.
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

#define MOST_BLOCKS (1 << 21)
uint64_t block_counts[MOST_BLOCKS];

// For tools/bench/native/known_facts.py, whose code has counters of its own, from this address on: room for 1 << 16 blocks of each function. FACTS is a
// file with the number of blocks that each function has, 4 bytes each.
#define FIRST_COUNTER (UINT64_C(1) << 44)
static uint32_t *blocks_of;
static size_t functions_to_count;

// The runtime ends a program with this, and nothing that waits for the end in the usual way runs.
_Noreturn void _exit(int code) {
  const char *path = getenv("COUNTED");
  FILE *f = path ? fopen(path, "wb") : 0;
  if (f && blocks_of) {
    for (size_t i = 0; i < functions_to_count; i++) fwrite((uint64_t *)FIRST_COUNTER + (i << 16), 8, blocks_of[i], f);
    fclose(f);
  } else if (f) {
    fwrite(block_counts, 1, sizeof block_counts, f);
    fclose(f);
  }
  _Exit(code);
}

#ifdef TW_COUNT_BLOCKS
// For the places that count. A jump reaches them from all of the code.
#define ROOM_TO_COUNT ((size_t)96 << 20)

static uint32_t *put_number(uint32_t *out, uint32_t r, uint64_t n) {
  for (uint32_t i = 0; i < 4; i++) *out++ = (i ? 0xf2800000 : 0xd2800000) | i << 21 | (uint32_t)(n >> 16 * i & 0xffff) << 5 | r;
  return out;
}

// `op` is `b` or `bl`.
static uint32_t *put_jump(uint32_t *out, uint32_t op, const char *to) {
  int64_t words = (to - (char *)out) / 4;
  if (words >= 1 << 25 || words < -(1 << 25)) refuse("too much code to count in", "");
  *out++ = op | ((uint32_t)words & 0x3ffffff);
  return out;
}

// Bits of an instruction from `low` on, as a distance with a sign.
static int64_t distance_in(uint32_t word, int low, int bits) { return (int32_t)(word << (32 - low - bits)) >> (32 - bits); }

static void count_blocks(char *code, char *room) {
  const uint32_t b = 0x14000000;
  size_t size;
  if (getenv("FACTS")) {
    blocks_of = (uint32_t *)read_file(getenv("FACTS"), &size);
    functions_to_count = size / 4;
    void *at = mmap((void *)FIRST_COUNTER, functions_to_count << 19, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_FIXED | MAP_NORESERVE, -1, 0);
    if (at == MAP_FAILED) refuse("no room for counters", "");
    return;
  }
  const uint32_t *starts = (uint32_t *)read_file(getenv("BLOCKS"), &size);
  uint32_t *out = (uint32_t *)room;
  if (size / 4 > MOST_BLOCKS) refuse("too many blocks to count", "");
  for (size_t i = 0; i < size / 4; i++) {
    uint32_t *at = (uint32_t *)(code + starts[i]), word = *at;
    char *next = (char *)(at + 1);
    if ((char *)(out + 40) > room + ROOM_TO_COUNT) refuse("too many blocks to count", "");
    put_jump(at, b, (char *)out);
    *out++ = 0xa9b747f0; // stp x16, x17, [sp, #-144]!
    out = put_number(out, 16, (uint64_t)&block_counts[i]);
    *out++ = 0xf9400211; // ldr x17, [x16]
    *out++ = 0x91000631; // add x17, x17, #1
    *out++ = 0xf9000211; // str x17, [x16]
    *out++ = 0xa8c947f0; // ldp x16, x17, [sp], #144
    int64_t to = 0;
    uint32_t distance = 0;
    if ((word & 0x7c000000) == b) { // b and bl
      out = put_jump(out, word & 0xfc000000, (char *)at + 4 * distance_in(word, 0, 26));
      if (word >> 31) out = put_jump(out, b, next);
      continue;
    } else if ((word & 0xff000010) == 0x54000000 || (word & 0x7e000000) == 0x34000000) { // b.cond, cbz and cbnz
      to = distance_in(word, 5, 19), distance = 0x7ffff << 5;
    } else if ((word & 0x7e000000) == 0x36000000) { // tbz and tbnz
      to = distance_in(word, 5, 14), distance = 0x3fff << 5;
    } else if ((word & 0x1f000000) == 0x10000000) { // adr and adrp
      int64_t n = distance_in(word, 5, 19) * 4 + (word >> 29 & 3);
      out = put_number(out, word & 31, word >> 31 ? ((uint64_t)at & ~UINT64_C(4095)) + (uint64_t)n * 4096 : (uint64_t)at + (uint64_t)n);
      out = put_jump(out, b, next);
      continue;
    } else if ((word & 0x3b000000) == 0x18000000) {
      refuse("a block starts with a load from a place in the code", "");
    }
    // With a jump over the next one, if it jumps.
    *out++ = distance ? (word & ~distance) | 2 << 5 : word;
    out = put_jump(out, b, next);
    if (distance) out = put_jump(out, b, (char *)at + 4 * to);
  }
  sys_icache_invalidate(room, ROOM_TO_COUNT);
}
#endif
