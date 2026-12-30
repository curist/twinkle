// What the functions around those of C libraries share. boot/compiler/codegen/c/c_calls.tw writes them.
//
// C never gets the address of an object: a text is copied, the address of a `Buffer` is in the linear
// memory, and a pointer from C is in an object of its own, since the collector could take a bare address
// for one of its objects.
//
// The order in each function matters. An error ends the task without a way back, so all checks come before
// the first copy, and the copies are freed before anything that comes back is checked.
#pragma once

#include "twinkle_host.h"

// Around each call in a program with tasks: the thread is outside, so that a long call does not hold up the others.
#define TW_BEGIN_C() tw_outside_begin()
#define TW_END_C() (tw_outside_end(), tw_others_print())
// Behind each call in any other program.
#define TW_AFTER_C() tw_others_print()

// ── Errors ────────────────────────────────────────────────────────────────────────────────

// `function` is the name in Twinkle, `value` that of the parameter or "the result", and `type` what is declared.
_Noreturn __attribute__((cold, noinline)) static void tw_call_failed(const char *problem, const char *function,
                                                                     const char *value, const char *type) {
  char message[1000];
  snprintf(message, sizeof message, "%s: %s %s", function, value, problem);
  tw_trap(message);
}

_Noreturn __attribute__((cold, noinline)) static void tw_does_not_fit(int64_t n, const char *c_type, const char *function,
                                                                      const char *value, const char *type) {
  char problem[200];
  snprintf(problem, sizeof problem, "is %" PRId64 ", which does not fit into %s (%s of C)", n, type, c_type);
  tw_call_failed(problem, function, value, type);
}

_Noreturn __attribute__((cold, noinline)) static void tw_is_null(const char *function, const char *value, const char *type) {
  char problem[400];
  snprintf(problem, sizeof problem, "is null in C. If that can be, declare it as `%s?`", type);
  tw_call_failed(problem, function, value, type);
}

// ── Numbers ───────────────────────────────────────────────────────────────────────────────

static inline float tw_float_for_c(double x, const char *function, const char *value, const char *type) {
  float f = (float)x;
  if (TW_UNLIKELY(__builtin_isinf(f) && !__builtin_isinf(x))) {
    char problem[400];
    snprintf(problem, sizeof problem, "is %g, which does not fit into CFloat (float of C)", x);
    tw_call_failed(problem, function, value, type);
  }
  return f;
}

static inline int64_t tw_signed(int64_t n, const char *function, const char *value, const char *type) { return n; }
static inline int64_t tw_unsigned(uint64_t n, const char *function, const char *value, const char *type) {
  if (TW_UNLIKELY(n > INT64_MAX)) {
    char problem[200];
    snprintf(problem, sizeof problem, "is %" PRIu64 " in C, which does not fit into Int", n);
    tw_call_failed(problem, function, value, type);
  }
  return (int64_t)n;
}
// A number of any size, which the header decides. Clang refuses what is no whole number.
#define TW_INTEGER_FROM_C(n, ...) \
  _Generic((n), unsigned long: tw_unsigned, unsigned long long: tw_unsigned, default: tw_signed)(n, __VA_ARGS__)

static inline int32_t tw_signed_truth(int64_t n) { return n != 0; }
static inline int32_t tw_unsigned_truth(uint64_t n) { return n != 0; }
#define TW_TRUTH_FROM_C(n) \
  _Generic((n), unsigned long: tw_unsigned_truth, unsigned long long: tw_unsigned_truth, default: tw_signed_truth)(n)

// ── Text ──────────────────────────────────────────────────────────────────────────────────

static void tw_check_text(tw_ref s, const char *function, const char *value, const char *type) {
  size_t length = tw_string_length(s);
  if (length && memchr(tw_string_bytes(s), 0, length)) {
    tw_call_failed("has a zero inside, where the text would end for C", function, value, type);
  }
}
// A copy that ends with a zero, or null. Freed after the call.
static char *tw_text_for_c(tw_ref s) { return s ? tw_c_string(s) : 0; }

// A text of the program, or null. If C gave none, `problem` says why.
static tw_ref tw_text_from_c(const char *text, bool nullable, const char **problem) {
  if (!text) {
    if (!nullable) *problem = "is null in C. If that can be, declare it as `String?`";
    return 0;
  }
  size_t length = strlen(text);
  if (length > INT32_MAX) *problem = "is longer than a String can be";
  else if (!tw_is_utf8((const unsigned char *)text, length)) *problem = "is not UTF-8";
  return *problem ? 0 : tw_new_string(text, length);
}

// ── Pointers ──────────────────────────────────────────────────────────────────────────────

static inline void *tw_pointer_for_c(tw_ref r) {
  if (!r) return 0;
#ifdef TW_DEBUG
  tw_check_object(r, TW_POINTER, TW_POINTER);
#endif
  return ((struct tw_pointer *)r)->at;
}

static inline tw_ref tw_pointer_from_c(void *at, bool nullable, const char *function, const char *value, const char *type) {
  if (!at) {
    if (!nullable) tw_is_null(function, value, type);
    return 0;
  }
  struct tw_pointer *p = (struct tw_pointer *)tw_allocate(sizeof(struct tw_pointer), TW_HEADER(TW_POINTER, 0));
  p->at = at;
  return (tw_ref)p;
}
