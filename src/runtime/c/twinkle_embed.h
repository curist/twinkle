// The native compiler carries a linked runtime with its own entry point.
// Include it as data, without turning the executable into a huge C literal.
#include "twinkle_start_image.h"

extern const unsigned char begin[] __asm__("tw_launcher_begin"), end[] __asm__("tw_launcher_end");
__asm__(
#ifdef __APPLE__
  ".section __TEXT,__const\n"
#else
  ".pushsection .rodata\n"
#endif
  ".balign 16\ntw_launcher_begin:\n.incbin \"launcher\"\ntw_launcher_end:\n"
#ifdef __APPLE__
  ".text\n"
#else
  ".popsection\n"
#endif
);
__attribute__((constructor)) static void install_launcher(void) {
  tw_set_launcher(begin, (uintptr_t)end - (uintptr_t)begin);
}
