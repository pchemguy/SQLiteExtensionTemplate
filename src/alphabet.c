/*
** alphabet.c
**
** SQLite extension providing:
**
**   alpha_string(language [, start [, length]])
**   letters([language])  -- one letter per row, English by default
**   digits([radix])      -- one digit per row, decimal by default
**
** language:
**   "en" or "English"  -> Latin alphabet
**   "ru" or "Russian"  -> Russian Cyrillic alphabet
**
** language matching is case-insensitive.
**
** start is a zero-based Unicode code-point index. A negative value counts
** backward from the end of the selected alphabet.
**
** length is an optional non-negative number of Unicode code points.
**
** Examples:
**
**   SELECT alpha_string('en');
**   SELECT alpha_string('English', 3);
**   SELECT alpha_string('ru', -5);
**   SELECT alpha_string('Russian', 2, 4);
**
** https://chatgpt.com/c/6a6618c4-48b0-83eb-851b-7a60f648fbae
*/

#include "alphabet.h"
#include <string.h>

/*
** Return the byte length of the UTF-8 code point beginning at z.
*/
ALPHABET_TEST_API int ab_utf8_byte_count(const char *zText) {
    const unsigned char *z = (const unsigned char *)zText;
    
    if (z[0] < 0x80) {return 1;}
    if ((z[0] & 0xE0) == 0xC0 ) {return 2;}
    if ((z[0] & 0xF0) == 0xE0 ) {return 3;}
    return 4;
}

/*
** Return the number of Unicode code points in a valid UTF-8 string.
*/
ALPHABET_TEST_API int64_t ab_utf8_length(const char *zText) {
    int64_t n = 0;
    
    while (*zText != 0) {
        zText += ab_utf8_byte_count(zText);
        ++n;
    }
    return n;
}

/*
** Return the byte offset corresponding to Unicode code-point index i.
** The caller guarantees 0 <= i <= ab_utf8_length(zText).
*/
ALPHABET_TEST_API int ab_utf8_byte_offset(const char *zText, int64_t i) {
    const char *zStart = zText;
    
    while (i > 0) {
        zText += ab_utf8_byte_count(zText);
        --i;
    }
    return (int)(zText - zStart);
}

/*
** Resolve language to one of the supported alphabet strings.
** Return NULL for an unsupported language.
*/
ALPHABET_TEST_API const char *ab_alphabet_select(const char *zLanguage) {
    if (
           sqlite3_stricmp(zLanguage, "en") == 0
        || sqlite3_stricmp(zLanguage, "English") == 0
    ) {
        return LATIN_UTF8;
    }
    
    if (
           sqlite3_stricmp(zLanguage, "ru") == 0
        || sqlite3_stricmp(zLanguage, "Russian") == 0
    ) {
        return CYRILLIC_UTF8;
    }
    
    return 0;
}

/*
** SQL implementation of alpha_string().
*/
static void alphabetStringFunc(
    sqlite3_context *context,
    int argc,
    sqlite3_value **argv
) {
    const char *zLanguage;
    const char *zAlphabet;
    sqlite3_int64 nChars;
    sqlite3_int64 iStart = 0;
    sqlite3_int64 nResult;
    int iByteStart;
    int iByteEnd;
  
    /*
    ** NULL propagates. This also permits calls such as
    ** alpha_string('en', NULL) to return NULL.
    */
    if (
           sqlite3_value_type(argv[0])==SQLITE_NULL
        || (argc>=2 && sqlite3_value_type(argv[1])==SQLITE_NULL)
        || (argc>=3 && sqlite3_value_type(argv[2])==SQLITE_NULL)
    ) {
        sqlite3_result_null(context);
        return;
    }

    if (sqlite3_value_type(argv[0]) != SQLITE_TEXT) {
        sqlite3_result_error(context, "alpha_string() language must be text", -1);
        return;
    }
    
    zLanguage = (const char *)sqlite3_value_text(argv[0]);
    if (zLanguage == 0) {
        sqlite3_result_error_nomem(context);
        return;
    }

    zAlphabet = ab_alphabet_select(zLanguage);
    if (zAlphabet == 0 || *zAlphabet == 0 ||
        strlen(zLanguage) != (size_t)sqlite3_value_bytes(argv[0])) {
        sqlite3_result_error(
            context,
            "alpha_string() language must be en, English, ru, or Russian",
            -1
        );
        return;
    }

    nChars = ab_utf8_length(zAlphabet);

    if (argc >= 2) {
        if (sqlite3_value_type(argv[1]) != SQLITE_INTEGER) {
            sqlite3_result_error(
                context,
                "alpha_string() start must be an integer",
                -1
            );
            return;
        }
        iStart = sqlite3_value_int64(argv[1]);

        if (iStart < -nChars || iStart > nChars) {
            sqlite3_result_error(
                context,
                "alpha_string() start index is out of range",
                -1
            );
            return;
        }
        
        if (iStart < 0) {iStart += nChars;}
    }

    nResult = nChars - iStart;

    if (argc == 3) {
        sqlite3_int64 nRequested;

        if (sqlite3_value_type(argv[2]) != SQLITE_INTEGER) {
            sqlite3_result_error(
                context,
                "alpha_string() length must be an integer",
                -1
            );
            return;
        }

        nRequested = sqlite3_value_int64(argv[2]);
        if (nRequested < 0) {
            sqlite3_result_error(
                context,
                "alpha_string() length must not be negative",
                -1
            );
            return;
        }

        if (nRequested < nResult) {
            nResult = nRequested;
        }
    }

    iByteStart = ab_utf8_byte_offset(zAlphabet, iStart);
    iByteEnd = ab_utf8_byte_offset(zAlphabet, iStart + nResult);

    sqlite3_result_text(
        context,
        zAlphabet + iByteStart,
        iByteEnd - iByteStart,
        SQLITE_TRANSIENT
    );
}


