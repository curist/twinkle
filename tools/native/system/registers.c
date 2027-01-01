// Puts a number of its own in each register that a function has to leave as it was, and prints those that
// TW_SAVE_REGISTERS does not write down, for system_check.py. The ones for frames and returns are left out.
#include "../twinkle.h"
#include "../twinkle_processor.h"

#if defined(__aarch64__)
#define EACH(X) X(x19) X(x20) X(x21) X(x22) X(x23) X(x24) X(x25) X(x26) X(x27) X(x28)
#define EACH_FLOAT(X) X(d8) X(d9) X(d10) X(d11) X(d12) X(d13) X(d14) X(d15)
#else
#define EACH(X) X(rbx) X(r12) X(r13) X(r14) X(r15)
#define EACH_FLOAT(X)
#endif
#define FILL(name) register uint64_t name __asm__(#name) = 1000 + __COUNTER__;
#define FILL_FLOAT(name) register double name __asm__(#name) = tw_from_bits(1000 + __COUNTER__);
#define INPUT(name) , "r"(name)
#define INPUT_FLOAT(name) , "w"(name)
#define NAME(name) #name,

int main(void) {
  static const char *const names[] = {EACH(NAME) EACH_FLOAT(NAME)};
  uint64_t saved[TW_SAVED_REGISTERS] = {0};
  EACH(FILL)
  EACH_FLOAT(FILL_FLOAT)
  __asm__ volatile(TW_SAVE_REGISTERS("%0") : : "r"(saved) EACH(INPUT) EACH_FLOAT(INPUT_FLOAT) : "memory");
  for (uint64_t i = 0; i < sizeof names / sizeof *names; i++) {
    bool found = false;
    for (int j = 0; j < TW_SAVED_REGISTERS; j++) found |= saved[j] == 1000 + i;
    if (!found) printf("%s ", names[i]);
  }
  puts("end");
}
