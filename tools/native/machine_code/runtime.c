// What machine code calls of the runtime, by name: the functions for arrays, which are here, those of the host, and those that only have a
// version in C. loader.py writes the other two into functions.inc, and the types of the compiler into types.h.
#include "twinkle.h"

#include "types.h"

#include "twinkle_host.h"
#include "twinkle_text.h"

// ── Arrays ────────────────────────────────────────────────────────────────────────────────

// The same as TW_ARRAY_FILLED and the others in twinkle.h, for elements that are only known by their size. boot/compiler/codegen/native/arrays.tw
// calls them. An element comes as 64 bits, a reference as its address, which keeps the object alive like the reference itself.

static tw_ref new_array(int64_t id, int64_t size, int32_t length) {
  if (TW_UNLIKELY(length < 0)) tw_trap("requested new array is too large");
  size_t bytes = sizeof(struct tw_object) + (size_t)length * (size_t)size;
  return tw_allocate((bytes + 7) & ~(size_t)7, TW_HEADER((uint32_t)id, length));
}
static char *elements_of(tw_ref array) { return (char *)array + sizeof(struct tw_object); }

static tw_ref new_array_filled(int64_t id, int64_t size, int64_t element, int32_t length) {
  tw_ref array = new_array(id, size, length);
  char *at = elements_of(array);
  if (!element) memset(at, 0, (size_t)length * (size_t)size);
  else if (size == 1) memset(at, (int)(element & 255), (size_t)length);
  else if (size == 4) for (int32_t i = 0; i < length; i++) ((int32_t *)at)[i] = (int32_t)element;
  else for (int32_t i = 0; i < length; i++) ((int64_t *)at)[i] = element;
  return array;
}

static tw_ref new_array_from_data(int64_t id, int64_t size, int64_t all, const char *data, int32_t from, int32_t length) {
  size_t bytes = (size_t)(uint32_t)length * (size_t)size;
  if (TW_UNLIKELY((uint32_t)from + bytes > (size_t)all)) tw_trap_data();
  tw_ref array = new_array(id, size, length);
  memcpy(elements_of(array), data + (uint32_t)from, bytes);
  return array;
}

static void copy_array(int64_t size, tw_ref to, int32_t at_to, tw_ref from, int32_t at_from, int32_t length) {
  uint64_t i = (uint32_t)at_to, j = (uint32_t)at_from, n = (uint32_t)length;
  if (TW_UNLIKELY(i + n > (uint32_t)TW_LENGTH(to) || j + n > (uint32_t)TW_LENGTH(from))) tw_trap_bounds();
  memmove(elements_of(to) + i * (uint64_t)size, elements_of(from) + j * (uint64_t)size, n * (uint64_t)size);
}

// ── Checks ────────────────────────────────────────────────────────────────────────────────

// `tw_stop_here` for code that believes that a check changes no register. The collector finds the references of the code on the stack then.
void stop_here(void);
__asm__(".globl _stop_here\n.p2align 2\n_stop_here:\n"
        "stp x29, x30, [sp, #-352]!\n mov x29, sp\n"
        "stp x0, x1, [sp, #16]\n stp x2, x3, [sp, #32]\n stp x4, x5, [sp, #48]\n stp x6, x7, [sp, #64]\n"
        "stp x8, x9, [sp, #80]\n stp x10, x11, [sp, #96]\n stp x12, x13, [sp, #112]\n stp x14, x15, [sp, #128]\n"
        "stp x16, x17, [sp, #144]\n"
        "stp d0, d1, [sp, #160]\n stp d2, d3, [sp, #176]\n stp d4, d5, [sp, #192]\n stp d6, d7, [sp, #208]\n"
        "stp d16, d17, [sp, #224]\n stp d18, d19, [sp, #240]\n stp d20, d21, [sp, #256]\n stp d22, d23, [sp, #272]\n"
        "stp d24, d25, [sp, #288]\n stp d26, d27, [sp, #304]\n stp d28, d29, [sp, #320]\n stp d30, d31, [sp, #336]\n"
        "bl _tw_stop_here\n"
        "ldp x0, x1, [sp, #16]\n ldp x2, x3, [sp, #32]\n ldp x4, x5, [sp, #48]\n ldp x6, x7, [sp, #64]\n"
        "ldp x8, x9, [sp, #80]\n ldp x10, x11, [sp, #96]\n ldp x12, x13, [sp, #112]\n ldp x14, x15, [sp, #128]\n"
        "ldp x16, x17, [sp, #144]\n"
        "ldp d0, d1, [sp, #160]\n ldp d2, d3, [sp, #176]\n ldp d4, d5, [sp, #192]\n ldp d6, d7, [sp, #208]\n"
        "ldp d16, d17, [sp, #224]\n ldp d18, d19, [sp, #240]\n ldp d20, d21, [sp, #256]\n ldp d22, d23, [sp, #272]\n"
        "ldp d24, d25, [sp, #288]\n ldp d26, d27, [sp, #304]\n ldp d28, d29, [sp, #320]\n ldp d30, d31, [sp, #336]\n"
        "ldp x29, x30, [sp], #352\n ret\n");

// Each check of a program for tests, see boot/tests/make_whole_program.tw.
static void check_counted(void) { tw_check(); }

// What was left out of a function because it is known has to give the value that is used in its place, see boot/tests/helpers/left_out.tw.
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

// ── By name ───────────────────────────────────────────────────────────────────────────────

#define FUNCTION(name) {#name, (void *)name},
static const struct {
  const char *name;
  void *at;
} functions[] = {
    FUNCTION(new_array_filled) FUNCTION(new_array_from_data) FUNCTION(copy_array) FUNCTION(stop_here) FUNCTION(check_counted)
    FUNCTION(check_known_int32) FUNCTION(check_known_int64) FUNCTION(check_known_float64) FUNCTION(check_known_reference)
#include "functions.inc"
};

void *function_of_runtime(const char *name) {
  for (size_t i = 0; i < sizeof functions / sizeof *functions; i++) {
    if (!strcmp(functions[i].name, name)) return functions[i].at;
  }
  return 0;
}
