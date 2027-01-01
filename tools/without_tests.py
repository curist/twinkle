"""Twinkle source as a build sees it: without its test blocks and the imports and private declarations that only these use
(docs/spec.md, "Test Blocks").

Builds start with this, so it cannot ask the compiler. In doubt something stays: a use is any place with the same word that no
local variable has. Too much only means that something is made again. What a build contains never goes, apart from comments that belong to a test."""

import re

OPEN, CLOSE = '([{', ')]}'
IMPORT = re.compile(r'^use +(?P<module>@?\.?\w+(?:\.\w+)*)(?:\.\{(?P<items>[^}]*)\})?(?: +as +(?P<alias>\w+))?[^\n]*\n', re.M)
# With the dot in front of a field, a method or a member of a module. Of these, only a function can be meant.
# In front of a `:` stands the name of a field, a parameter or a new variable, which is no use of anything.
WORD = re.compile(r'(?:(?<=\.\.)|(?<!\.)\.?)\b[A-Za-z_]\w*\b(?!\s*:)')
VARIABLE = re.compile(r'(?<![.\w])(?:([a-z_]\w*)(?:: [^=\n]+?)? ?:?=|\((\w+(?:, \w+)*)\) :=)\s')
PARAMETERS = re.compile(r'(?<![.\w])fn(?:<[^(\n]*)?\(')
PARAMETER = re.compile(r'(?:^|,)\s*([a-z_]\w*)\s*(:|(?=,)|$)')
LOOP = re.compile(r'(?<![.\w])(?:for|collect) (\(?\w+(?:, \w+)*\)?) in ')
# One arm of a `case`, with plain names in a variant or a tuple.
PATTERN = re.compile(r'(?:\.[A-Z]\w*)?\((\w+(?:, \w+)*)\) => ')
# Where one of these four can begin, or a bracket, a text or a comment.
BEGIN = re.compile(r'["\'/\\()\[\]{}]|(?<![.\w])[a-z_]|\.(?=[A-Z])')
# What only its own module can use. A value has its name in front, at the start of a line.
PRIVATE = re.compile(r'(?:fn|type|opaque type) (\w+)|(\w+)(?=(?:: [^=\n]+?)? :?= )')
# The methods that syntax such as `==` calls, so that nothing names them (boot/compiler/contracts.tw).
CALLED_BY_SYNTAX = {'to_string', 'eq', 'compare', 'len', 'at', 'set_at', 'append', 'iter', 'slice'}
# Any line that could start a test block. Most files have none.
TEST = re.compile(r'^\s*test[ \t]*(?:r?"|\\\\)', re.M)
# What means nothing for brackets, texts and comments. Most of a file is that, and going over it letter by letter takes long.
PLAIN = re.compile(r'[^"\'/\\()\[\]{}]+')
PLAIN_IN_LINE = re.compile(r'[^"\'/\\()\[\]{}\n]+')
PLAIN_IN_TEXT = re.compile(r'[^"\\$]+')


def behind(plain, source, i):
    found = plain.match(source, i)
    return found.end() if found else i


def skipped(source, i):
    """Behind the text, character or comment that starts at i, or i if none does."""
    if source.startswith(('//', '\\\\'), i):
        end = source.find('\n', i)
        return len(source) if end < 0 else end
    if source[i] == "'":
        char = re.compile(r"'(\\u\{[^}]*\}|\\x..|\\.|[^\\'])'").match(source, i)
        return char.end() if char else i
    if source[i] != '"':
        return i
    is_raw = re.search(r'(?<!\w)r$', source[max(0, i - 2):i])
    i = behind(PLAIN_IN_TEXT, source, i + 1)
    while source[i] != '"':
        if source[i] == '\\' and not is_raw:
            i += 2
        elif source.startswith('${', i) and not is_raw:
            i = closed(source, i + 1)
        else:
            i += 1
        i = behind(PLAIN_IN_TEXT, source, i)
    return i + 1


def closed(source, i):
    """Behind the bracket that closes the one at i."""
    depth = 0
    while True:
        i = behind(PLAIN, source, i)
        end = skipped(source, i)
        if end != i:
            i = end
            continue
        depth += (source[i] in OPEN) - (source[i] in CLOSE)
        i += 1
        if not depth:
            return i


def starts_of_lines(source):
    """The places where a line starts that is in no bracket and no text."""
    i, line = 0, 0
    while i < len(source):
        if i == line:
            yield i
        i = behind(PLAIN_IN_LINE, source, i)
        if i == len(source):
            return
        end = skipped(source, i)
        if end != i:
            i = end
        elif source[i] in OPEN:
            i = closed(source, i)
        else:
            i += 1
            if source[i - 1] == '\n':
                line = i


def declarations(source):
    """The source in parts, one for each declaration at the top level, with the comment right above it."""
    starts, above = [0], None
    for i in starts_of_lines(source):
        if source.startswith('//', i):
            above = i if above is None else above
        else:
            # Lines that go on with something begin with a space or a bracket.
            if source[i].isalpha() or source[i] == '_':
                starts.append(i if above is None else above)
            above = None
    starts.append(len(source))
    return [source[start:end] for start, end in zip(starts, starts[1:]) if start < end]


def code_of(part):
    return '\n'.join(line for line in part.split('\n') if not line.lstrip().startswith('//'))


