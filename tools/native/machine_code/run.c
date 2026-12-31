// Runs functions of machine code from memory, for tools/native/machine_code_check.py: run CODE CALLS
//
// CODE has the bytes. Each line of CALLS is a call: where the function begins, the kind of its result, and its arguments, `general:N`
// or `floating:N` with the bits of a float. The output has a line for each: the result, or `trap` and why.
#include <inttypes.h>
#include <libkern/OSCacheControl.h>
#include <pthread.h>
#include <setjmp.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/ucontext.h>

#if !defined(__APPLE__) || !defined(__aarch64__)
#error "only for macOS on arm64"
#endif

struct call {
  int64_t general[8];
  double floating[8];
  void *code;
  int64_t result;
  double float_result;
  // What the registers hold that a function has to give back, before and after.
  uint64_t before[18], after[18];
};

// Calls `code` like a C function, with all registers for arguments set.
void call_code(struct call *);
__asm__(".globl _call_code\n.p2align 2\n_call_code:\n"
        "stp x29, x30, [sp, #-176]!\n mov x29, sp\n"
        "stp x19, x20, [sp, #16]\n stp x21, x22, [sp, #32]\n stp x23, x24, [sp, #48]\n stp x25, x26, [sp, #64]\n"
        "stp x27, x28, [sp, #80]\n stp d8, d9, [sp, #96]\n stp d10, d11, [sp, #112]\n stp d12, d13, [sp, #128]\n"
        "stp d14, d15, [sp, #144]\n str x0, [sp, #160]\n"
        // Known numbers in the registers that have to come back.
        "add x9, x0, #152\n"
        "ldp x19, x20, [x9]\n ldp x21, x22, [x9, #16]\n ldp x23, x24, [x9, #32]\n ldp x25, x26, [x9, #48]\n"
        "ldp x27, x28, [x9, #64]\n ldp d8, d9, [x9, #80]\n ldp d10, d11, [x9, #96]\n ldp d12, d13, [x9, #112]\n"
        "ldp d14, d15, [x9, #128]\n"
        "ldp d0, d1, [x0, #64]\n ldp d2, d3, [x0, #80]\n ldp d4, d5, [x0, #96]\n ldp d6, d7, [x0, #112]\n"
        "ldr x16, [x0, #128]\n"
        "ldp x2, x3, [x0, #16]\n ldp x4, x5, [x0, #32]\n ldp x6, x7, [x0, #48]\n ldp x0, x1, [x0]\n"
        "blr x16\n"
        "ldr x9, [sp, #160]\n str x0, [x9, #136]\n str d0, [x9, #144]\n add x9, x9, #296\n"
        "stp x19, x20, [x9]\n stp x21, x22, [x9, #16]\n stp x23, x24, [x9, #32]\n stp x25, x26, [x9, #48]\n"
        "stp x27, x28, [x9, #64]\n stp d8, d9, [x9, #80]\n stp d10, d11, [x9, #96]\n stp d12, d13, [x9, #112]\n"
        "stp d14, d15, [x9, #128]\n"
        "ldp x19, x20, [sp, #16]\n ldp x21, x22, [sp, #32]\n ldp x23, x24, [sp, #48]\n ldp x25, x26, [sp, #64]\n"
        "ldp x27, x28, [sp, #80]\n ldp d8, d9, [sp, #96]\n ldp d10, d11, [sp, #112]\n ldp d12, d13, [sp, #128]\n"
        "ldp d14, d15, [sp, #144]\n ldp x29, x30, [sp], #176\n ret\n");
_Static_assert(offsetof(struct call, code) == 128 && offsetof(struct call, before) == 152 && offsetof(struct call, after) == 296,
               "call_code has these numbers");

static sigjmp_buf back;

// The numbers are those of `trap_number` in boot/compiler/codegen/native/arm64/select.tw.
static const char *const reasons[] = {
    [1] = "unreachable", [2] = "divide by zero", [3] = "divide result unrepresentable", [4] = "float unrepresentable in integer range",
    [5] = "remainder by zero"};

static void trapped(int signal, siginfo_t *info, void *context) {
  (void)signal, (void)info;
  uint32_t word = *(uint32_t *)((ucontext_t *)context)->uc_mcontext->__ss.__pc;
  siglongjmp(back, (word & 0xffe0001f) == 0xd4200000 ? (int)(word >> 5 & 0xffff) : 0xffff);
}

static void fail(const char *text) {
  fprintf(stderr, "run: %s\n", text);
  exit(2);
}

static char *code_from(const char *path) {
  FILE *f = fopen(path, "rb");
  if (!f) fail("there is no file with the code");
  fseek(f, 0, SEEK_END);
  size_t size = (size_t)ftell(f);
  rewind(f);
  char *p = mmap(0, size, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANON | MAP_JIT, -1, 0);
  if (p == MAP_FAILED) fail("no memory for code");
  // A read into this memory fails, since the kernel does not have the permission of this thread.
  char *bytes = malloc(size);
  if (fread(bytes, 1, size, f) != size) fail("the code cannot be read");
  pthread_jit_write_protect_np(0);
  memcpy(p, bytes, size);
  pthread_jit_write_protect_np(1);
  sys_icache_invalidate(p, size);
  free(bytes);
  fclose(f);
  return p;
}

int main(int count, char **args) {
  if (count != 3) fail("run CODE CALLS");
  char *code = code_from(args[1]);
  FILE *calls = fopen(args[2], "r");
  if (!calls) fail("there is no file with the calls");
  struct sigaction on_trap = {.sa_sigaction = trapped, .sa_flags = SA_SIGINFO};
  sigaction(SIGTRAP, &on_trap, 0);
  sigaction(SIGSEGV, &on_trap, 0);
  sigaction(SIGBUS, &on_trap, 0);
  sigaction(SIGILL, &on_trap, 0);

  char line[1000];
  while (fgets(line, sizeof line, calls)) {
    static struct call c;
    memset(&c, 0, sizeof c);
    c.code = code + strtoull(strtok(line, " \n"), 0, 10);
    const char *kind = strtok(0, " \n");
    int generals = 0, floats = 0;
    for (char *a; (a = strtok(0, " \n"));) {
      int64_t n = strtoll(strchr(a, ':') + 1, 0, 10);
      if (a[0] == 'g')
        c.general[generals++] = n;
      else
        memcpy(&c.floating[floats++], &n, 8);
    }
    // What is not an argument, and the upper half of a small number, can be anything.
    while (generals < 8) c.general[generals++] = 0x5a5a5a5a5a5a5a5a;
    for (int i = 0; i < 18; i++) c.before[i] = 0x1111111111111111 * (uint64_t)(i % 15 + 1) + (uint64_t)i;
    int why = sigsetjmp(back, 1);
    if (why) {
      if (why >= (int)(sizeof reasons / sizeof *reasons))
        printf("ended by a signal\n");
      else
        printf("trap %s\n", reasons[why]);
      continue;
    }
    call_code(&c);
    if (memcmp(c.before, c.after, sizeof c.before))
      printf("a register that the caller needs has changed\n");
    else if (!strcmp(kind, "int64"))
      printf("%" PRId64 "\n", c.result);
    else if (!strcmp(kind, "int32"))
      printf("%" PRId32 "\n", (int32_t)c.result);
    else if (!strcmp(kind, "float64")) {
      int64_t bits;
      memcpy(&bits, &c.float_result, 8);
      // Every NaN is the same, as for `Float.bits`.
      printf("%" PRId64 "\n", c.float_result != c.float_result ? INT64_C(0x7ff8000000000000) : bits);
    } else
      fail("an unknown kind of result");
  }
  return 0;
}
