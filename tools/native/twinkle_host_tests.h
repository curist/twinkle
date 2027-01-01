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

// The next test that has ended: its number, the exit code, the report, the numbers of `tests_ran` or "", and what it printed. If it is
// interrupted, only the number. When there are no more, an empty text and the exit code of the program.
static tw_ref host_twinkle_runtime_next_result(void) {
  struct tw_result found;
  char *texts, number[24], code[12], counts[72] = "";
  int end = 0;
  bool is_there = tw_next_result(&found, &texts, &end);
  snprintf(number, sizeof number, "%" PRId64, is_there ? found.test : 0);
  snprintf(code, sizeof code, "%d", is_there ? found.code : end);
  if (is_there && found.has_counts) {
    snprintf(counts, sizeof counts, "%" PRId64 " %" PRId64 " %" PRId64, found.counts[0], found.counts[1], found.counts[2]);
  }
  bool is_whole = is_there && !found.was_interrupted;
  tw_ref r = tw_new_array(is_whole ? 5 : is_there ? 1 : 2);
  tw_put(r, 0, tw_new_text(is_there ? number : ""));
  if (is_whole || !is_there) tw_put(r, 1, tw_new_text(code));
  if (is_whole) {
    tw_put(r, 2, tw_text_of_bytes(texts + found.printed, found.report));
    tw_put(r, 3, tw_new_text(counts));
    tw_put(r, 4, tw_text_of_bytes(texts, found.printed));
  }
  if (is_there) free(texts);
  return r;
}
