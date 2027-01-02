// How `twk` runs the tests of a native program, see twinkle_tests.h. A part of twinkle_host.h.
#pragma once

// Starts the program at this path with these arguments. The failure, or "".
static tw_ref host_twinkle_runtime_start_tests(tw_ref path, tw_ref arguments) {
  char *program = tw_c_string(path), **words = tw_c_strings(arguments);
  int error = tw_start_tests(program, words);
  tw_ref r = tw_new_text(error ? strerror(error) : "");
  tw_free_strings(words);
  free(program);
  return r;
}

// The same with a new start of this program, which gets the image.
static tw_ref host_twinkle_runtime_start_tests_from_memory(tw_ref image, tw_ref arguments) {
  char **words = tw_c_strings(arguments);
  struct tw_image_memory memory = tw_memory_with(image);
  int error = memory.at ? tw_start_tests_from_memory(&memory, words) : memory.error;
  tw_free_strings(words);
  return error ? tw_problem_of_memory(&memory) : tw_new_text("");
}

// The next test that has ended: its number, and what `run_test` gives on Wasm (docs/internals/host-abi.md). If it was
// interrupted, its number and where it was. When there are no more, an empty text and the exit code of the program.
static tw_ref host_twinkle_runtime_next_result(void) {
  struct tw_result found;
  char *texts, number[24], code[12], counts[72] = "", took[48] = "";
  int end = 0;
  bool is_there = tw_next_result(&found, &texts, &end);
  snprintf(number, sizeof number, "%" PRId64, is_there ? found.test : 0);
  snprintf(code, sizeof code, "%d", is_there ? found.code : end);
  if (is_there && found.has_counts) {
    snprintf(counts, sizeof counts, "%" PRId64 " %" PRId64 " %" PRId64, found.counts[0], found.counts[1], found.counts[2]);
  }
  bool is_whole = is_there && !found.was_interrupted;
  tw_ref r = tw_new_array(is_whole ? 7 : 2);
  tw_put(r, 0, tw_new_text(is_there ? number : ""));
  tw_put(r, 1, is_whole || !is_there ? tw_new_text(code) : tw_text_of_bytes(texts + found.printed, found.report));
  if (is_whole) {
    tw_put(r, 2, tw_text_of_bytes(texts + found.printed, found.report));
    tw_put(r, 3, tw_new_text(counts));
    bool is_program = found.test < 0;
    tw_put(r, 4, tw_text_of_bytes(texts, is_program ? 0 : found.printed));
    tw_put(r, 5, tw_text_of_bytes(texts, is_program ? found.printed : 0));
    // The limit is no time of the test.
    if (!found.was_stopped) snprintf(took, sizeof took, "%" PRId64 " %" PRId64, found.took, found.worked);
    tw_put(r, 6, tw_new_text(took));
  }
  if (is_there) free(texts);
  return r;
}
