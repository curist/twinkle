// An error that ends a program, and the calls that led to it. How it works is in docs/design/native-backend.md.
//
// When an error happens, only the addresses are noted that the calls on the stack return to. `tw_trace_calls` follows the
// frames from the one that it gets, on the stack that it gets, so it does not matter which one is in use. What
// is not a function of Twinkle has no entry in the tables, and is left out when the trace is shown.
//
// The text comes from a Twinkle program, boot/native_trace_renderer.tw, so that it is the same as on Wasm, line by line.
// Here is the C of it, with types and objects of its own, and what it asks for. It never frees anything and gets
// fresh memory, so it works when the program that failed has none left. If it fails itself, the message
// comes without a trace.
#define _GNU_SOURCE // for the names of the registers in the context of a signal
#ifdef TW_TRACES
extern const unsigned char *const tw_call_tables[];
#undef TW_TRACES
#undef TW_ONLY
// It would look for the names of types in the program.
#undef TW_DEBUG
#ifndef TW_ALLOC_MALLOC
#define TW_NEVER_FREE
#endif
// What each program defines for the runtime. These here are not used.
#define tw_type_names tw_type_names_of_renderer
#define tw_type_count tw_type_count_of_renderer
#define main __attribute__((unused)) main_of_renderer
#define TW_RENDERER
#include "renderer.c"

extern const char tw_positions[];
extern const size_t tw_positions_size;

static size_t count_tables(void) {
  size_t count = 0;
  while (tw_call_tables[count]) count++;
  return count;
}

static tw_ref host_twinkle_runtime_trace_part(int64_t part) {
  if (part == 0) return tw_new_bytes(tw_report.message, tw_report.length);
  if (part == 2) return tw_new_bytes(tw_positions, tw_positions_size);
  size_t tables = count_tables();
  if (part == 1) {
    size_t words = 1 + tables + tw_report.count;
    uint64_t *all = malloc(words * sizeof *all);
    if (!all) tw_die("the system has no more memory");
    all[0] = tables;
    for (size_t i = 0; i < tables; i++) all[1 + i] = (uint64_t)(uintptr_t)tw_call_tables[i];
    memcpy(all + 1 + tables, tw_report.trace, tw_report.count * sizeof *all);
    return tw_new_bytes(all, words * sizeof *all);
  }
  // A table starts with its size.
  uint32_t size;
  memcpy(&size, tw_call_tables[part - 3], sizeof size);
  return tw_new_bytes(tw_call_tables[part - 3], size);
}

_Noreturn void tw_report_with_trace(void) {
#ifndef TW_ALLOC_MALLOC
  size_t size = (size_t)1 << 30;
  tw_heap.next = tw_reserve(size);
  if (!tw_heap.next) tw_report_plainly();
  tw_heap.limit = tw_heap.next + size;
#endif
  program();
  tw_exit(1);
}
#else
#include "twinkle.h"
_Noreturn void tw_report_with_trace(void) { tw_report_plainly(); }
#endif

#include <sys/ucontext.h>

// ── Noting calls ──────────────────────────────────────────────────────────────────────────

uint64_t tw_trace[TW_TRACE_SIZE];

// Behind the `count` entries that are there, adds what the frames from `frame` on return to. What is no frame on this
// stack ends the list, as the 0 does that a stack starts with. Without any frame there are none.
static size_t add_returns(uint64_t *trace, size_t count, const uint64_t *frame, const char *stack_start,
                          const char *stack_end) {
  const char *least = stack_start;
  while (count < TW_TRACE_SIZE && frame && (const char *)frame >= least && (const char *)(frame + 2) <= stack_end
         && !((uintptr_t)frame & 7)) {
    if (frame[1]) trace[count++] = frame[1];
    least = (const char *)(frame + 2);
    frame = (const uint64_t *)frame[0];
  }
  return count;
}

size_t tw_trace_calls(uint64_t *trace, const void *frame, const char *stack_start, const char *stack_end) {
  trace[0] = 0;
  return add_returns(trace, 1, frame, stack_start, stack_end);
}

// The function there may have been about to make its frame. Whether it has one is for the
// renderer to find out, which has the tables for it. So the address that a function without a frame returns to comes
// first, whether it is one or not.
size_t tw_trace_overflow(uint64_t *trace, const void *signal_context, const char *stack_start, const char *stack_end) {
  const ucontext_t *context = signal_context;
#if defined(__APPLE__) && defined(__aarch64__)
  uint64_t at = context->uc_mcontext->__ss.__pc, frame = context->uc_mcontext->__ss.__fp;
  uint64_t caller = context->uc_mcontext->__ss.__lr;
#elif defined(__APPLE__)
  uint64_t at = context->uc_mcontext->__ss.__rip, frame = context->uc_mcontext->__ss.__rbp;
  uint64_t stack = context->uc_mcontext->__ss.__rsp;
#elif defined(__aarch64__)
  uint64_t at = context->uc_mcontext.pc, frame = context->uc_mcontext.regs[29];
  uint64_t caller = context->uc_mcontext.regs[30];
#else
  uint64_t at = (uint64_t)context->uc_mcontext.gregs[REG_RIP], frame = (uint64_t)context->uc_mcontext.gregs[REG_RBP];
  uint64_t stack = (uint64_t)context->uc_mcontext.gregs[REG_RSP];
#endif
#ifndef __aarch64__
  bool is_there = (const char *)stack >= stack_start && (const char *)stack < stack_end;
  uint64_t caller = is_there ? *(const uint64_t *)stack : 0;
#endif
  trace[0] = at;
  trace[1] = caller;
  return add_returns(trace, 2, (const uint64_t *)frame, stack_start, stack_end);
}

// ── The end ───────────────────────────────────────────────────────────────────────────────

struct tw_report tw_report;
bool tw_program_runs;

_Noreturn void tw_end_with(const char *message, size_t length, const uint64_t *trace, size_t count) {
  // Something is wrong with the trace itself. The first error is the one that matters.
  bool again = tw_report.message;
  if (!again) tw_report = (struct tw_report){message, length, trace, count};
  if (again || !tw_program_runs) tw_report_plainly();
  fflush(stdout);
#ifdef TW_DEBUG_ABORT
  tw_report_plainly();
#endif
  tw_run_on_new_stack(tw_report_with_trace);
}

// This is all that a program without positions prints. The one that runs as Wasm prints the same then, in
// the same colors (`no_debug_fallback` in boot/runtime_trace_renderer.tw).
_Noreturn void tw_report_plainly(void) {
  char *no = getenv("NO_COLOR");
  bool color = !no || !*no;
  fputs(color ? "\033[31;1merror\033[0m: \033[1m" : "error: ", stderr);
  fwrite(tw_report.message, 1, tw_report.length, stderr);
  fputs(color ? "\033[0m\n" : "\n", stderr);
  if (tw_program_runs) fputs("  (no Twinkle stack trace available)\n", stderr);
#ifdef TW_DEBUG_ABORT
  abort();
#endif
  tw_exit(1);
}
