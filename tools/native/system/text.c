// The functions for strings of twinkle_text.h, for text_check.py: compares each answer with that of a simple loop, for
// strings of all lengths up to a few blocks, a difference at each position, and a search for each part from each place. Ends at
// the first one that differs, and says which it is. Each string is a piece of memory of its own and just as long as it has to
// be, so that the address sanitizer sees every byte outside of it.
#include "../twinkle.h"

// The two types of the program that strings are made of, as the compiler writes them.
enum { ID_rt_types__String = TW_ID(1), LAST_rt_types__String = TW_ID(1), ID_rt_types__ArrayByte = TW_ID(2), LAST_rt_types__ArrayByte = TW_ID(2) };
struct rt_types__String { uint64_t header; tw_ref f_bytes; int32_t f_len; };
struct rt_types__ArrayByte { uint64_t header; uint8_t at[]; };
#define TW_IDS_OF_PROGRAM 3
#define TW_TYPES_OF_PROGRAM(RECORD, ARRAY)                                                        \
  RECORD(ID_rt_types__String, rt_types__String, TW_REFERENCE(rt_types__String, f_bytes))         \
  ARRAY(ID_rt_types__ArrayByte, rt_types__ArrayByte)
#include "../twinkle_types.h"
#include "../twinkle_text.h"

// A block has 16 bytes, so there are up to two and what is left of a third one.
#define MOST 40
#define MOST_OF_PART 20

struct text {
  int length;
  uint8_t at[MOST];
};

static tw_ref new_string(const struct text *t) {
  struct rt_types__ArrayByte *bytes = malloc(sizeof *bytes + (size_t)t->length);
  struct rt_types__String *s = malloc(sizeof *s);
  if (!bytes || !s) abort();
  bytes->header = TW_HEADER(ID_rt_types__ArrayByte, t->length);
  memcpy(bytes->at, t->at, (size_t)t->length);
  *s = (struct rt_types__String){TW_HEADER(ID_rt_types__String, 0), (tw_ref)bytes, t->length};
  return (tw_ref)s;
}
static void free_string(tw_ref s) {
  free(((struct rt_types__String *)s)->f_bytes);
  free(s);
}

// ── Simple loops ──────────────────────────────────────────────────────────────────────────

static int64_t simple_order(const struct text *a, const struct text *b) {
  for (int i = 0;; i++) {
    if (i == a->length || i == b->length) return (a->length > i) - (b->length > i);
    if (a->at[i] != b->at[i]) return a->at[i] < b->at[i] ? -1 : 1;
  }
}
static int64_t simple_same_at(const struct text *s, int64_t at, const struct text *part) {
  if (at < 0 || at > s->length) return 0;
  for (int i = 0; i < part->length; i++) {
    if (at + i == s->length || s->at[at + i] != part->at[i]) return 0;
  }
  return 1;
}
static int64_t simple_find(const struct text *s, const struct text *part, int64_t from) {
  for (int64_t at = from; from >= 0 && at <= s->length; at++) {
    if (simple_same_at(s, at, part)) return at;
  }
  return -1;
}

// ── Comparing ─────────────────────────────────────────────────────────────────────────────

static uint64_t compared;

static void print_text(const struct text *t) {
  fputc('"', stderr);
  for (int i = 0; i < t->length; i++) {
    if (t->at[i] >= 'a' && t->at[i] <= 'z') fputc(t->at[i], stderr);
    else fprintf(stderr, "\\%02x", t->at[i]);
  }
  fputc('"', stderr);
}

static void compare(const char *function, const struct text *a, const struct text *b, const int64_t *place, int64_t got, int64_t wanted) {
  compared++;
  if (got == wanted) return;
  fprintf(stderr, "error: %s(", function);
  print_text(a);
  fputs(", ", stderr);
  print_text(b);
  if (place) fprintf(stderr, ", %" PRId64, *place);
  fprintf(stderr, ") is %" PRId64 ", but a simple loop says %" PRId64 "\n", got, wanted);
  exit(1);
}

static void compare_order(const struct text *a, const struct text *b) {
  tw_ref x = new_string(a), y = new_string(b);
  int64_t order = simple_order(a, b);
  compare("cmp", a, b, 0, rt_str__cmp(x, y), order);
  compare("eq", a, b, 0, rt_str__eq(x, y), order == 0);
  compare("eq", a, a, 0, rt_str__eq(x, x), 1);
  free_string(x);
  free_string(y);
}

