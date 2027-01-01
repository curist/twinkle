// An error that ends a program, and the calls that led to it. How it works is in docs/design/native-backend.md.
//
// When an error happens, only the addresses are noted that the calls on the stack return to. `tw_trace_calls` follows the
// frames from the one that it gets, on the stack that it gets, so it does not matter which one is in use. What
// is not a function of Twinkle has no entry in the tables, and is left out when the trace is shown.
//
// The text comes from a Twinkle program, boot/native_trace_renderer.tw, so that it is the same as on Wasm, line by line.
// `tools/native/build.sh` links the C of it, with types and objects of its own. Here is what it asks for. It never frees anything and gets
// fresh memory, so it works when the program that failed has none left. If it fails itself, the message
// comes without a trace.
#include "twinkle.h"
#include "twinkle_threads.h"
#include "twinkle_tests.h"
#include "twinkle_where.h"

#include <sys/ucontext.h>

// ── Noting calls ──────────────────────────────────────────────────────────────────────────

#define MOST (sizeof((struct tw_trace *)0)->at / sizeof(uint64_t))

// Adds what the frames from `frame` on return to. What is no frame on this stack ends the list, as the 0 does that a stack
// starts with. Without any frame there are none. The bytes of the stack can be somewhere else, `moved` from where they belong.
static void add_returns(struct tw_trace *trace, const uint64_t *frame, const struct tw_state *stack, ptrdiff_t moved) {
  const char *least = tw_start_of_stack(stack);
  while (trace->count < MOST && frame && (const char *)frame >= least && (const char *)(frame + 2) <= (const char *)stack
         && !((uintptr_t)frame & 7)) {
    const uint64_t *now = (const uint64_t *)((const char *)frame + moved);
    if (now[1]) trace->at[trace->count++] = now[1];
    least = (const char *)(frame + 2);
    frame = (const uint64_t *)now[0];
  }
}

void tw_trace_calls(struct tw_trace *trace, const void *frame, const struct tw_state *stack) {
  trace->count = 1;
  trace->at[0] = 0;
  add_returns(trace, frame, stack, 0);
}
void tw_trace_more_calls(struct tw_trace *trace, const void *frame, const struct tw_state *stack, ptrdiff_t moved) { add_returns(trace, frame, stack, moved); }

// It belongs to the returns: in front of them is only where a stack ran out.
void tw_trace_place(struct tw_trace *trace, const char *place, const struct tw_state *stack, ptrdiff_t moved) {
  if (trace->count < MOST) trace->at[trace->count++] = TW_RETURN_OF_PLACE(place + moved);
  add_returns(trace, TW_FRAME_OF_PLACE(place + moved), stack, moved);
}

// The function there may have been about to make its frame. Whether it has one is for the
// renderer to find out, which has the tables for it. So the address that a function without a frame returns to comes
// first, whether it is one or not.
void tw_trace_overflow(struct tw_trace *trace, const void *signal_context, const struct tw_state *stack) {
  const ucontext_t *context = signal_context;
#if defined(__APPLE__) && defined(__aarch64__)
  uint64_t at = context->uc_mcontext->__ss.__pc, frame = context->uc_mcontext->__ss.__fp;
  uint64_t caller = context->uc_mcontext->__ss.__lr;
#elif defined(__APPLE__)
  uint64_t at = context->uc_mcontext->__ss.__rip, frame = context->uc_mcontext->__ss.__rbp;
  uint64_t pointer = context->uc_mcontext->__ss.__rsp;
#elif defined(__aarch64__)
  uint64_t at = context->uc_mcontext.pc, frame = context->uc_mcontext.regs[29];
  uint64_t caller = context->uc_mcontext.regs[30];
#else
  uint64_t at = (uint64_t)context->uc_mcontext.gregs[REG_RIP], frame = (uint64_t)context->uc_mcontext.gregs[REG_RBP];
  uint64_t pointer = (uint64_t)context->uc_mcontext.gregs[REG_RSP];
#endif
#ifndef __aarch64__
  bool is_there = (const char *)pointer >= tw_start_of_stack(stack) && pointer < (uint64_t)stack;
  uint64_t caller = is_there ? *(const uint64_t *)pointer : 0;
#endif
  trace->at[0] = at;
  trace->at[1] = caller;
  trace->count = 2;
  add_returns(trace, (const uint64_t *)frame, stack, 0);
}

// ── The end ───────────────────────────────────────────────────────────────────────────────

struct tw_report tw_report;
bool tw_program_runs;

// Only the top level of the program has such a `try`, and only the first counts, since the `defer`s of a module run before the
// next one starts. Another thread can see it when it ends the program meanwhile.
static struct failed_try {
  struct tw_trace trace;
  size_t length;
  char message[];
} *failed_try;

void tw_try_failed(const char *message, size_t length) {
  struct failed_try *f = malloc(sizeof *f + length);
  if (!f) tw_die("out of memory");
  tw_trace_calls(&f->trace, __builtin_frame_address(0), TW_STATE);
  f->length = length;
  memcpy(f->message, message, length);
  __atomic_store_n(&failed_try, f, __ATOMIC_RELEASE);
}

void tw_end_after_try(void) {
  if (__atomic_load_n(&failed_try, __ATOMIC_ACQUIRE)) tw_end_with("", 0, 0);
}

