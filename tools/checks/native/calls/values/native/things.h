// A library with every kind of parameter and result, for tools/checks/native/calls_check.py.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct counter counter;
struct named {
  int value;
};

int8_t next_int8(int8_t x);
uint8_t next_uint8(uint8_t x);
short next_short(short x);
unsigned short next_ushort(unsigned short x);
int next_int(int x);
unsigned next_uint(unsigned x);
long next_long(long x);
unsigned long next_ulong(unsigned long x);
long long next_long_long(long long x);
unsigned long long next_ulong_long(unsigned long long x);
int64_t next_int64(int64_t x);
uint64_t next_uint64(uint64_t x);
size_t next_size(size_t x);
float half_float(float x);
double half(double x);
bool not_bool(bool x);
int flag_as_int(int x);

size_t length_of(const char *text);
size_t unsigned_length_of(const unsigned char *text);
const char *greeting(void);
const unsigned char *unsigned_greeting(void);
// Gives the address of its own parameter back, so the result has to be copied before the copy is freed.
const char *after_first(const char *text);
const char *longer(const char *a, const char *b);
const char *not_utf8(void);
const char *nothing(void);
char *new_text(const char *text);
void free_text(char *text);

counter *counter_new(int start);
counter *counter_none(void);
int counter_add(counter *c, int n);
int counter_value(const counter *c);
void counter_free(counter *c);
bool is_null(const counter *c);
struct named *named_one(void);
int named_value(const struct named *n);

int open_counter(const char *name, counter **out);
void divide(int a, int b, int *quotient, unsigned *rest);
int all_out(const char *name, const char **text, double *number, bool *yes);
void maybe_text(bool some, const char **text);
void last_out(size_t *n, int x);

void sum(const int64_t *numbers, size_t count, int64_t *total);
void fill(void *memory, uint8_t value, size_t count);
#define TWICE(x) ((x) * 2)

_Noreturn void leave(int code);
long peak_kilobytes(void);
void do_nothing(void);
