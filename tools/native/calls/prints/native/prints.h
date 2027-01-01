// Prints so many lines, and does not look whether that went well.
void print_lines(const char *text, int count);
// The same in one piece, which a C library writes without keeping it.
void print_at_once(const char *text, int count);
// Ends the program right here. What was printed and is still kept back is lost.
void leave(void);
