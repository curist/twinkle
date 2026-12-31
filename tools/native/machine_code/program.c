// Runs machine code from memory, with the runtime that all programs share:
//
//   program CODE PLAN WHICH          makes calls that the plan has
//   program run CODE PLAN ARG ...    runs a whole program, which gets the path of its plan and what is behind it as arguments
//
// CODE has the bytes of all functions, PLAN says what the runtime has to know of them, and which calls to make. WHICH is the number of one
// call, `all` for those that do not trap, or `tasks` for all of them, each in a task of its own. Each call prints its result on a line, or in a task
// the message of its trap. boot/tests/helpers/native_programs.tw writes the plan.
// Nothing here belongs to a certain program, so it is compiled once.
#include "twinkle.h"

#include <libkern/OSCacheControl.h>
#include <pthread.h>
#include <sys/mman.h>

#if !defined(__APPLE__) || !defined(__aarch64__)
#error "only for macOS on arm64"
#endif

// ── The tables ────────────────────────────────────────────────────────────────────────────

// The names in twinkle.h are constants. These reach the variables of tables.c under others.
extern const uint32_t most_types, most_globals, most_call_tables, most_positions;
extern const void *types_variable __asm__("_tw_types");
extern uint32_t type_count_variable __asm__("_tw_type_count");
extern const char *type_name_variables[] __asm__("_tw_type_names");
extern void *global_variables[] __asm__("_tw_globals");
extern uint32_t global_count_variable __asm__("_tw_global_count");
extern const void *call_table_variables[] __asm__("_tw_call_tables");
extern char positions_variable[] __asm__("_tw_positions");
extern size_t positions_size_variable __asm__("_tw_positions_size");

_Noreturn static void refuse(const char *text, const char *what) {
  fprintf(stderr, "program: %s%s\n", text, what);
  exit(2);
}

static struct tw_type *types;
static uint32_t *offsets, offset_count, most_offsets, type_count;

static void add_type(uint32_t id, struct tw_type type, const uint32_t *references, const char *name) {
  if (id >= type_count || types[id].size) refuse("a type has the id of another one, or one that is too large: ", name);
  if (!type.element && type.references) {
    if (offset_count + type.references > most_offsets) refuse("too many references in types", "");
    type.offsets = (uint32_t)((char *)(offsets + offset_count) - (char *)types);
    for (uint32_t i = 0; i < type.references; i++) offsets[offset_count++] = references[i];
  }
  types[id] = type;
  type_name_variables[id] = strdup(name);
}

