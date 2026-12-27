// Finds the place in formatted source that corresponds to an offset in the
// source before. The formatter mostly changes whitespace, so the place is after
// the same number of other characters.
export function mapOffset(before, after, offset) {
  const isSpace = (c) => c === ' ' || c === '\n' || c === '\t' || c === '\r'
  let solid = 0
  let spaces = 0 // directly before the offset
  for (let i = 0; i < offset; i++) {
    if (isSpace(before[i])) spaces++
    else { solid++; spaces = 0 }
  }
  let at = 0
  for (; at < after.length && solid > 0; at++) if (!isSpace(after[at])) solid--
  for (; at < after.length && spaces > 0 && isSpace(after[at]); at++) spaces--
  return at
}
