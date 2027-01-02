// Where processors differ, and nothing else does: arm64 and x86-64. It is the same on all systems.
//
// What they have in common: a function that calls others has a frame. A register leads to it, where the frame of
// the caller is noted, and next to that the address to return to. All C is compiled that way (build.sh).
#pragma once

#include <stdint.h>
#include <string.h>

// Each stack is in a range of TW_SPAN addresses that starts at a multiple of this size. So the stack pointer tells
// where the range is, and where in it the stack ends: TW_BEHIND bytes before its end.
#define TW_SPAN ((uintptr_t)1 << 30)
#define TW_BEHIND ((uintptr_t)1 << 20)
// Where the memory of the stack in use ends. This is the same as long as a function runs, and the instructions touch
// no memory, so clang does them once and keeps the result. They are written out because
// clang would load these large numbers one by one for each field at such an address.
__attribute__((always_inline)) static inline char *tw_end_of_memory(void) {
  char *last;
#if defined(__aarch64__)
  __asm__("mov %0, sp\n orr %0, %0, %1\n sub %0, %0, %2" : "=r"(last) : "i"(TW_SPAN - 1), "i"(TW_BEHIND));
  return last + 1;
#elif defined(__x86_64__)
  __asm__("movq %%rsp, %0\n orq %1, %0" : "=r"(last) : "i"(TW_SPAN - 1));
  return last + 1 - TW_BEHIND;
#endif
}

// TW_SAVE_REGISTERS(at) writes the registers that a function has to leave as they were to the address in the register `at`, with
// room for TW_SAVED_REGISTERS words. They are the same on all systems, also for a function with TW_RESULTS.
//
// `tw_save_and_call(registers, f)` does that and goes on in `f`, which gets the same address, and where the stack of the caller ends:
// what the caller and everyone before it needs later is in one of the two.
#define TW_SAVED_REGISTERS 20

// `tw_switch(from, to)` goes on with another stack. It puts the same registers on the stack in use and the
// place where it stopped into `*from`. `to` is such a place of another stack, where the call that
// stopped there returns now. All other registers were saved by the caller, as for any function. What rounds
// numbers has registers of its own, which nothing here changes.
//
// `tw_new_place(end, start)` is the place of a stack without calls that ends at `end`: going on there
// calls `start`, which must not return. Some systems want the last 16 bytes of a stack left free. The registers
// take TW_PLACE_SIZE bytes from the place on, so whoever searches the stack from there finds them.
//
// TW_FRAME_OF_PLACE is the frame of the function that stopped there, and TW_RETURN_OF_PLACE where it goes on.
//
// TW_FRAME_OF_REGISTERS is that of the function that saved these with `tw_save_and_call`.
//
// TW_EMPTY_STACK is where the stack pointer has to be when a function starts on such a stack.
#if defined(__aarch64__)
#define TW_SAVE_REGISTERS(at)                                                                  \
  "stp x19, x20, [" at "]\n stp x21, x22, [" at ", #16]\n stp x23, x24, [" at ", #32]\n"        \
  "stp x25, x26, [" at ", #48]\n stp x27, x28, [" at ", #64]\n stp x29, x30, [" at ", #80]\n"   \
  "stp d8, d9, [" at ", #96]\n stp d10, d11, [" at ", #112]\n stp d12, d13, [" at ", #128]\n"   \
  "stp d14, d15, [" at ", #144]\n"
__attribute__((naked, noinline)) static uint64_t tw_save_and_call(uint64_t *registers, uint64_t (*f)(uint64_t *, char *)) {
  __asm__(TW_SAVE_REGISTERS("x0") "mov x2, x1\n mov x1, sp\n br x2\n" : :);
}
#define TW_EMPTY_STACK(end) ((uintptr_t)(end) - 16)
#define TW_PLACE_SIZE 160
#define TW_FRAME_OF_PLACE(place) (((const uint64_t *const *)(place))[10])
#define TW_RETURN_OF_PLACE(place) (((const uint64_t *)(place))[11])
#define TW_FRAME_OF_REGISTERS(registers) ((const uint64_t *)(registers)[10])
__attribute__((naked, noinline)) static void tw_switch(void **from, void *to) {
  __asm__(
      "sub sp, sp, #160\n"
      "stp x19, x20, [sp]\n stp x21, x22, [sp, #16]\n stp x23, x24, [sp, #32]\n"
      "stp x25, x26, [sp, #48]\n stp x27, x28, [sp, #64]\n stp x29, x30, [sp, #80]\n"
      "stp d8, d9, [sp, #96]\n stp d10, d11, [sp, #112]\n stp d12, d13, [sp, #128]\n"
      "stp d14, d15, [sp, #144]\n"
      "mov x9, sp\n str x9, [x0]\n mov sp, x1\n"
      "ldp x19, x20, [sp]\n ldp x21, x22, [sp, #16]\n ldp x23, x24, [sp, #32]\n"
      "ldp x25, x26, [sp, #48]\n ldp x27, x28, [sp, #64]\n ldp x29, x30, [sp, #80]\n"
      "ldp d8, d9, [sp, #96]\n ldp d10, d11, [sp, #112]\n ldp d12, d13, [sp, #128]\n"
      "ldp d14, d15, [sp, #144]\n"
      "add sp, sp, #160\n mov x0, #0\n ret\n");
}
static void *tw_new_place(char *end, void (*start)(void)) {
  uint64_t *registers = (uint64_t *)(TW_EMPTY_STACK(end) - TW_PLACE_SIZE);
  memset(registers, 0, TW_PLACE_SIZE);
  registers[11] = (uint64_t)start; // x30, where a function returns to
  return registers;
}
#elif defined(__x86_64__)
#define TW_SAVE_REGISTERS(at)                                                                  \
  "movq %%rbx, (" at ")\n movq %%rbp, 8(" at ")\n movq %%r12, 16(" at ")\n"                     \
  "movq %%r13, 24(" at ")\n movq %%r14, 32(" at ")\n movq %%r15, 40(" at ")\n"
__attribute__((naked, noinline)) static uint64_t tw_save_and_call(uint64_t *registers, uint64_t (*f)(uint64_t *, char *)) {
  __asm__(TW_SAVE_REGISTERS("%%rdi") "movq %%rsi, %%rax\n leaq 8(%%rsp), %%rsi\n jmp *%%rax\n" : :);
}
// As if a call had just written its return address, which is 0 here.
#define TW_EMPTY_STACK(end) ((uintptr_t)(end) - 24)
#define TW_PLACE_SIZE 56
#define TW_FRAME_OF_PLACE(place) (((const uint64_t *const *)(place))[4])
#define TW_RETURN_OF_PLACE(place) (((const uint64_t *)(place))[6])
#define TW_FRAME_OF_REGISTERS(registers) ((const uint64_t *)(registers)[1])
__attribute__((naked, noinline)) static void tw_switch(void **from, void *to) {
  __asm__(
      "pushq %rbx\n pushq %rbp\n pushq %r12\n pushq %r13\n pushq %r14\n pushq %r15\n"
      "movq %rsp, (%rdi)\n movq %rsi, %rsp\n"
      "popq %r15\n popq %r14\n popq %r13\n popq %r12\n popq %rbp\n popq %rbx\n xorl %eax, %eax\n ret\n");
}
static void *tw_new_place(char *end, void (*start)(void)) {
  uint64_t *registers = (uint64_t *)(TW_EMPTY_STACK(end) - TW_PLACE_SIZE);
  memset(registers, 0, TW_PLACE_SIZE + 8);
  registers[6] = (uint64_t)start;
  return registers;
}
#else
#error "which registers does a function have to save here?"
#endif