def without_texts(code):
    """The code without texts and comments, but with what stands in a `${..}`."""
    out, i = '', 0
    while i < len(code):
        end_of_plain = behind(PLAIN, code, i)
        if end_of_plain != i:
            out += code[i:end_of_plain]
            i = end_of_plain
            continue
        end_of_text = skipped(code, i)
        if end_of_text == i:
            out += code[i]
            i += 1
            continue
        if code[i] == '"' and not re.search(r'(?<!\w)r$', out):
            while i < end_of_text:
                if code.startswith('${', i):
                    end = closed(code, i + 1)
                    # In brackets, as if it was given to a function.
                    out += f'({without_texts(code[i + 2:end - 1])})'
                    i = end
                else:
                    i += 2 if code[i] == '\\' else 1
        out += ' '
        i = end_of_text
    return out


def end_of_line(code, i):
    """The end of the line in which what stands at i ends."""
    while i < len(code) and code[i] not in '\n' + CLOSE:
        i = closed(code, i) if code[i] in OPEN else max(i + 1, skipped(code, i))
    return i


def local_names(code):
    """The local variables and parameters in a function, with the places where each hides all else of its name."""
    found, opened, i = [], [], 0
    while begin := BEGIN.search(code, i):
        i = begin.start()
        end = skipped(code, i)
        if end != i:
            i = end
            continue
        if code[i] in CLOSE:
            opened.pop()
        end = opened[-1] if opened else len(code)
        if code[i] in OPEN:
            opened.append(closed(code, i) - 1)
        if variable := VARIABLE.match(code, i):
            start = end_of_line(code, variable.end())
            found += [(name, start, end) for name in re.findall(r'\w+', variable[1] or variable[2])]
            # The new names themselves.
            found += [(name, i, variable.end()) for name in re.findall(r'\w+', variable[2] or '')]
        elif parameters := PARAMETERS.match(code, i):
            stop = closed(code, parameters.end() - 1)
            start = code.find('{', stop, end)
            if start >= 0:
                for name, has_type in PARAMETER.findall(code[parameters.end():stop - 1]):
                    # A type can begin with a module that has the name of the parameter.
                    found += [(name, start, closed(code, start))] + [(name, i, stop)] * (not has_type)
        elif names := LOOP.match(code, i):
            start = names.end()
            while start < end and code[start] != '{':
                start = closed(code, start) if code[start] in OPEN else max(start + 1, skipped(code, start))
            if start < end:
                for name in re.findall(r'\w+', names[1]):
                    found += [(name, i, names.end()), (name, start, closed(code, start))]
        elif names := PATTERN.match(code, i):
            start = names.end()
            stop = closed(code, start) if code[start] == '{' else end_of_line(code, start)
            found += [(name, i, stop) for name in re.findall(r'\b[a-z_]\w*', names[1])]
        i += 1
    return found


def words_in(code):
    """What can be a use of something. Local variables hide all else of their names where they are known."""
    code = without_texts(re.sub(r'^(pub )?fn \w+', 'fn', code))
    hidden = {}
    if code.startswith('fn'):
        for name, start, end in local_names(code):
            hidden.setdefault(name, []).append((start, end))
    return {word[0] for word in WORD.finditer(code)
            if not any(start <= word.start() < end for start, end in hidden.get(word[0], ()))}


def reached(words, uses):
    """All that some words lead to. `uses` has the words in each declaration with that name."""
    seen, following = set(), list(words)
    while following:
        word = following.pop()
        if word not in seen:
            seen.add(word)
            following += uses.get(word, ())
    return seen


def names_of(item):
    module, items, alias = item['module'], item['items'], item['alias']
    if items is None:
        return {alias or module.split('.')[-1]}
    return {part.split()[-1] for part in items.split(',') if part.strip()}


def without_tests(source):
    if not TEST.search(source):
        return source
    try:
        parts = declarations(source)
    except IndexError:
        # A bracket or a text without an end. The compiler has the message for that.
        return source
    codes = [code_of(part).strip() for part in parts]
    is_test = [re.match(r'test[ \t]*(r?"|\\\\)', code) is not None for code in codes]
    if not any(is_test):
        return source

    private, uses, always = {}, {}, set()
    for i, code in enumerate(codes):
        found = PRIVATE.match(code)
        if found and not is_test[i]:
            private[i] = found[1] or found[2]
            for word in [private[i]] + ['.' + private[i]] * code.startswith('fn '):
                uses.setdefault(word, {private[i]}).update(words_in(code))
    types = {name for i, name in private.items() if re.match(r'(opaque )?type ', codes[i])}
    types |= set(re.findall(r'(?m)^pub (?:opaque )?type (\w+)', '\n'.join(codes)))
    for i, name in private.items():
        if name in CALLED_BY_SYNTAX:
            # Its types use it. If it has none of the module, nothing tells whether it is used.
            own = types & words_in(codes[i])
            for each in own:
                uses.setdefault(each, {name}).update({name} | words_in(codes[i]))
            if not own:
                always.add(i)

    from_tests = reached(set().union(*(words_in(code) for i, code in enumerate(codes) if is_test[i])), uses)
    needed = set()
    for i, code in enumerate(codes):
        is_kept = i not in private or i in always or private[i] not in from_tests
        if is_kept and not is_test[i] and not IMPORT.match(code + '\n'):
            needed.update(words_in(code))
    needed = reached(needed, uses)

    only_for_tests = lambda names: bool(names & from_tests) and not names & needed
    kept = []
    for i, (part, code) in enumerate(zip(parts, codes)):
        item = IMPORT.match(code + '\n')
        names = names_of(item) if item else {private[i]} if i in private and i not in always else set()
        if not is_test[i] and not only_for_tests(names):
            kept.append(part)
    # The heading of the tests and the lines between them.
    lines = ''.join(kept).split('\n')
    while lines and (not lines[-1].strip() or lines[-1].startswith('//')):
        lines.pop()
    return '\n'.join(lines) + '\n'
