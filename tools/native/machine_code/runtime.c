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

// ── By name ───────────────────────────────────────────────────────────────────────────────

#define FUNCTION(name) {#name, (void *)name},
static const struct {
  const char *name;
  void *at;
} functions[] = {
    FUNCTION(new_array_filled) FUNCTION(new_array_from_data) FUNCTION(copy_array)
#include "functions.inc"
};

void *function_of_runtime(const char *name) {
  for (size_t i = 0; i < sizeof functions / sizeof *functions; i++) {
    if (!strcmp(functions[i].name, name)) return functions[i].at;
  }
  return 0;
}