#ifndef SQLITE_OMIT_VIRTUALTABLE

typedef struct {
    sqlite3_vtab base;
    int isDigits;
} AlphabetTable;

typedef struct {
    sqlite3_vtab_cursor base;
    const char *symbol;      /* Current code point in a static UTF-8 string. */
    sqlite3_int64 rowid;
    sqlite3_value *argument; /* Owned copy for the hidden column, if supplied. */
} AlphabetCursor;

static int alphabetTableConnect(
    sqlite3 *db, void *aux, int argc, const char *const *argv,
    sqlite3_vtab **out, char **error
) {
    /* argv[0] is the registered module name. */
    int isDigits = sqlite3_stricmp(argv[0], "digits") == 0;
    const char *schema = isDigits
        ? "CREATE TABLE x(digit TEXT, radix INTEGER HIDDEN)"
        : "CREATE TABLE x(letter TEXT, language TEXT HIDDEN)";
    AlphabetTable *table;
    int rc;
    (void)aux;
    (void)argc;
    (void)error;

    rc = sqlite3_declare_vtab(db, schema);
    if (rc != SQLITE_OK) return rc;
    rc = sqlite3_vtab_config(db, SQLITE_VTAB_INNOCUOUS);
    if (rc != SQLITE_OK) return rc;

    table = sqlite3_malloc(sizeof(*table));
    if (!table) return SQLITE_NOMEM;
    memset(table, 0, sizeof(*table));
    table->isDigits = isDigits;
    *out = &table->base;
    return SQLITE_OK;
}

static int alphabetTableDisconnect(sqlite3_vtab *table) {
    sqlite3_free(table);
    return SQLITE_OK;
}

/* A supplied argument is an equality constraint on the only hidden column. */
static int alphabetTableBestIndex(sqlite3_vtab *table, sqlite3_index_info *info) {
    int i;
    int hasArgument = 0;
    info->estimatedRows = ((AlphabetTable *)table)->isDigits ? 16 : 66;
    info->estimatedCost = (double)info->estimatedRows;
    for (i = 0; i < info->nConstraint; ++i) {
        const struct sqlite3_index_constraint *c = &info->aConstraint[i];
        if (c->iColumn == 1 && c->op == SQLITE_INDEX_CONSTRAINT_EQ) {
            if (c->usable) {
                info->aConstraintUsage[i].argvIndex = 1;
                return SQLITE_OK;
            }
            hasArgument = 1;
        }
    }
    /* A correlated argument must be available before this scan starts. */
    return hasArgument ? SQLITE_CONSTRAINT : SQLITE_OK;
}

static int alphabetTableOpen(sqlite3_vtab *table, sqlite3_vtab_cursor **out) {
    AlphabetCursor *cursor = sqlite3_malloc(sizeof(*cursor));
    (void)table;
    if (!cursor) return SQLITE_NOMEM;
    memset(cursor, 0, sizeof(*cursor));
    *out = &cursor->base;
    return SQLITE_OK;
}

static int alphabetTableClose(sqlite3_vtab_cursor *base) {
    AlphabetCursor *cursor = (AlphabetCursor *)base;
    sqlite3_value_free(cursor->argument);
    sqlite3_free(cursor);
    return SQLITE_OK;
}

static int alphabetTableError(sqlite3_vtab *table, const char *message) {
    sqlite3_free(table->zErrMsg);
    table->zErrMsg = sqlite3_mprintf("%s", message);
    return table->zErrMsg ? SQLITE_ERROR : SQLITE_NOMEM;
}

