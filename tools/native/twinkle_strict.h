// For the functions around those of C libraries, after the header of the library. A declaration in a program is
// wrong if clang would have to change a value to pass it on, so each such change is an error here.
#pragma clang diagnostic error "-Wconversion"
#pragma clang diagnostic error "-Wsign-conversion"
#pragma clang diagnostic error "-Wfloat-conversion"
#pragma clang diagnostic error "-Wint-conversion"
#pragma clang diagnostic error "-Wincompatible-pointer-types"
#pragma clang diagnostic error "-Wincompatible-pointer-types-discards-qualifiers"
#pragma clang diagnostic error "-Wpointer-sign"
#pragma clang diagnostic error "-Wimplicit-function-declaration"
