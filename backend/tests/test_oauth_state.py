import sqlite3

from app.services.oauth_state import STATE_TTL_S, consume_state, create_state


def test_state_is_random_and_bound_to_org_and_creator(conn: sqlite3.Connection) -> None:
    a, nonce_a = create_state(conn, 1, 7, 1000.0)
    b, _ = create_state(conn, 1, 7, 1000.0)
    assert a != b and len(a) >= 32
    assert consume_state(conn, a, nonce_a, 1001.0) == (1, 7)


def test_state_is_single_use(conn: sqlite3.Connection) -> None:
    state, nonce = create_state(conn, 1, 7, 1000.0)
    assert consume_state(conn, state, nonce, 1001.0) == (1, 7)
    assert consume_state(conn, state, nonce, 1001.0) is None


def test_state_expires(conn: sqlite3.Connection) -> None:
    state, nonce = create_state(conn, 1, 7, 1000.0)
    assert consume_state(conn, state, nonce, 1000.0 + STATE_TTL_S + 1) is None


def test_state_needs_the_browser_nonce_and_is_used_up_by_a_wrong_one(
    conn: sqlite3.Connection,
) -> None:
    state, nonce = create_state(conn, 1, 7, 1000.0)
    assert consume_state(conn, state, None, 1001.0) is None
    assert consume_state(conn, state, nonce, 1001.0) is None
    state, _ = create_state(conn, 1, 7, 1000.0)
    assert consume_state(conn, state, "guess", 1001.0) is None


def test_unknown_state(conn: sqlite3.Connection) -> None:
    assert consume_state(conn, "nope", "x", 1.0) is None


def test_expired_rows_are_cleaned_up(conn: sqlite3.Connection) -> None:
    create_state(conn, 1, 7, 1000.0)
    create_state(conn, 1, 7, 5000.0)
    assert conn.execute("SELECT COUNT(*) FROM oauth_states").fetchone()[0] == 1
