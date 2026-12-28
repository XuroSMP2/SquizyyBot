"""SQLite-Speicher. Ein Prozess, ein Server: synchrone Zugriffe reichen."""

import json
import sqlite3

from . import env

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT, channel_id INTEGER, user_id INTEGER, kind TEXT,
    subject TEXT, claimed_by INTEGER, open INTEGER DEFAULT 1, created INTEGER);
CREATE TABLE IF NOT EXISTS birthdays (user_id INTEGER PRIMARY KEY, day INTEGER, month INTEGER, year INTEGER);
CREATE TABLE IF NOT EXISTS xp (user_id INTEGER PRIMARY KEY, xp INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS warnings (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, mod_id INTEGER, reason TEXT, created INTEGER);
CREATE TABLE IF NOT EXISTS commands (name TEXT PRIMARY KEY, response TEXT);
CREATE TABLE IF NOT EXISTS giveaways (
    id INTEGER PRIMARY KEY AUTOINCREMENT, channel_id INTEGER, message_id INTEGER, prize TEXT,
    winners INTEGER, ends INTEGER, done INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS entries (giveaway_id INTEGER, user_id INTEGER, PRIMARY KEY (giveaway_id, user_id));
CREATE TABLE IF NOT EXISTS whitelist (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, mc_name TEXT, status TEXT DEFAULT 'offen',
    created INTEGER);
"""

_conn: sqlite3.Connection | None = None


def conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        env.DATA_DIR.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(env.DATA_DIR / "bot.db", isolation_level=None)
        _conn.row_factory = sqlite3.Row
        _conn.executescript(SCHEMA)
    return _conn


def run(sql: str, *args) -> sqlite3.Cursor:
    return conn().execute(sql, args)


def all(sql: str, *args) -> list[sqlite3.Row]:
    return run(sql, *args).fetchall()


def one(sql: str, *args) -> sqlite3.Row | None:
    return run(sql, *args).fetchone()


def kv_get(key: str, default=None):
    row = one("SELECT value FROM kv WHERE key=?", key)
    return json.loads(row["value"]) if row else default


def kv_set(key: str, value) -> None:
    run("INSERT INTO kv VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        key, json.dumps(value))
