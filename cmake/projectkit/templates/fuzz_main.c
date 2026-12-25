/* main() of a fuzz test where no fuzzer brings its own (pk_create_test): runs
 * it on the files given, or on those a list (@FILE) names, an empty input and
 * some random ones, the same every time. */
#ifndef _CRT_SECURE_NO_WARNINGS
#  define _CRT_SECURE_NO_WARNINGS
#endif

#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define RANDOM_INPUTS 256u
#define LONGEST 1024u

#ifdef __cplusplus
extern "C" {
#endif
int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size);
#ifdef PK_FUZZ_INITIALIZE
int LLVMFuzzerInitialize(int *argc, char ***argv);
#endif
#ifdef __cplusplus
}
#endif

/* A copy of its own, as long as the input, so a read past the end is one past
 * the end of the memory too */
static void run(const uint8_t *data, size_t size) {
  uint8_t *copy = (uint8_t *)malloc(size ? size : 1u);

  if (!copy) {
    fputs("no memory left\n", stderr);
    exit(1);
  }
  if (size)
    memcpy(copy, data, size);
  (void)LLVMFuzzerTestOneInput(copy, size);
  free(copy);
}

static int run_file(const char *name) {
  FILE *file = fopen(name, "rb");
  uint8_t *data = NULL;
  size_t size = 0, room = 0, got = 0;

  if (!file) {
    fprintf(stderr, "can't read %s\n", name);
    return 1;
  }
  do {
    size += got;
    if (size == room) {
      uint8_t *more = (uint8_t *)realloc(data, room = room ? room * 2u : 4096u);

      if (!more) {
        fputs("no memory left\n", stderr);
        exit(1);
      }
      data = more;
    }
    got = fread(data + size, 1u, room - size, file);
  } while (got);
  fclose(file);

  fprintf(stderr, "%s\n", name);
  run(data, size);
  free(data);
  return 0;
}

static int run_list(const char *name) {
  FILE *file = fopen(name, "r");
  char line[4096];
  int failed = 0;

  if (!file) {
    fprintf(stderr, "can't read %s\n", name);
    return 1;
  }
  while (fgets(line, (int)sizeof line, file)) {
    line[strcspn(line, "\r\n")] = '\0';
    if (line[0])
      failed |= run_file(line);
  }
  fclose(file);
  return failed;
}

static void run_random(void) {
  uint8_t data[LONGEST];
  uint32_t state = 2463534242u;
  unsigned number;

  fputs("an empty input\n", stderr);
  run(data, 0);
  fprintf(stderr, "%u random inputs\n", RANDOM_INPUTS);
  for (number = 1; number <= RANDOM_INPUTS; ++number) {
    /* short ones first, then up to LONGEST; every other one only has text */
    size_t size = number * number * LONGEST / (RANDOM_INPUTS * RANDOM_INPUTS);
    size_t at;

    if (!size)
      size = 1u + number % 16u;
    for (at = 0; at < size; ++at) {
      state ^= state << 13;
      state ^= state >> 17;
      state ^= state << 5;
      data[at] = (uint8_t)(number % 2u ? state >> 24 : 32u + (state >> 24) % 95u);
    }
    run(data, size);
  }
}

int main(int argc, char **argv) {
  int failed = 0, files = 0, index;

#ifdef PK_FUZZ_INITIALIZE
  (void)LLVMFuzzerInitialize(&argc, &argv);
#endif
  for (index = 1; index < argc; ++index) {
    if (argv[index][0] == '@') {
      failed |= run_list(argv[index] + 1);
    } else {
      failed |= run_file(argv[index]);
      ++files;
    }
  }
  if (!files)
    run_random();
  return failed;
}
