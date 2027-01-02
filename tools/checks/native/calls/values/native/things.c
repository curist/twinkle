#include "things.h"

#include <stdlib.h>
#include <string.h>

struct counter {
  int value;
};

int8_t next_int8(int8_t x) { return (int8_t)(x + 1); }
uint8_t next_uint8(uint8_t x) { return (uint8_t)(x + 1); }
short next_short(short x) { return (short)(x + 1); }
unsigned short next_ushort(unsigned short x) { return (unsigned short)(x + 1); }
int next_int(int x) { return x + 1; }
unsigned next_uint(unsigned x) { return x + 1; }
long next_long(long x) { return x + 1; }
unsigned long next_ulong(unsigned long x) { return x + 1; }
long long next_long_long(long long x) { return x + 1; }
unsigned long long next_ulong_long(unsigned long long x) { return x + 1; }
int64_t next_int64(int64_t x) { return x + 1; }
uint64_t next_uint64(uint64_t x) { return x + 1; }
size_t next_size(size_t x) { return x + 1; }
float half_float(float x) { return x / 2; }
double half(double x) { return x / 2; }
bool not_bool(bool x) { return !x; }
int flag_as_int(int x) { return x * 256; }

size_t length_of(const char *text) { return text ? strlen(text) : 1000; }
size_t unsigned_length_of(const unsigned char *text) { return strlen((const char *)text); }
const char *greeting(void) { return "grüße"; }
const unsigned char *unsigned_greeting(void) { return (const unsigned char *)"unsigned"; }
const char *after_first(const char *text) { return *text ? text + 1 : 0; }
const char *longer(const char *a, const char *b) { return strlen(a) > strlen(b) ? a : b; }
const char *not_utf8(void) { return "a\xff"; }
const char *nothing(void) { return 0; }
char *new_text(const char *text) { return strcpy(malloc(strlen(text) + 1), text); }
void free_text(char *text) { free(text); }

counter *counter_new(int start) {
  counter *c = malloc(sizeof *c);
  c->value = start;
  return c;
}
counter *counter_none(void) { return 0; }
int counter_add(counter *c, int n) { return c->value += n; }
int counter_value(const counter *c) { return c->value; }
void counter_free(counter *c) { free(c); }
bool is_null(const counter *c) { return !c; }
struct named *named_one(void) {
  static struct named one = {41};
  return &one;
}
int named_value(const struct named *n) { return n->value; }

int open_counter(const char *name, counter **out) {
  if (strcmp(name, "good")) return 14;
  *out = counter_new(5);
  return 0;
}
void divide(int a, int b, int *quotient, unsigned *rest) {
  *quotient = a / b;
  *rest = (unsigned)(a % b);
}
int all_out(const char *name, const char **text, double *number, bool *yes) {
  *text = name + 2;
  *number = 2.5;
  *yes = true;
  return -7;
}
void maybe_text(bool some, const char **text) { *text = some ? "some" : 0; }
void last_out(size_t *n, int x) { *n = (size_t)x * 10; }

void sum(const int64_t *numbers, size_t count, int64_t *total) {
  *total = 0;
  for (size_t i = 0; i < count; i++) *total += numbers[i];
}
void fill(void *memory, uint8_t value, size_t count) { memset(memory, value, count); }

_Noreturn void leave(int code) { exit(code); }
void do_nothing(void) {}
