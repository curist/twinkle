// Shows an error that ends a program with the calls that led to it. How the trace is found is in docs/design/native-backend.md.
//
// The text comes from a Twinkle program, boot/native_trace_renderer.tw, so that it is the same as on Wasm, line by line.
// Here is the C of it, with types and objects of its own, and what it asks for. It never frees anything and gets
// fresh memory, so it works when the program that failed has none left. If it fails itself, the message
// comes without a trace.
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
