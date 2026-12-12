"""SQLite connections, schema initialization, and transaction boundaries."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

import click
from flask import current_app, g
from flask.cli import with_appcontext


MAIN_DATABASE_ID = 0x494E5654
DEMO_DATABASE_ID = 0x494E5644
SCHEMA = Path(__file__).with_name("schema.sql")


def connect(path, *, existing=False):
    location = Path(path).resolve()
    target = location.as_uri() + "?mode=rw" if existing else location
    db = sqlite3.connect(target, uri=existing, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"], existing=True)
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@contextmanager
def write_transaction(db):
    """Take the writer lock before reading stock or deciding whether a write is valid."""
    db.execute("BEGIN IMMEDIATE")
    with db:
        yield


def database_id(db):
    return db.execute("PRAGMA application_id").fetchone()[0]


def initialize(db, identity=MAIN_DATABASE_ID):
    current_id = database_id(db)
    if current_id == identity:
        return
    tables = db.execute("SELECT name FROM sqlite_schema WHERE type = 'table'").fetchall()
    if current_id != 0 or tables:
        raise ValueError("This file is already used by another database.")
    schema = SCHEMA.read_text(encoding="utf-8")
    with db:
        db.executescript(f"""
            BEGIN IMMEDIATE;
            {schema}
            PRAGMA application_id = {identity:d};
            COMMIT;
        """)


@click.command("init-db")
@with_appcontext
def init_db_command():
    """Initialize the selected empty inventory database."""
    path = Path(current_app.config["DATABASE"])
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open_database(path) as db:
            initialize(db)
    except (OSError, ValueError, sqlite3.Error) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Inventory database ready at {path}")


@contextmanager
def open_database(path, *, existing=False):
    db = connect(path, existing=existing)
    try:
        yield db
    finally:
        db.close()


def init_app(app):
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