// Numbers that only have the same low bits as a place in the string are no place in it.
static void look_for(const struct text *s, const struct text *part) {
  tw_ref x = new_string(s), y = new_string(part);
  for (int64_t at = -2; at <= s->length + 2; at++) {
    compare("same_at", s, part, &at, twinkle_text__same_at(x, at, y), simple_same_at(s, at, part));
    compare("find", s, part, &at, twinkle_text__find(x, y, at), simple_find(s, part, at));
  }
  int64_t far[] = {INT64_MIN, -((int64_t)1 << 32), INT32_MIN, INT32_MAX, (int64_t)1 << 32, INT64_MAX};
  for (int i = 0; i < 6; i++) {
    compare("same_at", s, part, &far[i], twinkle_text__same_at(x, far[i], y), 0);
    compare("find", s, part, &far[i], twinkle_text__find(x, y, far[i]), -1);
  }
  free_string(x);
  free_string(y);
}

static struct text filled(int length, int byte) {
  struct text t = {.length = length};
  memset(t.at, byte, (size_t)length);
  return t;
}

// ── Strings ───────────────────────────────────────────────────────────────────────────────

// Up to the first difference both have `same`. After it, everything says the opposite, so only the first one counts.
static void orders(void) {
  static const int same[] = {0, 'a', 0xE5};
  static const struct { uint8_t less, more; } differences[] = {{0, 1}, {'a', 'b'}, {127, 128}, {0, 255}};
  for (int a = 0; a <= MOST; a++) {
    for (int b = 0; b <= MOST; b++) {
      int shorter = a < b ? a : b;
      for (int k = 0; k < 3; k++) {
        struct text x = filled(a, same[k]), y = filled(b, same[k]);
        compare_order(&x, &y);
        for (int at = 0; at < shorter; at++) {
          for (int d = 0; d < 4; d++) {
            x = filled(a, 0xF0), y = filled(b, 0x0F);
            memset(x.at, same[k], (size_t)at), memset(y.at, same[k], (size_t)at);
            x.at[at] = differences[d].less, y.at[at] = differences[d].more;
            compare_order(&x, &y);
            compare_order(&y, &x);
            // Or both are the same again.
            memset(x.at + at + 1, same[k], (size_t)(a - at - 1)), memset(y.at + at + 1, same[k], (size_t)(b - at - 1));
            compare_order(&x, &y);
          }
        }
      }
    }
  }
}

// A part at each place of a string, or nowhere. What else is in the string looks more or less like the part.
static void searches(void) {
  for (int length = 0; length <= MOST; length++) {
    for (int part_length = 0; part_length <= MOST_OF_PART; part_length++) {
      struct text part = filled(part_length, 'a');
      if (part_length > 2) part.at[part_length / 2] = 'b';
      static const int around[] = {'x', 'a', 'b'};
      for (int k = 0; k < 3; k++) {
        struct text s = filled(length, around[k]);
        look_for(&s, &part);
        for (int at = 0; at <= length - part_length; at++) {
          s = filled(length, around[k]);
          memcpy(s.at + at, part.at, (size_t)part_length);
          look_for(&s, &part);
        }
      }
    }
  }
}

static struct text of_two_letters(int length, int number) {
  struct text t = {.length = length};
  for (int i = 0; i < length; i++) t.at[i] = number >> i & 1 ? 'b' : 'a';
  return t;
}

// All short strings of two letters, and all short parts.
static void short_searches(void) {
  for (int length = 0; length <= 7; length++) {
    for (int number = 0; number < 1 << length; number++) {
      struct text s = of_two_letters(length, number);
      for (int part_length = 0; part_length <= 3; part_length++) {
        for (int other = 0; other < 1 << part_length; other++) {
          struct text part = of_two_letters(part_length, other);
          look_for(&s, &part);
        }
      }
    }
  }
}

int main(void) {
  // For the check of objects, which knows a type only from here. There is no `tw_main`, which would do it.
  tw_program = (struct tw_program){TW_TABLE_OF_NAMES};
  orders();
  short_searches();
  searches();
  printf("%" PRIu64 " answers are the same\n", compared);
}
