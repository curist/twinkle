// Versions in C of runtime functions that go through the bytes of strings. Each does the same as the
// shared one in src/compiler/codegen/runtime (str.tw, text.tw), and src/compiler/codegen/c/versions.tw
// lists them for the compiler. tools/checks/native/text_check.py compares the two.
//
// Nothing here makes an object. The array of a string can be longer than the string, so only its
// length says where it ends.
#pragma once

TW_KEEP_CALLS_APART

static int32_t tw_text_length(tw_ref s) {
  return TW_FIELD(rt_types__String, tw_nonnull(s), f_len);
}
static const uint8_t *tw_text_bytes(tw_ref s) {
  return (const uint8_t *)TW_OBJECT(rt_types__ArrayByte, TW_FIELD(rt_types__String, s, f_bytes))->at;
}

typedef uint8_t tw_block __attribute__((vector_size(16)));

// The order of two pieces of 8 or 4 bytes. With the first byte as the highest one, a single comparison of numbers
// finds it, without looking for the byte that differs.
static inline int tw_order_8(const uint8_t *a, const uint8_t *b) {
  uint64_t x, y;
  memcpy(&x, a, 8);
  memcpy(&y, b, 8);
  if (x == y) return 0;
  return __builtin_bswap64(x) < __builtin_bswap64(y) ? -1 : 1;
}
static inline int tw_order_4(const uint8_t *a, const uint8_t *b) {
  uint32_t x, y;
  memcpy(&x, a, 4);
  memcpy(&y, b, 4);
  if (x == y) return 0;
  return __builtin_bswap32(x) < __builtin_bswap32(y) ? -1 : 1;
}

// The same as `memcmp`. The one in musl looks at one byte after the other, and strings are compared all the
// time. The last piece can overlap the one before, where both are equal.
static int tw_compare_bytes(const uint8_t *a, const uint8_t *b, size_t length) {
  for (; length >= 16; a += 16, b += 16, length -= 16) {
    tw_block x, y;
    memcpy(&x, a, 16);
    memcpy(&y, b, 16);
    if (__builtin_reduce_or(x ^ y)) {
      int order = tw_order_8(a, b);
      return order ? order : tw_order_8(a + 8, b + 8);
    }
  }
  if (length >= 8) {
    int order = tw_order_8(a, b);
    return order ? order : tw_order_8(a + length - 8, b + length - 8);
  }
  if (length >= 4) {
    int order = tw_order_4(a, b);
    return order ? order : tw_order_4(a + length - 4, b + length - 4);
  }
  for (; length; a++, b++, length--) {
    if (*a != *b) return *a - *b;
  }
  return 0;
}

// Whether two pieces are equal, without which one comes first.
static int tw_same_bytes(const uint8_t *a, const uint8_t *b, size_t length) {
  for (; length >= 16; a += 16, b += 16, length -= 16) {
    tw_block x, y;
    memcpy(&x, a, 16);
    memcpy(&y, b, 16);
    if (__builtin_reduce_or(x ^ y)) return 0;
  }
  if (length >= 8) {
    uint64_t x, y, last_x, last_y;
    memcpy(&x, a, 8);
    memcpy(&y, b, 8);
    memcpy(&last_x, a + length - 8, 8);
    memcpy(&last_y, b + length - 8, 8);
    return ((x ^ y) | (last_x ^ last_y)) == 0;
  }
  if (length >= 4) {
    uint32_t x, y, last_x, last_y;
    memcpy(&x, a, 4);
    memcpy(&y, b, 4);
    memcpy(&last_x, a + length - 4, 4);
    memcpy(&last_y, b + length - 4, 4);
    return ((x ^ y) | (last_x ^ last_y)) == 0;
  }
  for (; length; a++, b++, length--) {
    if (*a != *b) return 0;
  }
  return 1;
}

static int32_t rt_str__eq(tw_ref a, tw_ref b) {
  int32_t length = tw_text_length(a);
  if (length != tw_text_length(b)) return 0;
  return a == b || tw_same_bytes(tw_text_bytes(a), tw_text_bytes(b), (size_t)length);
}

static int32_t rt_str__cmp(tw_ref a, tw_ref b) {
  int32_t length_a = tw_text_length(a), length_b = tw_text_length(b);
  int32_t shorter = length_a < length_b ? length_a : length_b;
  int order = tw_compare_bytes(tw_text_bytes(a), tw_text_bytes(b), (size_t)shorter);
  if (order == 0) order = length_a - length_b;
  return (order > 0) - (order < 0);
}

static int32_t twinkle_text__same_at(tw_ref s, int64_t at, tw_ref part) {
  int32_t last = tw_text_length(s) - tw_text_length(part);
  if (at < 0 || at > last) return 0;
  return tw_same_bytes(tw_text_bytes(s) + at, tw_text_bytes(part), (size_t)tw_text_length(part));
}

// Compares the first and the last byte of `part` with 16 places at once, and looks closer only where
// both agree somewhere. A search that jumps to the next first byte with `memchr` is slow in a text
// that is full of it. Here the places in such a text are looked at one by one, without a call for each.
static int64_t twinkle_text__find(tw_ref s, tw_ref part, int64_t from) {
  int64_t length = tw_text_length(part), last = tw_text_length(s) - length;
  if (from < 0 || from > last) return -1;
  if (length == 0) return from;
  const uint8_t *text = tw_text_bytes(s), *wanted = tw_text_bytes(part);
  if (length == 1) {
    const uint8_t *found = memchr(text + from, wanted[0], (size_t)(last - from + 1));
    return found ? found - text : -1;
  }
  uint8_t first = wanted[0], end = wanted[length - 1];
  const uint8_t *ends = text + length - 1;
  tw_block firsts = (tw_block){0} + first, lasts = (tw_block){0} + end;
  int64_t at = from;
  while (at <= last) {
    int64_t next = last + 1;
    if (next - at >= 16) {
      tw_block a, b;
      memcpy(&a, text + at, 16);
      memcpy(&b, ends + at, 16);
      next = at + 16;
      if (!__builtin_reduce_or((a == firsts) & (b == lasts))) at = next;
    }
    for (; at < next; at++) {
      if (text[at] == first && ends[at] == end &&
          tw_same_bytes(text + at + 1, wanted + 1, (size_t)(length - 2))) return at;
    }
  }
  return -1;
}

TW_KEEP_CALLS_APART_END
