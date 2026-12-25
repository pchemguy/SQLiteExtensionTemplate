# Plain C participates in the amalgamation without creating a dispatcher.
add_plain_source "$base/src/ctd.c"
add_header "$base/src/ctd.h"
add_header "$base/src/ctd_api.h"
if [[ ${USE_TEST:-0} == 1 ]]; then
    hook_defines+=(-DCTD_TEST -DCTD_BUILD_LIB)
fi
