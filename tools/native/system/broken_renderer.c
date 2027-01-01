// What happens when showing an error fails as well (twinkle_trace.c, twinkle_stacks.c), for direct_check.py. The program that shows errors
// is made up here and fails in some way. It must be tried once, and then the message of the first error comes without a trace.
//
//     broken_renderer CASE
#include "../twinkle.h"

#include <unistd.h>

const unsigned char *const tw_call_tables[] = {0};
const char tw_positions[] = "";
const size_t tw_positions_size = 0;

static const char *how;
static bool was_tried;

int tw_start_renderer(int argc, char **argv) {
  if (was_tried) {
    static const char message[] = "error: what shows errors is tried again\n";
    if (write(2, message, sizeof message - 1) < 0) {}
    _exit(3);
  }
  was_tried = true;
  if (!strcmp(how, "error")) tw_trap("of the renderer");
  if (!strcmp(how, "end")) tw_die("of the renderer");
  if (!strcmp(how, "stack")) *(volatile char *)(tw_start_of_stack(TW_STATE) - 1) = 0;
  if (!strcmp(how, "memory")) tw_allocate((size_t)2 << 30, 0);
  _exit(4);
}

static void program(void) { tw_trap("the first one"); }

int main(int argc, char **argv) {
  if (argc != 2) return 2;
  how = argv[1];
  tw_main(argc, argv, 0, 0, program, 0);
}
