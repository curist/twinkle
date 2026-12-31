// Finds the ends of statements, at line breaks and within a line. The rules are those of the
// compiler's parser: see "Lines and statements" in docs/spec.md.

#include "tree_sitter/parser.h"

#include <string.h>

enum TokenType {
  LINE_BREAK,
  STATEMENT_END,
  MULTILINE_FOLLOWS,
  RECORD_DOT,
  NO_OPERATOR,
  TEST_WORD,
  ERROR_SENTINEL,
};

void *tree_sitter_twinkle_external_scanner_create(void) { return NULL; }
void tree_sitter_twinkle_external_scanner_destroy(void *payload) {}
unsigned tree_sitter_twinkle_external_scanner_serialize(void *payload, char *buffer) { return 0; }
void tree_sitter_twinkle_external_scanner_deserialize(void *payload, const char *buffer,
                                                      unsigned length) {}

static bool is_space(int32_t c) { return c == ' ' || c == '\t' || c == '\r' || c == '\n'; }

static bool is_lower(int32_t c) { return (c >= 'a' && c <= 'z') || c == '_'; }

static bool is_word(int32_t c) {
  return is_lower(c) || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9');
}

// Whether the word ahead can only stand after the start of a statement.
static bool is_continuing_word(TSLexer *lexer) {
  char word[5];
  unsigned length = 0;

  while (is_word(lexer->lookahead)) {
    if (length == sizeof(word) - 1) {
      return false;
    }
    word[length++] = (char)lexer->lookahead;
    lexer->advance(lexer, false);
  }

  word[length] = '\0';
  return strcmp(word, "and") == 0 || strcmp(word, "or") == 0 || strcmp(word, "else") == 0;
}

// Whether the character ahead ends a statement by itself, or the file ends.
static bool ends_statement(TSLexer *lexer) {
  switch (lexer->lookahead) {
    case ',':
    case ')':
    case ']':
    case '}':
      return true;
    default:
      return lexer->eof(lexer);
  }
}

// Whether the code ahead, at the start of a line, goes on with the expression before it.
static bool continues_expression(TSLexer *lexer) {
  switch (lexer->lookahead) {
    case ':':
    case '=':
    case '+':
    case '-':
    case '*':
    case '/':
    case '%':
    case '<':
    case '>':
    case '&':
    case '|':
    case '^':
      return true;
    case '!':
      lexer->advance(lexer, false);
      return lexer->lookahead == '=';
    case '.':
      lexer->advance(lexer, false);
      while (is_space(lexer->lookahead)) {
        lexer->advance(lexer, false);
      }
      return is_lower(lexer->lookahead) || lexer->lookahead == '.';
    default:
      return is_continuing_word(lexer);
  }
}

// Whether the code ahead, on the line of an expression, goes on with it.
static bool continues_line(TSLexer *lexer) {
  switch (lexer->lookahead) {
    case '(':
    case '[':
    case '.':
      return true;
    default:
      return continues_expression(lexer);
  }
}

// Whether the word ahead is `test` and a string starts behind it on the line. The token ends with
// the word.
static bool starts_test(TSLexer *lexer) {
  for (const char *letter = "test"; *letter != '\0'; letter++) {
    if (lexer->lookahead != *letter) {
      return false;
    }
    lexer->advance(lexer, false);
  }

  lexer->mark_end(lexer);
  bool directly_behind = true;
  while (is_space(lexer->lookahead) && lexer->lookahead != '\n') {
    directly_behind = false;
    lexer->advance(lexer, false);
  }

  if (lexer->lookahead == 'r' && !directly_behind) {
    lexer->advance(lexer, false);
    return lexer->lookahead == '"';
  }
  return lexer->lookahead == '"' || lexer->lookahead == '\\';
}

bool tree_sitter_twinkle_external_scanner_scan(void *payload, TSLexer *lexer,
                                               const bool *valid_symbols) {
  bool recovering = valid_symbols[ERROR_SENTINEL];

  unsigned line_breaks = 0;
  bool after_comment = false;

  for (;;) {
    while (is_space(lexer->lookahead)) {
      if (lexer->lookahead == '\n') {
        line_breaks++;
      }
      // Behind a comment, look ahead only: the comment is a node of its own.
      lexer->advance(lexer, !after_comment);
    }

    if (!after_comment) {
      lexer->mark_end(lexer);
    }

    if (lexer->lookahead != '/') {
      break;
    }

    lexer->advance(lexer, false);
    if (lexer->lookahead != '/') {
      return false;
    }

    after_comment = true;
    while (lexer->lookahead != '\n' && !lexer->eof(lexer)) {
      lexer->advance(lexer, false);
    }
  }

  // Here a statement starts, so there is no other to end.
  if (valid_symbols[TEST_WORD] && !recovering && (line_breaks == 0 || !valid_symbols[LINE_BREAK])) {
    lexer->result_symbol = TEST_WORD;
    return !after_comment && starts_test(lexer);
  }

  if (line_breaks == 0) {
    if (recovering || after_comment) {
      return false;
    }

    if (lexer->lookahead != '.' || !valid_symbols[RECORD_DOT]) {
      lexer->result_symbol = STATEMENT_END;
      // After `return` and in a multiline string, the rest of the line belongs to them.
      return valid_symbols[STATEMENT_END] && !valid_symbols[MULTILINE_FOLLOWS] &&
             !ends_statement(lexer) && !continues_line(lexer);
    }

    lexer->advance(lexer, false);
    lexer->mark_end(lexer);
    while (is_space(lexer->lookahead)) {
      lexer->advance(lexer, false);
    }
    lexer->result_symbol = RECORD_DOT;
    return lexer->lookahead == '{';
  }

  if (lexer->lookahead == '\\') {
    bool directly_below = line_breaks == 1 && !after_comment;
    if (valid_symbols[MULTILINE_FOLLOWS] && (directly_below || !valid_symbols[LINE_BREAK])) {
      lexer->result_symbol = MULTILINE_FOLLOWS;
      return true;
    }
    lexer->result_symbol = LINE_BREAK;
    return valid_symbols[LINE_BREAK];
  }

  if (!valid_symbols[LINE_BREAK] || ends_statement(lexer)) {
    return false;
  }

  if ((recovering || !valid_symbols[NO_OPERATOR]) && continues_expression(lexer)) {
    return false;
  }

  lexer->result_symbol = LINE_BREAK;
  return true;
}
