// What the loader makes of images that are damaged, for machine_code_image.py:
//
//   damaged_images IMAGE SEED ROUNDS
//
// Each round changes one or two numbers of the head and the tables, or cuts off the end. Either the loader finds a problem, or it can put the image into
// memory, and then everything that the runtime gets is where it says. Nothing runs. Compiled with sanitizers, and each image is in memory of exactly its
// size. At the end it prints which problems it has seen, each once.
#include "twinkle.h"

#include "agreed.h"
#undef TW_FOR_TESTS

#include "twinkle_machine_code.h"

static uint64_t state;
static uint64_t below(uint64_t n) {
  state ^= state << 13, state ^= state >> 7, state ^= state << 17;
  return state % n;
}

_Noreturn static void wrong(const char *what, uint64_t round) {
  fprintf(stderr, "error: round %" PRIu64 ": %s\n", round, what);
  exit(3);
}

static char *read_image(const char *path, size_t *size) {
  FILE *f = fopen(path, "rb");
  if (!f) wrong("there is no image", 0);
  fseek(f, 0, SEEK_END);
  *size = (size_t)ftell(f);
  rewind(f);
  char *bytes = malloc(*size);
  if (fread(bytes, 1, *size, f) != *size) wrong("the image cannot be read", 0);
  fclose(f);
  return bytes;
}

// Every number that can be wrong in a way that matters: near a good one, or near a border.
static uint64_t another(uint64_t n, const uint64_t *words, uint64_t count) {
  switch (below(8)) {
  case 0: return n + 1;
  case 1: return n - 1;
  case 2: return n + 8;
  case 3: return n - 8;
  case 4: return n ^ UINT64_C(1) << below(64);
  case 5: return words[below(count)];
  case 6: return UINT64_MAX - below(16);
  default: return below(40);
  }
}

static volatile uint64_t seen;
static void look(const void *at, size_t size) {
  for (size_t i = 0; i < size; i++) seen += ((const volatile unsigned char *)at)[i];
}

// Reads all that the runtime would.
static void look_at_program(const struct tw_image *image, const struct tw_loaded *loaded) {
  const struct tw_program *p = &loaded->program;
  for (uint32_t id = 0; id < p->type_count; id++) {
    const struct tw_type *t = &p->types[id];
    if (!p->type_names[id]) continue;
    look(p->type_names[id], strlen(p->type_names[id]) + 1);
    if (!t->element) look((const char *)p->types + t->offsets, t->references * sizeof(uint32_t));
  }
  for (uint32_t i = 0; i < p->global_count; i++) {
    if (*p->globals[i]) wrong("a global is not empty", 0);
  }
  if (p->call_tables) {
    for (size_t i = 0; p->call_tables[i]; i++) {
      uint32_t size;
      memcpy(&size, p->call_tables[i], sizeof size);
      look(p->call_tables[i], size);
    }
  }
  look(p->positions, p->positions_size);
  look((const void *)p->run, 4);
  if (p->run_task) look((const void *)p->run_task, 4);
  for (uint64_t i = 0; i < image->runtime_size / 8; i++) {
    if (!((void **)(loaded->code + image->addresses))[i]) wrong("an address is missing", 0);
  }
}

int main(int count, char **args) {
  if (count != 5) return 2;
  left_out = atoi(args[4]);
  size_t size;
  char *good = read_image(args[1], &size);
  const struct tw_image *whole = (const struct tw_image *)good;
  if (tw_problem_of_image(whole, size)) wrong(tw_problem_of_image(whole, size), 0);
  state = strtoull(args[2], 0, 10) * 0x9e3779b97f4a7c15 + 1;
  // The bytes of the code can be anything, except for the sizes of the tables in it.
  uint64_t words = whole->code_at / 8, head = sizeof *whole / 8;
  const uint64_t *calls = TW_PART_OF_IMAGE(whole, uint64_t, calls);
  const char *problems[100];
  size_t problem_count = 0, loaded_count = 0;
  for (uint64_t round = 1, rounds = strtoull(args[3], 0, 10); round <= rounds; round++) {
    size_t length = below(20) ? size : below(size);
    char *copy = malloc(length);
    memcpy(copy, good, length);
    uint64_t *numbers = (uint64_t *)copy;
    for (uint64_t i = 0, changes = 1 + below(2); i < changes && length == size; i++) {
      // Half of them are in the head.
      uint64_t at = below(2) ? below(head) : below(words);
      if (below(20)) {
        numbers[at] = another(numbers[at], (const uint64_t *)good, words);
      } else {
        uint32_t other = (uint32_t)another(0, (const uint64_t *)good, words);
        memcpy(copy + whole->code_at + calls[below(whole->calls_size / 8)], &other, sizeof other);
      }
    }
    const struct tw_image *image = (const struct tw_image *)copy;
    const char *problem = tw_problem_of_image(image, length);
    if (problem) {
      size_t i = 0;
      while (i < problem_count && strcmp(problems[i], problem)) i++;
      if (i == problem_count) problems[problem_count++] = problem;
    } else {
      struct tw_loaded loaded;
      tw_load_image(image, 0, &loaded);
      look_at_program(image, &loaded);
      munmap(loaded.code, (size_t)(loaded.room - loaded.code));
      free((void *)loaded.program.types), free((void *)loaded.program.type_names), free((void *)loaded.program.globals), free(loaded.call_tables), free(loaded.names);
      loaded_count++;
    }
    free(copy);
  }
  for (size_t i = 0; i < problem_count; i++) puts(problems[i]);
  printf("loaded: %s\n", loaded_count ? "some" : "none");
}
