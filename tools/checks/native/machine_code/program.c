// Runs machine code from memory, with the runtime that all programs share:
//
//   program IMAGE CALLS WHICH        makes calls of functions
//   program run IMAGE ARG ...        runs a whole program, which gets the path of its image and what is behind it as arguments
//
// IMAGE has the code and all that the runtime has to know of it, see src/compiler/codegen/native/image.tw. WHICH is the number of one
// call, `all` for those that do not trap, or `tasks` for all of them, each in a task of its own. Each call prints its result on a line, or in a task
// the message of its trap. src/tests/helpers/native_programs.tw writes both files.
// Nothing here belongs to a certain program, so it is compiled once. loader.py does that, and writes agreed.h.
#include "twinkle.h"

#include "agreed.h"

#if !defined(__APPLE__) || !defined(__aarch64__)
#error "only for macOS on arm64"
#endif

_Noreturn static void refuse(const char *text, const char *what) {
  fprintf(stderr, "program: %s%s\n", text, what);
  exit(2);
}

// ── Functions for tests ───────────────────────────────────────────────────────────────────

// Each check of a program for tests, see src/tests/make_whole_program.tw.
static void check_counted(void) { tw_check(); }

// What was left out of a function because it is known has to give the value that is used in its place, see src/tests/helpers/left_out.tw.
static void wrong_value(uint64_t now, uint64_t known) {
  fprintf(stderr, "a value is %" PRIx64 ", and %" PRIx64 " was remembered\n", now, known);
  abort();
}
static void check_known_int64(int64_t now, int64_t known) { if (now != known) wrong_value((uint64_t)now, (uint64_t)known); }
static void check_known_int32(int32_t now, int32_t known) { if (now != known) wrong_value((uint32_t)now, (uint32_t)known); }
static void check_known_reference(tw_ref now, tw_ref known) { if (now != known) wrong_value((uintptr_t)now, (uintptr_t)known); }
static void check_known_float64(double now, double known) {
  uint64_t a, b;
  memcpy(&a, &now, 8), memcpy(&b, &known, 8);
  if (a != b) wrong_value(a, b);
}

#include "twinkle_machine_code.h"

// ── Calls ─────────────────────────────────────────────────────────────────────────────────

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

struct planned {
  struct call call;
  enum { INT32, INT64, FLOAT64 } kind;
  bool traps;
};
static struct planned *calls;
static size_t call_count, most_calls;
static void (*start)(void); // what makes the globals
static const char *which;

static void add_call(char *code, bool traps, const char *kind) {
  if (call_count == most_calls) calls = realloc(calls, (most_calls = 2 * most_calls + 100) * sizeof *calls);
  struct planned *p = &calls[call_count++];
  memset(p, 0, sizeof *p);
  p->call.code = code;
  p->traps = traps;
  p->kind = !strcmp(kind, "int32") ? INT32 : !strcmp(kind, "int64") ? INT64 : FLOAT64;
  int generals = 0, floats = 0;
  for (char *a; (a = strtok(0, " \n"));) {
    int64_t n = strtoll(strchr(a, ':') + 1, 0, 10);
    if (a[0] == 'g') p->call.general[generals++] = n;
    else memcpy(&p->call.floating[floats++], &n, 8);
  }
  // What is not an argument, and the upper half of a small number, can be anything.
  while (generals < 8) p->call.general[generals++] = 0x5a5a5a5a5a5a5a5a;
  for (int i = 0; i < 18; i++) p->call.before[i] = 0x1111111111111111 * (uint64_t)(i % 15 + 1) + (uint64_t)i;
}

static void make_call(struct planned *p) {
  call_code(&p->call);
  char text[100];
  int length;
  if (memcmp(p->call.before, p->call.after, sizeof p->call.before)) {
    length = snprintf(text, sizeof text, "a register that the caller needs has changed");
  } else if (p->kind == INT64) {
    length = snprintf(text, sizeof text, "%" PRId64, p->call.result);
  } else if (p->kind == INT32) {
    length = snprintf(text, sizeof text, "%" PRId32, (int32_t)p->call.result);
  } else {
    // Every NaN is the same, as for `Float.bits`.
    double x = p->call.float_result;
    length = snprintf(text, sizeof text, "%" PRId64, x != x ? INT64_C(0x7ff8000000000000) : tw_bits(x));
  }
  tw_write(stdout, text, (size_t)length, true);
}

// What the function of a task is here: the number of a call.
static tw_ref run_task(tw_ref n) {
  make_call(&calls[tw_i31_get_s(n)]);
  return n;
}

static void run_in_tasks(void) {
  for (size_t i = 0; i < call_count; i++) {
    tw_ref r = tw_task_try_await(tw_task_create(tw_i31((int32_t)i)));
    if (tw_is_value(r)) continue;
    const struct tw_failure *failure = (const struct tw_failure *)r;
    char text[1000];
    int length = snprintf(text, sizeof text, "trap %.*s", (int)failure->length, ((const struct tw_bytes *)failure->message)->at);
    tw_write(stdout, text, (size_t)length, true);
  }
}