static void start_types(uint32_t count) {
  if (count > most_types) refuse("too many types", "");
  type_count = count;
  most_offsets = 64 * count + 1000;
  types = calloc(1, count * sizeof *types + most_offsets * sizeof *offsets);
  offsets = (uint32_t *)(types + count);
  type_name_variables[TW_NO_TYPE] = "nothing";
#define ADD_RECORD(id, T, ...)                                                                   \
  {                                                                                              \
    const uint32_t references[] = {__VA_ARGS__};                                                 \
    add_type(id, (struct tw_type){.size = sizeof(struct T), .references = sizeof references / sizeof *references}, references, #T); \
  }
#define ADD_ARRAY(id, T)                                                                         \
  add_type(id, (struct tw_type){.size = sizeof(struct T), .element = sizeof(((struct T *)0)->at[0]), \
                                .references = _Generic(((struct T *)0)->at[0], tw_ref: 1, default: 0)}, 0, #T);
  TW_TYPES_OF_RUNTIME(ADD_RECORD, ADD_ARRAY)
  types_variable = types;
  type_count_variable = type_count;
}

// ── What the code calls ───────────────────────────────────────────────────────────────────

_Noreturn static void trap_unreachable(void) { tw_trap("unreachable"); }
_Noreturn static void trap_division(void) { tw_trap("divide by zero"); }
_Noreturn static void trap_rest(void) { tw_trap("remainder by zero"); }
_Noreturn static void trap_quotient(void) { tw_trap("divide result unrepresentable"); }
_Noreturn static void trap_memory(void) { tw_trap("memory access out of bounds"); }
_Noreturn static void trap_to_int(void) { tw_trap("float unrepresentable in integer range"); }

#define FUNCTION(name) {#name, (void *)name}
static const struct {
  const char *name;
  void *at;
} functions[] = {
    FUNCTION(tw_allocate_slowly), FUNCTION(tw_trap_null), FUNCTION(tw_trap_bounds), FUNCTION(tw_trap_cast),
    FUNCTION(trap_unreachable), FUNCTION(trap_division), FUNCTION(trap_rest), FUNCTION(trap_quotient), FUNCTION(trap_to_int),
    FUNCTION(trap_memory), FUNCTION(tw_memory_grow), {"tw_memory", &tw_memory}, {"tw_memory_size", &tw_memory_size},
};
extern void *function_of_runtime(const char *name); // in runtime.c
static void *function(const char *name) {
  for (size_t i = 0; i < sizeof functions / sizeof *functions; i++) {
    if (!strcmp(functions[i].name, name)) return functions[i].at;
  }
  void *at = function_of_runtime(name);
  if (at) return at;
  refuse("the code calls something that is not here: ", name);
}

// What the compiler believes about the state at the end of a stack: how far a field is behind the last byte of the stack's memory.
#define PLACE(field) {#field, (long)offsetof(struct tw_state, field) - (long)sizeof(struct tw_state) + 1}
static const struct {
  const char *name;
  long at;
} places[] = {PLACE(room.next), PLACE(room.limit), PLACE(asked), PLACE(cells_in_update), PLACE(was_replace), PLACE(dict_order_index), PLACE(dict_removed_index)};
static void check_place(const char *name, long at) {
  for (size_t i = 0; i < sizeof places / sizeof *places; i++) {
    if (!strcmp(places[i].name, name) && places[i].at == at) return;
  }
  refuse("the compiler looks for it somewhere else in the state: ", name);
}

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
static void *start; // what makes the globals, if there are any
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
  if (start) ((void (*)(void))start)();
  if (!which) return;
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

// Code and variables, at the distance that the code knows. Behind them is room to count, on pages of its own.
static char *place(const char *path, size_t data_at, size_t data_size, size_t *size, char **room) {
  char *bytes = read_file(path, size);
  if (*size > data_at) refuse("the variables are inside of the code", "");
  size_t end = (data_at + data_size + 16383) & ~(size_t)16383;
  char *p = mmap(0, end + ROOM_TO_COUNT, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANON | MAP_JIT, -1, 0);
  if (p == MAP_FAILED) refuse("no memory for code", "");
  // Memory for code can only be written by a thread that does not run it, so the variables get ordinary memory.
  if (data_size && mmap(p + data_at, data_size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_FIXED, -1, 0) == MAP_FAILED) {
    refuse("no memory for variables behind the code", "");
  }
  pthread_jit_write_protect_np(0);
  memcpy(p, bytes, *size);
  free(bytes);
  *room = p + end;
  return p;
}

static size_t number(void) {
  char *text = strtok(0, " ");
  if (!text) refuse("a number is missing in the plan", "");
  return strtoull(text, 0, 10);
}

#ifdef TW_PROFILE
// Notes where the program is at each tick of its processor time, and writes that to the file TW_PROFILE at the end: a line for each tick with
// that place and those that it was called from, each in the code or a function of the runtime. For tools/native/machine_code_profile.py.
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

int main(int count, char **args) {
  bool whole = count > 3 && !strcmp(args[1], "run");
  if (whole) count--, args++;
  else if (count != 4) refuse("program CODE PLAN WHICH, or program run CODE PLAN ARG ...", "");
  which = whole ? 0 : args[3];
  size_t plan_size, size = 0;
  uint32_t first_pages = 0, most_pages = 0, call_tables = 0;
  tw_ref (*runs_task)(tw_ref) = whole ? 0 : run_task;
  char *plan = read_file(args[2], &plan_size), *code = 0, *room = 0;
  for (char *line = plan, *next; line && *line; line = next) {
    next = strchr(line, '\n');
    if (next) *next++ = 0;
    char *what = strtok(line, " ");
    if (!what) continue;
    if (!strcmp(what, "first_type")) {
      if (number() != TW_FIRST_OF_PROGRAM) refuse("the runtime has another number of types than the compiler believes", "");
    } else if (!strcmp(what, "state")) {
      const char *name = strtok(0, " ");
      check_place(name, strtol(strtok(0, " "), 0, 10));
    } else if (!strcmp(what, "data")) {
      size_t at = number();
      code = place(args[1], at, number(), &size, &room);
    } else if (!strcmp(what, "types")) {
      start_types((uint32_t)number());
    } else if (!strcmp(what, "type")) {
      // ID SIZE ELEMENT REFERENCES NAME OFFSET...
      uint32_t id = (uint32_t)number(), bytes = (uint32_t)number(), element = (uint32_t)number(), references = (uint32_t)number(), at[1000];
      const char *name = strtok(0, " ");
      if (references > 1000) refuse("too many references in ", name);
      for (uint32_t i = 0; !element && i < references; i++) at[i] = (uint32_t)number();
      add_type(id, (struct tw_type){.size = bytes, .element = element, .references = references}, at, name);
    } else if (!strcmp(what, "root")) {
      if (global_count_variable == most_globals) refuse("too many globals", "");
      global_variables[global_count_variable++] = code + number();
    } else if (!strcmp(what, "c")) {
      void *at = code + number();
      void *f = function(strtok(0, " "));
      memcpy(at, &f, sizeof f);
    } else if (!strcmp(what, "memory")) {
      first_pages = (uint32_t)number();
      most_pages = (uint32_t)number();
    } else if (!strcmp(what, "runs_task")) {
      runs_task = (tw_ref (*)(tw_ref))(void *)(code + number());
    } else if (!strcmp(what, "calls")) {
      if (call_tables == most_call_tables) refuse("too many tables of calls", "");
      call_table_variables[call_tables++] = code + number();
    } else if (!strcmp(what, "positions")) {
      size_t at = number();
      positions_size_variable = number();
      if (positions_size_variable > most_positions) refuse("too many positions", "");
      memcpy(positions_variable, code + at, positions_size_variable);
    } else if (!strcmp(what, "start")) {
      start = code + number();
    } else if (!strcmp(what, "call") || !strcmp(what, "trap")) {
      char *at = code + number();
      add_call(at, !strcmp(what, "trap"), strtok(0, " "));
    } else {
      refuse("a line of the plan means nothing: ", what);
    }
  }
  if (!code || !types) refuse("the plan has no code or no types", "");
  count_blocks(code, room);
  pthread_jit_write_protect_np(1);
  sys_icache_invalidate(code, size);
  start_profile(code, size);
  if (whole) count -= 2, args += 2;
  tw_main(count, args, first_pages, most_pages, run, runs_task);
}
