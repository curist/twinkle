// Only the standalone runtime has this entry point. Ordinary programs see
// every argument verbatim, even one that resembles the private image protocol.
#include "twinkle.h"
#include "twinkle_start_image.h"

#if TW_RUNS_IMAGES
struct tw_image;
const struct tw_program *tw_load_program(const struct tw_image *, size_t);
void tw_run_image(int, char **);
static volatile struct tw_location program_location = { .mark = TW_LOCATION, .offset = UINT64_MAX };

int main(int argc, char **argv) {
  // Read the patched fields individually. A whole-record copy can let clang
  // propagate the initializer into the branch for the private image protocol.
  struct tw_location location = { TW_LOCATION, program_location.offset, program_location.size,
                                  program_location.starts_images, program_location.slot };
  if (location.starts_images) tw_run_image(argc, argv);
  const void *image = tw_program_image(&location);
  if (!image) {
    fputs("error: cannot read the embedded Twinkle program\n", stderr);
    return 1;
  }
  tw_main(argc, argv, tw_load_program(image, location.size));
}
#else
int main(void) { return 1; }
#endif