static void run(void) {
  start();
  if (!strcmp(which, "tasks")) return run_in_tasks();
  if (strcmp(which, "all")) {
    size_t n = strtoull(which, 0, 10);
    if (n >= call_count) tw_die("there is no such call");
    make_call(&calls[n]);
    return;
  }
  for (size_t i = 0; i < call_count; i++) {
    if (!calls[i].traps) make_call(&calls[i]);
  }
}

// ── Reading ───────────────────────────────────────────────────────────────────────────────

static char *read_file(const char *path, size_t *size) {
  FILE *f = fopen(path, "rb");
  if (!f) refuse("there is no file ", path);
  fseek(f, 0, SEEK_END);
  *size = (size_t)ftell(f);
  rewind(f);
  char *bytes = malloc(*size + 1);
  if (fread(bytes, 1, *size, f) != *size) refuse("cannot read ", path);
  bytes[*size] = 0;
  fclose(f);
  return bytes;
}

#ifdef TW_COUNT_BLOCKS
#include "count_blocks.c"
#else
#define ROOM_TO_COUNT 0
static void count_blocks(char *code, char *room) { (void)code, (void)room; }
#endif

#ifdef TW_PROFILE
// Notes where the program is at each tick of its processor time, and writes that to the file TW_PROFILE at the end: a line for each tick with
// that place and those that it was called from, each in the code or a function of the runtime. For tools/bench/native/machine_code_profile.py.
#include <dlfcn.h>
#include <signal.h>
#include <sys/time.h>
#include <sys/ucontext.h>
#define DEPTH 24
static uintptr_t ticks[1 << 17][DEPTH];
static _Atomic size_t tick_count;
static char *profiled;
static size_t profiled_size;

static void on_tick(int signal, siginfo_t *info, void *context) {
  (void)signal, (void)info;
  size_t n = tick_count++;
  if (n >= sizeof ticks / sizeof *ticks) return;
  ucontext_t *c = context;
  ticks[n][0] = (uintptr_t)c->uc_mcontext->__ss.__pc;
  // Between the start of a function and its frame the first caller is missing.
  uintptr_t *frame = (uintptr_t *)c->uc_mcontext->__ss.__fp;
  for (int i = 1; i < DEPTH && frame && frame[0] > (uintptr_t)frame; i++, frame = (uintptr_t *)frame[0]) ticks[n][i] = frame[1];
}

static void write_profile(void) {
  setitimer(ITIMER_PROF, &(struct itimerval){0}, 0);
  FILE *f = fopen(getenv("TW_PROFILE"), "w");
  for (size_t i = 0; i < tick_count && i < sizeof ticks / sizeof *ticks; i++) {
    for (int j = 0; j < DEPTH && ticks[i][j]; j++) {
      uintptr_t at = ticks[i][j] - (uintptr_t)profiled;
      Dl_info found;
      if (at < profiled_size) fprintf(f, "%zu ", (size_t)at);
      else fprintf(f, "%s ", dladdr((void *)ticks[i][j], &found) && found.dli_sname ? found.dli_sname : "somewhere");
    }
    fprintf(f, "\n");
  }
  fclose(f);
}

// The runtime ends a program with this, and nothing that waits for the end in the usual way runs.
_Noreturn void _exit(int code) {
  if (profiled) write_profile();
  _Exit(code);
}

static void start_profile(char *code, size_t size) {
  if (!getenv("TW_PROFILE")) return;
  profiled = code, profiled_size = size;
  sigaction(SIGPROF, &(struct sigaction){.sa_sigaction = on_tick, .sa_flags = SA_SIGINFO | SA_RESTART | SA_ONSTACK}, 0);
  setitimer(ITIMER_PROF, &(struct itimerval){{0, 1000}, {0, 1000}}, 0);
}
#else
static void start_profile(char *code, size_t size) { (void)code, (void)size; }
#endif

static void read_calls(const char *path, char *code) {
  size_t size;
  char *text = read_file(path, &size);
  for (char *line = text, *next; line && *line; line = next) {
    next = strchr(line, '\n');
    if (next) *next++ = 0;
    char *what = strtok(line, " "), *at = strtok(0, " "), *kind = strtok(0, " ");
    if (!kind) refuse("a call is not complete", "");
    add_call(code + strtoull(at, 0, 10), !strcmp(what, "trap"), kind);
  }
}

int main(int count, char **args) {
  bool whole = count > 2 && !strcmp(args[1], "run");
  if (whole) count--, args++;
  else if (count != 4) refuse("program IMAGE CALLS WHICH, or program run IMAGE ARG ...", "");
  size_t size;
  struct tw_image *image = (struct tw_image *)read_file(args[1], &size);
  const char *problem = tw_problem_of_image(image, size);
  if (problem) tw_refuse_image(problem);
  struct tw_loaded loaded;
  tw_load_image(image, ROOM_TO_COUNT, &loaded);
  free(image);
  count_blocks(loaded.code, loaded.room);
  tw_seal_code(&loaded);
  start_profile(loaded.code, loaded.code_size);
  if (!whole) {
    read_calls(args[2], loaded.code);
    which = args[3];
    start = loaded.program.run;
    loaded.program.run = run;
    loaded.program.run_task = run_task;
  } else {
    count--, args++;
  }
  tw_main(count, args, &loaded.program);
}