_Noreturn void tw_end_with(const char *message, size_t length, const struct tw_trace *trace) {
  tw_reaches_outside("an error");
  tw_only_one_ends();
  tw_check_ends();
  // Something is wrong with the trace itself. The first error is the one that matters.
  bool again = tw_report.message;
  const struct failed_try *f = __atomic_load_n(&failed_try, __ATOMIC_ACQUIRE);
  if (f) message = f->message, length = f->length, trace = &f->trace;
  // First, because a program that cannot write its output ends with that error.
  if (!again && tw_program_runs) tw_flush_output();
  if (!again) tw_test_report_begins();
  if (!again) tw_report = (struct tw_report){message, length, trace};
  if (again || !tw_program_runs) tw_report_plainly();
#ifdef TW_DEBUG_ABORT
  tw_report_plainly();
#endif
  tw_run_on_new_stack(tw_report_with_trace);
}

_Noreturn void tw_show_places(const struct tw_places *places, const char *top) {
  static const struct tw_places none = {.note = "The system has no memory for the stacks."};
  static char note[300];
  if (!places) places = &none;
  if (places->note) snprintf(note, sizeof note, "%s", places->note);
  else if (places->left_out) snprintf(note, sizeof note, "And %" PRIu64 " more tasks in other places.", places->left_out);
  tw_report = (struct tw_report){.message = note, .length = strlen(note), .places = places, .top = top};
  tw_report_with_trace();
}

// This is all that a program without positions prints. The one that runs as Wasm prints the same then, in
// the same colors (`no_debug_fallback` in boot/runtime_trace_renderer.tw).
_Noreturn void tw_report_plainly(void) {
  if (tw_report.places) {
    char title[300];
    for (uint32_t i = 0; i < tw_report.places->count; i++) {
      tw_describe_place(&tw_report.places->at[i], tw_report.top, title, sizeof title);
      tw_say("%s\n", title);
    }
    tw_say("%s\n", tw_report.message);
    tw_exit(1);
  }
  char *no = getenv("NO_COLOR");
  bool color = !no || !*no;
  tw_say("%s", color ? "\033[31;1merror\033[0m: \033[1m" : "error: ");
  tw_write_all(2, tw_report.message, tw_report.length);
  tw_say("%s%s", color ? "\033[0m\n" : "\n", tw_program_runs ? "  (no Twinkle stack trace available)\n" : "");
#ifdef TW_DEBUG_ABORT
  abort();
#endif
  tw_exit(1);
}

#ifdef TW_TRACES
int tw_start_renderer(int argc, char **argv);

static size_t tables_of_calls(void) {
  size_t tables = 0;
  while (tw_program.call_tables[tables]) tables++;
  return tables;
}
static const struct tw_trace *trace_of_place(size_t i) { return tw_report.places ? &tw_report.places->at[i].trace : tw_report.trace; }

const void *tw_trace_part(int64_t part, size_t *size) {
  if (part == 0) {
    *size = tw_report.length;
    return tw_report.message;
  }
  if (part == 1) {
    // As numbers of 64 bits: how many tables there are, their addresses, how many places or 0 for an error, and each trace with its length in front.
    const struct tw_places *places = tw_report.places;
    size_t tables = tables_of_calls(), words = 2 + tables, count = places ? places->count : 1;
    for (size_t i = 0; i < count; i++) words += 1 + trace_of_place(i)->count;
    // Not from `malloc`, whose lock can belong to a thread that hangs.
    uint64_t *all = (uint64_t *)tw_reserve(words * sizeof *all), *at = all;
    if (!all) tw_die("the system has no more memory");
    *at++ = tables;
    for (size_t i = 0; i < tables; i++) *at++ = (uint64_t)(uintptr_t)tw_program.call_tables[i];
    *at++ = places ? count : 0;
    for (size_t i = 0; i < count; i++) {
      const struct tw_trace *trace = trace_of_place(i);
      *at++ = trace->count;
      memcpy(at, trace->at, trace->count * sizeof *at);
      at += trace->count;
    }
    *size = words * sizeof *all;
    return all;
  }
  if (part == 2) {
    *size = tw_program.positions_size;
    return tw_program.positions;
  }
  size_t tables = tables_of_calls(), n = (size_t)part - 3;
  if (n >= tables) {
    static char text[300];
    tw_describe_place(&tw_report.places->at[n - tables], tw_report.top, text, sizeof text);
    *size = strlen(text);
    return text;
  }
  // A table starts with its size.
  uint32_t bytes;
  memcpy(&bytes, tw_program.call_tables[part - 3], sizeof bytes);
  *size = bytes;
  return tw_program.call_tables[part - 3];
}

// In place of `tw_main`, which starts a program. The system and the runtime are ready long since, and `tw_program` stays the one that failed.
_Noreturn void tw_run_renderer(int argc, char **argv, const struct tw_program *renderer) {
  renderer->run();
  tw_exit(1);
}

_Noreturn void tw_report_with_trace(void) {
  if (!tw_program.call_tables) tw_report_plainly();
  // Also if the program takes its objects from malloc.
  size_t size = (size_t)1 << 30;
  struct tw_room *room = &TW_STATE->room;
  room->next = tw_reserve(size);
  if (!room->next) tw_report_plainly();
  room->limit = room->next + size;
  tw_start_renderer(0, 0);
  __builtin_unreachable();
}
#else
_Noreturn void tw_report_with_trace(void) { tw_report_plainly(); }
#endif
