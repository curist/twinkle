/**
 * @file Twinkle grammar for tree-sitter
 * @author curist <curist.cyc@gmail.com>
 * @license MIT
 */

/// <reference types="tree-sitter-cli/dsl" />
// @ts-check

module.exports = grammar({
  name: "twinkle",

  // See src/scanner.c.
  externals: $ => [
    // The line break that ends a statement. A line that starts with an infix operator or
    // with `.lower` goes on with the statement before it.
    $._line_break,
    // The end of a statement that has the next one on its line. Only where the statement ends
    // with an expression, see `statements`.
    $._statement_end,
    // The next line starts with `\\`. After a line of a multiline string it belongs to that
    // string, and after `return` it is the value.
    $._multiline_follows,
    // The `.` of `Name.{ … }`, which is on the same line as the name.
    $._record_dot,
    // Never found. It is expected where no operator can follow, which tells the scanner that
    // every line break ends the statement there, also one before `-`.
    $._no_operator,
    // The word `test` with a string behind it on its line. Everywhere else it is an identifier.
    $._test_word,
    // Never found. It is expected only while the parser recovers from a syntax error.
    $._error_sentinel,
  ],

  extras: $ => [
    /[ \t\r\n]/,
    $.comment,
  ],

  word: $ => $.identifier,

  // The words that are never a name, those of `keyword_or_ident` in boot/compiler/tokens.tw. Without
  // the list, a keyword would be an identifier wherever the grammar expects no keyword. `test`,
  // `opaque`, `from` and `out` are not in it: they are names in most places. `let` is missing because
  // only a token of the grammar can be here, and the language has no use for it.
  reserved: {
    global: $ => [
      'use', 'as', 'fn', 'pub', 'type', 'extern', 'if', 'else', 'case', 'cond', 'for', 'in',
      'collect', 'return', 'break', 'continue', 'true', 'false', 'try', 'and', 'or', 'defer',
    ],
  },

  rules: {
    // ===== Program Structure =====

    source_file: $ => optional(statements($, $._closed_top_level, $._open_top_level)),

    _closed_top_level: $ => choice(
      $.use_declaration,
      $.type_declaration,
      seq($.function_declaration, optional($._no_operator)),
      seq($.test_declaration, optional($._no_operator)),
      seq($.for_statement, optional($._no_operator)),
      $.extern_declaration,
      $.extern_type_declaration,
      $.extern_block,
      $.extern_c_block,
    ),

    use_declaration: $ => seq(
      'use',
      field('path', $.module_path),
      optional(seq('as', field('alias', $.identifier))),
    ),

    import_item_list: $ => seq(
      '{',
      $.import_item,
      repeat(seq(',', $.import_item)),
      optional(','),
      '}',
    ),

    import_item: $ => seq(
      field('name', $.identifier),
      optional(seq('as', field('alias', $.identifier))),
    ),

    module_path: $ => prec.right(choice(
      // stdlib: @std.fs or @std.fs.{...}
      seq('@', $.identifier, repeat(seq('.', $.identifier)), optional(seq('.', field('items', $.import_item_list)))),
      // relative: .helper, .sub.mod or .foo.{...}
      seq('.', $.identifier, repeat(seq('.', $.identifier)), optional(seq('.', field('items', $.import_item_list)))),
      // absolute: foo.bar, utils or foo.bar.{...}
      seq($.identifier, repeat(seq('.', $.identifier)), optional(seq('.', field('items', $.import_item_list)))),
    )),

    _open_top_level: $ => choice(
      $.top_level_let_binding,
      $.defer_statement,
      $.return_statement,
      $._expression,
    ),

    top_level_let_binding: $ => choice(
      seq(optional('pub'), $.let_binding),
      seq('pub', alias($._opaque_binding, $.let_binding)),
    ),

    // ===== Type Declarations =====

    // `opaque` is a name everywhere else, see `_opaque_binding`.
    type_declaration: $ => seq(
      optional(seq('pub', optional('opaque'))),
      'type',
      field('name', $.identifier),
      optional(field('type_parameters', $.type_parameters)),
      '=',
      field('definition', $._type_definition),
    ),

    _type_definition: $ => choice(
      $.record_type_def,
      $.sum_type_def,
      $.type,
    ),

    record_type_def: $ => seq(
      '.',
      '{',
      optional($.record_field_declarations),
      '}',
    ),

    record_field_declarations: $ => seq(
      $.record_field_declaration,
      repeat(seq(',', $.record_field_declaration)),
      optional(','),
    ),

    record_field_declaration: $ => seq(
      field('name', $.identifier),
      ':',
      field('type', $.type),
      optional(seq('=', field('default', $._expression))),
    ),

    sum_type_def: $ => seq(
      '{',
      optional($.variant_definition_list),
      '}',
    ),

    variant_definition_list: $ => seq(
      $.variant_definition,
      repeat(seq(',', $.variant_definition)),
      optional(','),
    ),

    variant_definition: $ => seq(
      field('name', $.identifier),
      optional(seq('(', optional($.type_list), ')')),
      // Optional explicit integer tag: `= N`, `= -N` or `= 'a'` (literal only).
      optional(seq('=', optional('-'), field('tag', choice($.int_literal, $.char_literal)))),
    ),

    // ===== Functions =====

    function_declaration: $ => seq(
      optional('pub'),
      'fn',
      field('name', $.identifier),
      optional(field('type_parameters', $.type_parameters)),
      field('parameters', $.parameter_list),
      optional(field('return_type', $.type)),
      field('body', $.block),
    ),

    test_declaration: $ => seq(
      alias($._test_word, 'test'),
      field('name', choice($.string_literal, $.raw_string_literal, $.multiline_string)),
      field('body', $.block),
    ),

    function_expression: $ => seq(
      'fn',
      field('parameters', $.parameter_list),
      optional(field('return_type', $.type)),
      field('body', $.block),
    ),

    extern_declaration: $ => prec.right(seq(
      optional('pub'),
      'extern',
      field('module', $.identifier),
      'fn',
      field('name', $.identifier),
      field('parameters', $.parameter_list),
      optional(field('return_type', $.extern_type)),
    )),

    extern_type_declaration: $ => seq(
      optional('pub'),
      'extern',
      field('module', $.identifier),
      'type',
      field('name', $.identifier),
    ),

    extern_block: $ => seq(
      optional('pub'),
      'extern',
      field('module', $.identifier),
      '{',
      repeat(seq(
        choice($.extern_signature, $.extern_type_signature),
        optional($._line_break),
      )),
      '}',
    ),

    extern_signature: $ => prec.right(seq(
      'fn',
      field('name', $.identifier),
      field('parameters', $.parameter_list),
      optional(field('return_type', $.extern_type)),
    )),

    extern_type_signature: $ => seq(
      'type',
      field('name', $.identifier),
    ),

    // Functions of C: `extern "c" name from "header.h" { … }`. `from` and `out` are names
    // everywhere else, also for a parameter `out` in here.
    extern_c_block: $ => seq(
      optional('pub'),
      'extern',
      field('language', $.string_literal),
      field('module', $.identifier),
      'from',
      field('header', $.string_literal),
      '{',
      repeat(seq(
        choice($.extern_c_signature, $.extern_c_type_signature),
        optional($._line_break),
      )),
      '}',
    ),

    extern_c_signature: $ => prec.right(seq(
      'fn',
      field('name', $.identifier),
      field('parameters', $.extern_c_parameter_list),
      optional(field('return_type', $.extern_type)),
      optional(seq('from', field('c_name', $.string_literal))),
    )),

    extern_c_type_signature: $ => seq(
      'type',
      field('name', $.identifier),
      optional(seq('from', field('c_name', $.string_literal))),
    ),

    extern_c_parameter_list: $ => seq(
      '(',
      optional(seq(
        $.extern_c_parameter,
        repeat(seq(',', $.extern_c_parameter)),
        optional(','),
      )),
      ')',
    ),

    extern_c_parameter: $ => seq(
      choice(
        seq(optional('out'), field('name', $.identifier)),
        field('name', alias('out', $.identifier)),
      ),
      ':',
      field('type', $.type),
    ),

    // Extern return types: like `type` but without function_type to avoid
    // ambiguity with the next `fn` signature inside extern blocks.
    extern_type: $ => prec.right(choice(
      seq('!', field('error_type', $._base_type)),
      seq($._base_type, optional('?'), optional(seq('!', field('error_type', $._base_type)))),
    )),

    type_parameters: $ => seq(
      '<',
      $.type_parameter,
      repeat(seq(',', $.type_parameter)),
      optional(','),
      '>',
    ),

    type_parameter: $ => seq(
      field('name', $.identifier),
      optional(seq(
        ':',
        field('bound', $._type_bound),
        repeat(seq('+', field('bound', $._type_bound))),
      )),
    ),

    _type_bound: $ => choice($.type_name, $.generic_type),

    parameter_list: $ => seq(
      '(',
      optional($.parameters),
      ')',
    ),

    parameters: $ => seq(
      $.parameter,
      repeat(seq(',', $.parameter)),
      optional(','),
    ),

    parameter: $ => seq(
      // Only a closure can have a pattern, which the compiler checks.
      field('name', choice($.identifier, $.wildcard_pattern, $.tuple_pattern)),
      optional(seq(':', field('type', $.type))),
    ),

    // ===== Expressions =====
    // Expressions are structured hierarchically by precedence

    _expression: $ => $.assignment_expression,

    assignment_expression: $ => choice(
      prec.right('assign', seq(
        field('left', $._lvalue),
        field('operator', '='),
        field('right', $._expression),
      )),
      $.range_expression,
    ),

    // Receiver shorthand: .method(args) as a postfix expression in assignment RHS.
    // x = .method(args) desugars to x = x.method(args).
    // Placed in _postfix_expression so postfix chains (.map, [i], ()) apply normally.
    receiver_shorthand: $ => seq(
      '.',
      field('method', $.identifier),
      field('arguments', $.argument_list),
    ),

    // At each level the lone operand is right-associative, so that the expression after `else`
    // reads on: `else a + b` is `else (a + b)`.
    range_expression: $ => choice(
      prec.left('range', seq(
        field('start', $.logical_or_expression),
        field('operator', '..'),
        field('end', $.logical_or_expression),
      )),
      prec.right('range', $.logical_or_expression),
    ),

    _lvalue: $ => choice(
      $.identifier,
      $.wildcard_pattern,
      $.field_access,
      $.index_access,
      // `(a, b) = e` gives existing variables new values.
      $.tuple_pattern,
    ),

    logical_or_expression: $ => choice(
      prec.left('or', seq(
        field('left', $.logical_or_expression),
        'or',
        field('right', $.logical_and_expression),
      )),
      prec.right('or', $.logical_and_expression),
    ),

    logical_and_expression: $ => choice(
      prec.left('and', seq(
        field('left', $.logical_and_expression),
        'and',
        field('right', $.bitwise_or_expression),
      )),
      prec.right('and', $.bitwise_or_expression),
    ),

    bitwise_or_expression: $ => choice(
      prec.left('bitwise_or', seq(
        field('left', $.bitwise_or_expression),
        field('operator', '|'),
        field('right', $.bitwise_xor_expression),
      )),
      prec.right('bitwise_or', $.bitwise_xor_expression),
    ),

    bitwise_xor_expression: $ => choice(
      prec.left('bitwise_xor', seq(
        field('left', $.bitwise_xor_expression),
        field('operator', '^'),
        field('right', $.bitwise_and_expression),
      )),
      prec.right('bitwise_xor', $.bitwise_and_expression),
    ),

    bitwise_and_expression: $ => choice(
      prec.left('bitwise_and', seq(
        field('left', $.bitwise_and_expression),
        field('operator', '&'),
        field('right', $.equality_expression),
      )),
      prec.right('bitwise_and', $.equality_expression),
    ),

    equality_expression: $ => choice(
      prec.left('equality', seq(
        field('left', $.equality_expression),
        field('operator', choice('==', '!=')),
        field('right', $.comparison_expression),
      )),
      prec.right('equality', $.comparison_expression),
    ),

    comparison_expression: $ => choice(
      prec.left('comparison', seq(
        field('left', $.comparison_expression),
        field('operator', choice('<', '<=', '>', '>=')),
        field('right', $.shift_expression),
      )),
      prec.right('comparison', $.shift_expression),
    ),

    shift_expression: $ => choice(
      prec.left('shift', seq(
        field('left', $.shift_expression),
        field('operator', choice('<<', '>>')),
        field('right', $.additive_expression),
      )),
      prec.right('shift', $.additive_expression),
    ),

    additive_expression: $ => choice(
      prec.left('additive', seq(
        field('left', $.additive_expression),
        field('operator', choice('+', '-')),
        field('right', $.multiplicative_expression),
      )),
      prec.right('additive', $.multiplicative_expression),
    ),

    multiplicative_expression: $ => choice(
      prec.left('multiplicative', seq(
        field('left', $.multiplicative_expression),
        field('operator', choice('*', '/', '%')),
        field('right', $.unary_expression),
      )),
      prec.right('multiplicative', $.unary_expression),
    ),

    unary_expression: $ => choice(
      prec('unary', seq(
        field('operator', choice('-', '!', '~', 'try')),
        field('operand', $.unary_expression),
      )),
      prec.right('postfix', $._postfix_expression),
    ),

    _postfix_expression: $ => choice(
      $.call_expression,
      $.field_access,
      $.index_access,
      $.receiver_shorthand,
      $._primary_expression,
    ),

    call_expression: $ => prec.dynamic(1, prec('postfix', seq(
      field('function', $._postfix_expression),
      field('arguments', $.argument_list),
    ))),

    argument_list: $ => seq(
      '(',
      optional($.arguments),
      ')',
    ),

    _argument: $ => choice($._expression, $.named_argument),

    // `name:` alone stands for `name: name`.
    named_argument: $ => seq(
      field('name', $.identifier),
      ':',
      optional(field('value', $._expression)),
    ),

    arguments: $ => seq(
      $._argument,
      repeat(seq(',', $._argument)),
      optional(','),
    ),

    field_access: $ => prec('postfix', seq(
      field('object', $._postfix_expression),
      '.',
      field('field', $.identifier),
    )),

    index_access: $ => prec('postfix', seq(
      field('object', $._postfix_expression),
      '[',
      field('index', $._expression),
      ']',
    )),

    _primary_expression: $ => choice(
      $._literal,
      $.identifier,
      $.variant_expression,
      $.function_expression,
      $.block,
      $.if_expression,
      $.case_expression,
      $.cond_expression,
      $.collect_expression,
      $.tuple_literal,
      $.parenthesized_expression,
    ),

    parenthesized_expression: $ => seq(
      '(',
      $._expression,
      ')',
    ),

    // A tuple needs at least one top-level comma; `(a)` stays a
    // parenthesized_expression. Arity 2-4 is enforced by the compiler, not the
    // grammar.
    tuple_literal: $ => seq(
      '(',
      $._expression,
      ',',
      $._expression,
      repeat(seq(',', $._expression)),
      optional(','),
      ')',
    ),

    variant_expression: $ => prec.dynamic(-1, seq(
      '.',
      field('variant', alias(token(/[A-Z][a-zA-Z0-9_]*/), $.identifier)),
      optional(seq('(', $.arguments, ')')),
    )),

    // ===== Cond Expression =====

    cond_expression: $ => seq(
      'cond',
      '{',
      $.cond_arms,
      '}',
    ),

    cond_arms: $ => seq(
      $.cond_arm,
      repeat(seq(',', $.cond_arm)),
      optional(','),
    ),

    cond_arm: $ => seq(
      field('condition', choice($._expression, $.wildcard_pattern)),
      '=>',
      field('value', $._arm_body),
    ),

    // ===== Pattern Matching =====

    case_expression: $ => seq(
      'case',
      field('value', $._expression),
      '{',
      // None for a type without variants.
      optional($.case_arms),
      '}',
    ),

    case_arms: $ => seq(
      $.case_arm,
      repeat(seq(',', $.case_arm)),
      optional(','),
    ),

    case_arm: $ => seq(
      field('pattern', $._pattern),
      '=>',
      field('value', $._arm_body),
    ),

    _arm_body: $ => choice(
      $.return_statement,
      $.break_statement,
      $.continue_statement,
      $._expression,
    ),

    _pattern: $ => choice(
      $._single_pattern,
      $.alternative_pattern,
    ),

    // `.A | .B`. The parser allows it wherever a pattern can stand, and the
    // compiler only in the arms of a `case`.
    alternative_pattern: $ => seq(
      $._single_pattern,
      repeat1(seq('|', $._single_pattern)),
    ),

    _single_pattern: $ => choice(
      $.enum_pattern,
      $.wildcard_pattern,
      $.literal_pattern,
      $.identifier_pattern,
      $.tuple_pattern,
    ),

    // A tuple pattern needs at least one top-level comma; `(p)` stays a
    // parenthesized (non-tuple) pattern. Arity 2-4 is enforced by the
    // compiler, not the grammar. Mirrors tuple_literal above.
    tuple_pattern: $ => seq(
      '(',
      $._pattern,
      ',',
      $._pattern,
      repeat(seq(',', $._pattern)),
      optional(','),
      ')',
    ),

    enum_pattern: $ => choice(
      $.shorthand_enum_pattern,
      $.qualified_enum_pattern,
      $.bare_enum_pattern,
    ),

    // `Foo(p)`. Without a payload it is an identifier_pattern.
    bare_enum_pattern: $ => seq(
      field('variant', $.identifier),
      '(',
      optional($.pattern_list),
      ')',
    ),

    shorthand_enum_pattern: $ => seq(
      '.',
      field('variant', $.identifier),
      optional(seq('(', optional($.pattern_list), ')')),
    ),

    qualified_enum_pattern: $ => seq(
      field('type', $.type_name),
      '.',
      field('variant', $.identifier),
      optional(seq('(', optional($.pattern_list), ')')),
    ),

    pattern_list: $ => seq(
      $._pattern,
      repeat(seq(',', $._pattern)),
      optional(','),
    ),

    wildcard_pattern: $ => '_',

    literal_pattern: $ => prec.dynamic(10, choice(
      seq(optional('-'), choice($.int_literal, $.char_literal, $.float_literal)),
      $.bool_literal,
      $.string_literal,
      $.raw_string_literal,
      $.multiline_string,
    )),

    identifier_pattern: $ => prec.dynamic(10, $.identifier),

    // ===== Control Flow =====

    // A block after `else` ends the `if`: `if c { 1 } else { 2 } + 3` adds to either value.
    // Any other expression reads on: `if c { 1 } else a + b` is `if c { 1 } else (a + b)`.
    if_expression: $ => {
      const start = seq(
        'if',
        field('condition', $._expression),
        field('consequence', $.block),
      );
      return choice(
        prec.right(start),
        prec(1, seq(start, 'else', field('alternative', choice($.if_expression, $.block)))),
        prec.right(seq(start, 'else', field('alternative', $._expression))),
      );
    },

    // ===== Loops =====

    for_statement: $ => seq(
      'for',
      field('condition', $._for_condition),
      field('body', $.block),
    ),

    _for_condition: $ => choice(
      $.for_in_condition,
      $.for_while_condition,
    ),

    for_in_condition: $ => $._iteration,

    _iteration: $ => seq(
      field('binding', choice($.identifier, $.wildcard_pattern, $.tuple_pattern)),
      optional(seq(',', field('index', choice($.identifier, $.wildcard_pattern)))),
      'in',
      field('iterable', $._expression),
    ),

    for_while_condition: $ => field('condition', $._expression),

    collect_expression: $ => seq(
      'collect',
      choice($._iteration, field('condition', $._expression)),
      field('body', $.block),
    ),

    // ===== Literals =====

    _literal: $ => choice(
      $.string_literal,
      $.raw_string_literal,
      $.multiline_string,
      $.int_literal,
      $.char_literal,
      $.float_literal,
      $.bool_literal,
      $.record_literal,
      $.array_literal,
    ),

    record_literal: $ => choice(
      $.anonymous_record_literal,
      $.named_record_literal,
    ),

    anonymous_record_literal: $ => seq(
      '.',
      '{',
      optional($.record_fields),
      '}',
    ),

    named_record_literal: $ => seq(
      field('type', $.type_name),
      alias($._record_dot, '.'),
      '{',
      optional($.record_fields),
      '}',
    ),

    record_fields: $ => seq(
      $.record_field,
      repeat(seq(',', $.record_field)),
      optional(','),
    ),

    record_field: $ => seq(
      field('name', $.identifier),
      optional(seq(
        ':',
        field('value', $._expression),
      )),
    ),

    array_literal: $ => seq(
      '[',
      optional($.array_elements),
      ']',
    ),

    array_elements: $ => seq(
      $._expression,
      repeat(seq(',', $._expression)),
      optional(','),
    ),

    // String literals with interpolation support
    string_literal: $ => seq(
      '"',
      repeat(choice(
        $.string_content,
        $.escape_sequence,
        // Any other escape stands for its own characters.
        alias(token.immediate(prec(-1, /\\[^\n]/)), $.string_content),
        $.interpolation,
        token.immediate('$'),
      )),
      '"',
    ),

    string_content: $ => token.immediate(prec(1, /[^\n"\\$]+/)),

    escape_sequence: $ => token.immediate(seq(
      '\\',
      choice(
        '"',
        "'",
        '\\',
        '$',
        '0',
        'n',
        't',
        'r',
        'e',
        /x[0-9a-fA-F]{2}/,
        /u\{[0-9a-fA-F]{1,6}\}/,
      ),
    )),

    interpolation: $ => seq(
      token.immediate('${'),
      $._expression,
      '}',
    ),

    // Raw single-line string: `r"…"`. No escape processing (backslashes are
    // ordinary), but interpolation still fires. Cannot contain `"` or a newline.
    raw_string_literal: $ => seq(
      'r"',
      repeat(choice(
        $.raw_string_content,
        $.interpolation,
        token.immediate('$'),
      )),
      '"',
    ),

    raw_string_content: $ => token.immediate(prec(1, /[^\n"$]+/)),

    // Raw multiline string: one or more consecutive `\\`-prefixed lines. Newlines
    // between lines are whitespace (in extras), so the lines group into one node.
    // A line that is not directly below starts another string.
    // No escape processing; `\` is a literal character, but `${…}` interpolates.
    multiline_string: $ => seq(
      $.multiline_line,
      repeat(seq($._multiline_follows, $.multiline_line)),
    ),

    multiline_line: $ => seq(
      '\\\\',
      repeat(choice(
        $.multiline_content,
        $.interpolation,
        token.immediate('$'),
      )),
    ),

    multiline_content: $ => token.immediate(prec(1, /[^\n$]+/)),

    int_literal: $ => choice(
      /0x[0-9a-fA-F](_?[0-9a-fA-F])*/,
      /\d(_?\d)*/,
    ),

    // A character literal denotes an integer code point (e.g. `'A'` = 65).
    // Single ASCII character or an escape sequence; lexed as one token.
    char_literal: $ => token(/'(\\(x[0-9a-fA-F]{2}|u\{[0-9a-fA-F]{1,6}\}|[ntr'"\\0e$])|[ -&(-\[\]-~])'/),

    // A literal with an exponent is a Float, also without a point.
    float_literal: $ => /\d(_?\d)*(\.\d(_?\d)*([eE][+-]?\d(_?\d)*)?|[eE][+-]?\d(_?\d)*)/,

    bool_literal: $ => choice('true', 'false'),

    // ===== Blocks and Statements =====

    block: $ => seq(
      '{',
      optional(statements($, $._closed_statement, $._open_statement)),
      '}',
    ),

    _closed_statement: $ => choice(
      seq($.for_statement, optional($._no_operator)),
      $.break_statement,
      $.continue_statement,
    ),

    _open_statement: $ => choice(
      $.let_binding,
      $.defer_statement,
      $.return_statement,
      $._expression,
    ),

    let_binding: $ => binding($, choice($.identifier, $.wildcard_pattern, $.tuple_pattern)),

    // `pub opaque := 1`. After `pub`, `opaque` is a keyword for the parser.
    _opaque_binding: $ => binding($, alias('opaque', $.identifier)),

    defer_statement: $ => seq(
      'defer',
      field('expression', $._expression),
    ),

    break_statement: $ => seq('break', optional($._no_operator)),

    continue_statement: $ => 'continue',

    return_statement: $ => prec.right(seq(
      'return',
      optional(choice(
        $._no_operator,
        seq(optional($._multiline_follows), field('value', $._expression)),
      )),
    )),

    // ===== Types =====

    // Type supports two postfix sugar operators (applied left-to-right):
    //   T?     → Option<T>
    //   T!E    → Result<T, E>
    //   T?!E   → Result<Option<T>, E>
    //   !E     → Result<Void, E>   (leading `!`, no success type)
    // Bare `!` or `T!` without an error type are not valid.
    type: $ => prec.right(choice(
      // !E shorthand: Result<Void, E>
      seq(
        '!',
        field('error_type', $._base_type),
      ),
      // T, T?, T!E, T?!E
      seq(
        choice($.function_type, $._base_type),
        optional('?'),
        optional(seq('!', field('error_type', $._base_type))),
      ),
    )),

    // Make function_type right-associative:
    // fn(A) fn(B) C  ==> fn(A) (fn(B) C)
    function_type: $ => prec.right(seq(
      'fn',
      '(',
      optional($.type_list),
      ')',
      optional($.type),
    )),

    _base_type: $ => choice(
      $.primitive_type,
      $.generic_type,
      $.type_name,
      $.record_type_def,
      $.tuple_type,
    ),

    // Tuple type `(A, B)` … `(A, B, C, D)`; the compiler enforces the 2-4 cap.
    // Postfix `?`/`!E` wrap the whole tuple (handled by the `type` rule).
    tuple_type: $ => seq(
      '(',
      $.type,
      ',',
      $.type,
      repeat(seq(',', $.type)),
      optional(','),
      ')',
    ),

    primitive_type: $ => choice(
      'Int',
      'Float',
      'Bool',
      'String',
      'Void',
    ),

    generic_type: $ => seq(
      field('name', $.type_name),
      '<',
      field('arguments', $.type_arguments),
      '>',
    ),

    type_arguments: $ => seq(
      $.type,
      repeat(seq(',', $.type)),
      optional(','),
    ),

    type_list: $ => seq(
      $.type,
      repeat(seq(',', $.type)),
      optional(','),
    ),

    type_name: $ => seq(
      $.identifier,
      repeat(seq('.', $.identifier)),
    ),

    // ===== Lexical Rules =====

    identifier: $ => /[a-zA-Z_][a-zA-Z0-9_]*/,

    comment: $ => token(seq('//', /.*/)),
  },

  // From the highest to the lowest.
  precedences: $ => [
    [
      'postfix',
      'unary',
      'multiplicative',
      'additive',
      'shift',
      'comparison',
      'equality',
      'bitwise_and',
      'bitwise_xor',
      'bitwise_or',
      'and',
      'or',
      'range',
      'assign',
    ],
  ],

  conflicts: $ => [
    // Expected conflicts for ambiguous syntax
    [$.variant_expression],
    [$.type_name],
    // identifier '.' is ambiguous between field_access and type_name
    [$._primary_expression, $.type_name],
    // record_type_def is valid both as a type definition and as a base type
    // (anonymous record variant payload)
    [$._type_definition, $._base_type],
    // Statement-leading '(' is ambiguous between a tuple/parenthesized
    // expression and a tuple_pattern let-binding LHS (e.g. `(1, x) := e`
    // vs. `(1, x)` as a tuple-literal expression statement) until the
    // parser sees whether `:=`/`: type =` follows the closing ')'.
    [$.literal_pattern, $._literal],
    [$.argument_list, $.shorthand_enum_pattern],
    [$.identifier_pattern, $._primary_expression],
    [$.bare_enum_pattern, $._primary_expression],
  ],
});

/**
 * One or more statements. The parser knows by itself where a `closed` one ends. An `open` one
 * ends with an expression, and there the scanner tells whether the code ahead goes on with it.
 */
function statements($, closed, open) {
  const ended = choice(
    seq(closed, optional($._line_break)),
    seq(open, choice($._line_break, $._statement_end)),
  );
  return choice(seq(repeat1(ended), optional(open)), open);
}

/** `name := value` or `name: type = value`. */
function binding($, name) {
  return choice(
    seq(field('name', name), ':=', field('value', $._expression)),
    seq(
      field('name', name),
      ':',
      field('type', $.type),
      '=',
      field('value', $._expression),
    ),
  );
}
