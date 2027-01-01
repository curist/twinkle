; Parse errors - highlight syntax errors
(ERROR) @error

; Generic identifier - FIRST, so specific captures can override
(identifier) @variable

; PascalCase identifiers default to type highlight (e.g. Cell.new(5))
((identifier) @type
 (#match? @type "^[A-Z]"))

; Keywords by semantic role
[ "fn" "test" ] @keyword.function

"extern" @keyword.import

"type" @keyword.type

[ "use" "as" ] @keyword.import

[ "pub" "opaque" ] @keyword.modifier

[ "if" "else" "case" "cond" "for" "in" "collect" ] @keyword.control

"try" @keyword.exception

; Control flow keywords, including terminal case/cond arm bodies
(break_statement) @keyword.control
(continue_statement) @keyword.control

(return_statement
  "return" @keyword.return)

(defer_statement
  "defer" @keyword.control)

; Operators
[
  "="
  ":="
  "+"
  "-"
  "*"
  "/"
  "%"
  "=="
  "!="
  "<"
  "<="
  ">"
  ">="
  "!"
  "&"
  "|"
  "^"
  "~"
  "<<"
  ">>"
] @operator

[ "and" "or" ] @keyword.operator

(range_expression operator: _ @operator)

; Boolean literals
(bool_literal) @boolean

; Numbers
(int_literal) @number
(float_literal) @number.float

; Character literals (integer code points)
(char_literal) @character

; Strings
(string_literal) @string
(string_content) @string
(escape_sequence) @string.escape

; Raw strings — no @string.escape, since `\` is a literal character here.
(raw_string_literal) @string
(raw_string_content) @string

; Raw multiline strings — also no @string.escape. Interpolations inside are
; highlighted by the shared interpolation rule below.
(multiline_string) @string
(multiline_content) @string

; Comments
(comment) @comment

; Types - higher priority for type contexts
(primitive_type) @type.builtin

(type_name
  (identifier) @type
  (#match? @type "^[A-Z]"))

(generic_type
  name: (type_name
    (identifier) @type
    (#match? @type "^[A-Z]")))

; Type declarations
(type_declaration
  name: (identifier) @type.definition)

; Type parameters
(type_parameter
  (identifier) @type.parameter)

; Function definitions - higher priority
(function_declaration
  name: (identifier) @function)

(extern_declaration
  module: (identifier) @module
  name: (identifier) @function)

(extern_type_declaration
  module: (identifier) @module
  name: (identifier) @type.definition)

(extern_block
  module: (identifier) @module)

(extern_signature
  name: (identifier) @function)

(extern_type_signature
  name: (identifier) @type.definition)

(extern_c_block
  module: (identifier) @module)

(extern_c_block
  "from" @keyword.import)

(extern_c_signature
  name: (identifier) @function)

(extern_c_signature
  "from" @keyword.import)

(extern_c_type_signature
  name: (identifier) @type.definition)

(extern_c_type_signature
  "from" @keyword.import)

(extern_c_parameter
  name: (identifier) @variable.parameter)

(extern_c_parameter
  "out" @keyword.modifier
  name: (identifier))

; Parameters
(parameter
  name: (identifier) @variable.parameter)

; Tuple patterns introduce names, like parameter bindings.
(tuple_pattern
  (identifier_pattern
    (identifier) @variable.parameter))

; Fields
(field_access
  field: (identifier) @property)

(record_field
  name: (identifier) @property)

(record_field_declaration
  name: (identifier) @property)

; The name of an argument
(named_argument
  name: (identifier) @property)

; Function calls - after fields so method calls take priority over property
(call_expression
  function: (identifier) @function.call)

(call_expression
  function: (field_access
    field: (identifier) @function.method.call
    (#match? @function.method.call "^[a-z_]")))

; Receiver shorthand: .method(args) in rebinding assignment
(receiver_shorthand
  method: (identifier) @function.method.call)

; Variants - high priority for constructors
(variant_expression
  variant: (identifier) @constructor)

(variant_definition
  name: (identifier) @constructor)

; Explicit enum integer tag value (`= N`); themable distinctly from other numbers.
(variant_definition
  tag: (int_literal) @number)

(shorthand_enum_pattern
  variant: (identifier) @constructor)

(qualified_enum_pattern
  variant: (identifier) @constructor)

(bare_enum_pattern
  variant: (identifier) @constructor)

; Qualified constructors: `Result.Ok(1)`, `Color.Red`. Before another `.` it is a type.
(field_access
  field: (identifier) @constructor
  (#match? @constructor "^[A-Z]"))
(field_access
  object: (field_access
    field: (identifier) @type
    (#match? @type "^[A-Z]")))

; Wildcard pattern
(wildcard_pattern) @punctuation.special

; Module paths in use declarations — after @variable so this wins for identifiers
; Covers both `use foo.bar` and `use @stdlib`
(use_declaration
  path: (module_path) @module)
(use_declaration
  path: (module_path
    (identifier) @module))

; Destructuring import items — PascalCase = type, snake_case = function
(import_item
  name: (identifier) @type
  (#match? @type "^[A-Z]"))
(import_item
  name: (identifier) @function
  (#match? @function "^[a-z]"))

; Punctuation
[
  "("
  ")"
  "{"
  "}"
  "["
  "]"
] @punctuation.bracket

[
  ":"
  "."
  ","
  "=>"
] @punctuation.delimiter

; Make tuple structure stand out from ordinary grouping and argument lists.
(tuple_literal
  ["(" ")" ","] @punctuation.special)

(tuple_pattern
  ["(" ")" ","] @punctuation.special)

(tuple_type
  ["(" ")" ","] @punctuation.special)

; String interpolation delimiters - after brackets so } takes priority over punctuation.bracket
(interpolation
  "${" @punctuation.special
  "}" @punctuation.special)

; Special
"?" @operator
