// Where processors differ, and nothing else does: arm64 and x86-64. It is the same on all systems.
#pragma once

// Writes the registers that a function has to leave as they were to the address %0, with room for
// TW_SAVED_REGISTERS words. They are the same on all systems, also for a function with TW_RESULTS.
#define TW_SAVED_REGISTERS 20
#if defined(__aarch64__)
#define TW_SAVE_REGISTERS                                                                      \
  "stp x19, x20, [%0]\n stp x21, x22, [%0, #16]\n stp x23, x24, [%0, #32]\n"                   \
  "stp x25, x26, [%0, #48]\n stp x27, x28, [%0, #64]\n stp x29, x30, [%0, #80]\n"              \
  "stp d8, d9, [%0, #96]\n stp d10, d11, [%0, #112]\n stp d12, d13, [%0, #128]\n"              \
  "stp d14, d15, [%0, #144]\n"
#elif defined(__x86_64__)
#define TW_SAVE_REGISTERS                                                                      \
  "movq %%rbx, (%0)\n movq %%rbp, 8(%0)\n movq %%r12, 16(%0)\n movq %%r13, 24(%0)\n"           \
  "movq %%r14, 32(%0)\n movq %%r15, 40(%0)\n"
#else
#error "which registers does a function have to save here?"
#endif
