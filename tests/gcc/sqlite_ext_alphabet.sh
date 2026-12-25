# Sourced by Current/GCC/sqlite_build.sh.
if [[ ${SQLITE_ENABLE_ALPHABET:-1} == 1 ]]; then
    add_source "$base/src/alphabet.c" ALPHABET
    add_header "$base/src/alphabet.h"
    add_header "$base/src/alphabet_api.h"
    if [[ ${USE_TEST:-0} == 1 ]]; then
        hook_defines+=(-DALPHABET_TEST -DALPHABET_BUILD_LIB)
    fi
    smoke_tests+=("SELECT alpha_string('en',0,3)='ABC' AND (SELECT count(*) FROM letters('ru'))=66;")
fi
