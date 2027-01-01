// What machine code of our own code generator needs of the runtime, and nobody else. The file that includes this has before it what
// `lines` in boot/compiler/codegen/native/agreed.tw writes: the types that the headers need, and TW_AGREED, a list of all that the code can use.
#pragma once

#include "twinkle_host.h"
#include "twinkle_text.h"

TW_KEEP_CALLS_APART

// ── Arrays ────────────────────────────────────────────────────────────────────────────────

// The same as TW_ARRAY_FILLED and the others in twinkle.h, for elements that are only known by their size. boot/compiler/codegen/native/arrays.tw
// calls them. An element comes as 64 bits, a reference as its address, which keeps the object alive like the reference itself.

static tw_ref allocate_slowly(int64_t size) { return tw_allocate_slowly((size_t)size); }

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

// `data` is the address of `all` bytes of the program.
static tw_ref new_array_from_data(int64_t id, int64_t size, int64_t all, int64_t data, int32_t from, int32_t length) {
  size_t bytes = (size_t)(uint32_t)length * (size_t)size;
  if (TW_UNLIKELY((uint32_t)from + bytes > (size_t)all)) tw_trap_data();
  tw_ref array = new_array(id, size, length);
  memcpy(elements_of(array), (const char *)data + (uint32_t)from, bytes);
  return array;
}

static void copy_array(int64_t size, tw_ref to, int32_t at_to, tw_ref from, int32_t at_from, int32_t length) {
  uint64_t i = (uint32_t)at_to, j = (uint32_t)at_from, n = (uint32_t)length;
  if (TW_UNLIKELY(i + n > (uint32_t)TW_LENGTH(to) || j + n > (uint32_t)TW_LENGTH(from))) tw_trap_bounds();
  memmove(elements_of(to) + i * (uint64_t)size, elements_of(from) + j * (uint64_t)size, n * (uint64_t)size);
}

// ── Traps that are a part of an operation in C ────────────────────────────────────────────

_Noreturn static void trap_unreachable(void) { tw_trap("unreachable"); }
_Noreturn static void trap_division(void) { tw_trap("divide by zero"); }
_Noreturn static void trap_rest(void) { tw_trap("remainder by zero"); }
_Noreturn static void trap_quotient(void) { tw_trap("divide result unrepresentable"); }
_Noreturn static void trap_memory(void) { tw_trap("memory access out of bounds"); }
_Noreturn static void trap_to_int(void) { tw_trap("float unrepresentable in integer range"); }

// ── Checks ────────────────────────────────────────────────────────────────────────────────

// `tw_stop_here` for code that believes that a check changes no register. The collector finds the references of the code on the stack then.
void stop_here(void) __asm__("tw_stop_here_for_code");
__asm__(".p2align 2\ntw_stop_here_for_code:\n"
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

// ── The list ──────────────────────────────────────────────────────────────────────────────

// Clang refuses it here if a function has other types than the code believes, or is called in another way.
#define TW_SAME_FUNCTION(name, convention, result, parameters) \
  _Static_assert(__builtin_types_compatible_p(__typeof__(&name), result (convention *)parameters), "the compiler calls " #name " in another way");
#define TW_SAME_VARIABLE(name) _Static_assert(sizeof name == 8, "the compiler reads 8 bytes of " #name);
// A program that tests the code can have functions of its own behind these.
#ifndef TW_FOR_TESTS
#define TW_FOR_TESTS(FUNCTION, VARIABLE)
#endif
TW_AGREED(TW_SAME_FUNCTION, TW_SAME_VARIABLE)
TW_FOR_TESTS(TW_SAME_FUNCTION, TW_SAME_VARIABLE)

TW_KEEP_CALLS_APART_END