static int alphabetTableFilter(
    sqlite3_vtab_cursor *base, int idxNum, const char *idxStr,
    int argc, sqlite3_value **argv
) {
    AlphabetCursor *cursor = (AlphabetCursor *)base;
    AlphabetTable *table = (AlphabetTable *)base->pVtab;
    int type;
    (void)idxNum;
    (void)idxStr;

    sqlite3_value_free(cursor->argument);
    cursor->argument = 0;
    cursor->rowid = 1;
    cursor->symbol = table->isDigits ? "0123456789" : LATIN_UTF8;
    if (argc == 0) return SQLITE_OK;

    type = sqlite3_value_type(argv[0]);
    if (type == SQLITE_NULL) {
        cursor->symbol = "";
        return SQLITE_OK;
    }
    if (table->isDigits) {
        sqlite3_int64 radix;
        if (type != SQLITE_INTEGER) {
            return alphabetTableError(&table->base, "digits() radix must be an integer");
        }
        radix = sqlite3_value_int64(argv[0]);
        if (radix == 16) {
            cursor->symbol = "0123456789ABCDEF";
        } else if (radix != 10) {
            return alphabetTableError(&table->base, "digits() radix must be 10 or 16");
        }
    } else {
        const char *language, *symbols;
        if (type != SQLITE_TEXT) {
            return alphabetTableError(&table->base, "letters() language must be text");
        }
        language = (const char *)sqlite3_value_text(argv[0]);
        if (!language) return SQLITE_NOMEM;
        symbols = ab_alphabet_select(language);
        if (!symbols || strlen(language) != (size_t)sqlite3_value_bytes(argv[0])) {
            return alphabetTableError(
                &table->base, "letters() language must be en, English, ru, or Russian"
            );
        }
        cursor->symbol = symbols;
    }
    cursor->argument = sqlite3_value_dup(argv[0]);
    return cursor->argument ? SQLITE_OK : SQLITE_NOMEM;
}

static int alphabetTableNext(sqlite3_vtab_cursor *base) {
    AlphabetCursor *cursor = (AlphabetCursor *)base;
    cursor->symbol += ab_utf8_byte_count(cursor->symbol);
    ++cursor->rowid;
    return SQLITE_OK;
}

static int alphabetTableEof(sqlite3_vtab_cursor *base) {
    AlphabetCursor *cursor = (AlphabetCursor *)base;
    return cursor->symbol[0] == '\0';
}

static int alphabetTableColumn(
    sqlite3_vtab_cursor *base, sqlite3_context *ctx, int column
) {
    AlphabetCursor *cursor = (AlphabetCursor *)base;
    if (column == 0) {
        sqlite3_result_text(
            ctx, cursor->symbol, ab_utf8_byte_count(cursor->symbol), SQLITE_STATIC
        );
    } else if (cursor->argument) {
        sqlite3_result_value(ctx, cursor->argument);
    } else if (((AlphabetTable *)base->pVtab)->isDigits) {
        sqlite3_result_int(ctx, 10);
    } else {
        sqlite3_result_text(ctx, "en", 2, SQLITE_STATIC);
    }
    return SQLITE_OK;
}

static int alphabetTableRowid(sqlite3_vtab_cursor *base, sqlite3_int64 *rowid) {
    *rowid = ((AlphabetCursor *)base)->rowid;
    return SQLITE_OK;
}

/* Both names are read-only, eponymous-only tables. */
static const sqlite3_module alphabetTableModule = {
    .iVersion = 1,
    .xCreate = 0,
    .xConnect = alphabetTableConnect,
    .xBestIndex = alphabetTableBestIndex,
    .xDisconnect = alphabetTableDisconnect,
    .xOpen = alphabetTableOpen,
    .xClose = alphabetTableClose,
    .xFilter = alphabetTableFilter,
    .xNext = alphabetTableNext,
    .xEof = alphabetTableEof,
    .xColumn = alphabetTableColumn,
    .xRowid = alphabetTableRowid
};

#endif /* SQLITE_OMIT_VIRTUALTABLE */

/*
** Register the extension's SQL function and virtual tables.
**
** Three fixed arities let SQLite reject alpha_string() calls with zero
** arguments or more than three arguments.
*/
static int alphabetInit(sqlite3 *db) {
    static const int flags = SQLITE_UTF8 | SQLITE_DETERMINISTIC | SQLITE_INNOCUOUS;
    int rc = SQLITE_OK;

    if (rc == SQLITE_OK) {
        rc = sqlite3_create_function(
            db, "alpha_string", 1, flags, 0,
            alphabetStringFunc, 0, 0
        );
    }

    if (rc == SQLITE_OK) {
        rc = sqlite3_create_function(
            db, "alpha_string", 2, flags, 0,
            alphabetStringFunc, 0, 0
        );
    }

    if (rc == SQLITE_OK) {
        rc = sqlite3_create_function(
            db, "alpha_string", 3, flags, 0,
            alphabetStringFunc, 0, 0
        );
    }

#ifndef SQLITE_OMIT_VIRTUALTABLE
    if (rc == SQLITE_OK) {
        rc = sqlite3_create_module(db, "letters", &alphabetTableModule, 0);
    }
    if (rc == SQLITE_OK) {
        rc = sqlite3_create_module(db, "digits", &alphabetTableModule, 0);
    }
#endif

    return rc;
}


#ifdef SQLITE_CORE

int sqlite3AlphabetInit(sqlite3 *db) {
    return alphabetInit(db);
}

#else

# if defined(_WIN32)
__declspec(dllexport)
# endif
int sqlite3_alphabet_init(
    sqlite3 *db,
    char **pzErrMsg,
    const sqlite3_api_routines *pApi
) {
    SQLITE_EXTENSION_INIT2(pApi);
    (void)pzErrMsg;  /* Unused parameter */
    return alphabetInit(db);
}

#endif /* SQLITE_CORE */
