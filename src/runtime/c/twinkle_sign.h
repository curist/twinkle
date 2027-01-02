// Apple silicon requires an ad hoc signature even for a local executable.
// Replace the linker's signature with a CodeDirectory covering the new file.
// The launcher already has LC_CODE_SIGNATURE and a final __LINKEDIT segment.
#pragma once
#include "twinkle_system.h"
#include <sys/mman.h>
#include <CommonCrypto/CommonDigest.h>
#include <mach-o/loader.h>
#include <arpa/inet.h>

static int sign_program(int file, size_t bytes) {
  // A SuperBlob containing one CodeDirectory (version 0x20400) and its identifier.
  enum { page = 4096, prefix = 20, directory = 88, identifier = 16 };
  size_t limit = (bytes + 15) & ~(size_t)15;
  size_t pages = (limit + page - 1) / page;
  size_t hashes = prefix + directory + identifier;
  size_t length = hashes + pages * CC_SHA256_DIGEST_LENGTH;
  size_t total = limit + length;
  if (total > UINT32_MAX) return EFBIG;
  if (ftruncate(file, total)) return tw_errno();
  unsigned char *data = mmap(NULL, total, PROT_READ | PROT_WRITE, MAP_SHARED, file, 0);
  if (data == MAP_FAILED) return tw_errno();

  struct mach_header_64 *header = (void *)data;
  struct load_command *cmd = (void *)(header + 1);
  struct linkedit_data_command *signature = NULL;
  struct segment_command_64 *link = NULL, *text = NULL;
  for (uint32_t i = 0; i < header->ncmds; i++) {
    if (cmd->cmd == LC_CODE_SIGNATURE) signature = (void *)cmd;
    if (cmd->cmd == LC_SEGMENT_64) {
      struct segment_command_64 *segment = (void *)cmd;
      if (!strcmp(segment->segname, SEG_LINKEDIT)) link = segment;
      if (!strcmp(segment->segname, SEG_TEXT)) text = segment;
    }
    cmd = (void *)((unsigned char *)cmd + cmd->cmdsize);
  }
  if (!signature || !text || !link || link->fileoff > bytes) {
    munmap(data, total);
    return ENOEXEC;
  }
  signature->dataoff = limit;
  signature->datasize = length;
  link->filesize = total - link->fileoff;
  link->vmsize = (link->filesize + 16383) & ~(uint64_t)16383;

  // Code signing records are big endian. CS_ADHOC | CS_LINKER_SIGNED,
  // SHA-256, no special slots, and CS_EXECSEG_MAIN_BINARY.
  uint32_t words[] = {
    0xfade0cc0, length, 1, 0, prefix,
    0xfade0c02, length - prefix, 0x20400, 0x20002, hashes - prefix, directory,
    0, pages, limit, 0x2002000c, 0, 0, 0, 0, 0, 0,
    0, text->fileoff, 0, text->filesize, 0, 1,
  };
  _Static_assert(sizeof words == prefix + directory, "CodeDirectory size");
  for (size_t i = 0; i < sizeof words / 4; i++) words[i] = htonl(words[i]);
  unsigned char *blob = data + limit;
  memcpy(blob, words, sizeof words);
  memcpy(blob + sizeof words, "twinkle", sizeof "twinkle");
  for (size_t i = 0; i < pages; i++) {
    size_t left = limit - i * page;
    CC_SHA256(data + i * page, left < page ? left : page, blob + hashes + i * CC_SHA256_DIGEST_LENGTH);
  }
  return munmap(data, total) ? tw_errno() : 0;
}
