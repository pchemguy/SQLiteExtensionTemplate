"""SQL contract for the virtual tables built into the active Python's SQLite."""

import sqlite3

import pytest

from .support import CYRILLIC, LATIN


@pytest.mark.parametrize(
    ("query", "column", "symbols"),
    [
        ("SELECT * FROM letters", "letter", LATIN),
        ("SELECT * FROM letters('ru')", "letter", CYRILLIC),
        ("SELECT * FROM digits", "digit", "0123456789"),
        ("SELECT * FROM digits(16)", "digit", "0123456789ABCDEF"),
    ],
)
def test_documented_queries(
    db: sqlite3.Connection, query: str, column: str, symbols: str
) -> None:
    result = db.execute(query)
    assert [field[0] for field in result.description] == [column]
    assert result.fetchall() == [(symbol,) for symbol in symbols]


def test_module_registration_is_per_connection(
    db: sqlite3.Connection, connection: sqlite3.Connection
) -> None:
    for conn in (db, connection):
        assert conn.execute(
            "SELECT name FROM pragma_module_list "
            "WHERE name IN ('letters', 'digits') ORDER BY name"
        ).fetchall() == [("digits",), ("letters",)]
        assert conn.execute(
            "SELECT (SELECT count(*) FROM letters), (SELECT count(*) FROM digits)"
        ).fetchone() == (52, 10)


@pytest.mark.parametrize(
    ("language", "symbols"),
    [("EN", LATIN), ("eNgLiSh", LATIN), ("RU", CYRILLIC), ("rUsSiAn", CYRILLIC)],
)
def test_letters_argument_and_hidden_column(
    db: sqlite3.Connection, language: str, symbols: str
) -> None:
    expected = [(i, symbol, language) for i, symbol in enumerate(symbols, 1)]
    for source in ("letters(?)", "letters WHERE language = ?"):
        assert db.execute(
            f"SELECT rowid, letter, language FROM {source} ORDER BY rowid", (language,)
        ).fetchall() == expected


@pytest.mark.parametrize(
    ("radix", "symbols"), [(10, "0123456789"), (16, "0123456789ABCDEF")]
)
def test_digits_argument_and_hidden_column(
    db: sqlite3.Connection, radix: int, symbols: str
) -> None:
    expected = [(i, symbol, radix) for i, symbol in enumerate(symbols, 1)]
    for source in ("digits(?)", "digits WHERE radix = ?"):
        assert db.execute(
            f"SELECT rowid, digit, radix FROM {source} ORDER BY rowid", (radix,)
        ).fetchall() == expected


def test_omitted_and_null_arguments(db: sqlite3.Connection) -> None:
    assert db.execute("SELECT DISTINCT language FROM letters()").fetchall() == [("en",)]
    assert db.execute("SELECT DISTINCT radix FROM digits()").fetchall() == [(10,)]
    assert db.execute("SELECT * FROM letters(?)", (None,)).fetchall() == []
    assert db.execute("SELECT * FROM digits(?)", (None,)).fetchall() == []


def test_correlated_arguments_restart_each_scan(db: sqlite3.Connection) -> None:
    rows = db.execute(
        """
        WITH settings(id, lang, base) AS (
            VALUES (1, 'ru', 16), (2, 'en', 10), (3, NULL, 16), (4, 'ru', 10)
        )
        SELECT s.id, l.letter, d.digit
        FROM letters(s.lang) AS l
        JOIN settings AS s
        JOIN digits(s.base) AS d
        WHERE l.rowid = 1 AND d.rowid = s.base
        ORDER BY s.id
        """
    ).fetchall()
    assert rows == [(1, CYRILLIC[0], "F"), (2, "A", "9"), (4, CYRILLIC[0], "9")]


def test_simultaneous_cursors_keep_their_own_position(db: sqlite3.Connection) -> None:
    latin = db.execute("SELECT letter FROM letters")
    russian = db.execute("SELECT letter FROM letters('ru')")
    assert latin.fetchone() == ("A",)
    assert russian.fetchmany(2) == [(CYRILLIC[0],), (CYRILLIC[1],)]
    assert latin.fetchone() == ("B",)
    assert russian.fetchone() == (CYRILLIC[2],)


@pytest.mark.parametrize("table", ["letters", "digits"])
def test_tables_are_read_only(db: sqlite3.Connection, table: str) -> None:
    with pytest.raises(sqlite3.OperationalError, match="may not be modified"):
        db.execute(f"DELETE FROM {table}")


def test_view_with_untrusted_schema(db: sqlite3.Connection) -> None:
    db.execute("PRAGMA trusted_schema = OFF")
    db.execute("CREATE VIEW hex_digits AS SELECT digit FROM digits(16)")
    assert db.execute("SELECT max(digit) FROM hex_digits").fetchone() == ("F",)


@pytest.mark.parametrize(
    ("query", "argument", "error"),
    [
        ("SELECT * FROM letters(?)", 1, "language must be text"),
        ("SELECT * FROM letters(?)", b"ru", "language must be text"),
        ("SELECT * FROM letters(?)", "de", "language must be en, English, ru, or Russian"),
        ("SELECT * FROM letters(?)", "ru\0extra", "language must be en, English, ru, or Russian"),
        ("SELECT * FROM digits(?)", "16", "radix must be an integer"),
        ("SELECT * FROM digits(?)", 16.0, "radix must be an integer"),
        ("SELECT * FROM digits(?)", 2, "radix must be 10 or 16"),
        ("SELECT * FROM digits(?)", 2**32 + 16, "radix must be 10 or 16"),
    ],
)
def test_invalid_arguments(
    db: sqlite3.Connection, query: str, argument: object, error: str
) -> None:
    with pytest.raises(sqlite3.OperationalError, match=error):
        db.execute(query, (argument,)).fetchall()


@pytest.mark.parametrize("table", ["letters", "digits"])
def test_only_one_argument_is_accepted(db: sqlite3.Connection, table: str) -> None:
    with pytest.raises(sqlite3.OperationalError, match="too many arguments"):
        db.execute(f"SELECT * FROM {table}(1, 2)").fetchall()
