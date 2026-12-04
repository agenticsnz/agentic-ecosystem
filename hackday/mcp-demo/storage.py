"""SQLite-backed demo records. Each synchronous transaction completes before yielding."""

from collections.abc import MutableMapping
from contextlib import contextmanager
from functools import wraps
import json
import os
from pathlib import Path
import sqlite3


class Database:
    def __init__(self, organisation):
        self.directory = Path(os.environ.get("DEMO_DATA_DIR", Path(__file__).parent / ".data")).resolve()
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = self.directory / f"{organisation}.sqlite3"
        path.touch(mode=0o600, exist_ok=True)
        self.connection = sqlite3.connect(path, isolation_level=None)
        self.connection.execute("CREATE TABLE IF NOT EXISTS records "
                                "(bucket TEXT, id TEXT, value TEXT NOT NULL, PRIMARY KEY(bucket,id))")

    @contextmanager
    def transaction(self):
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.connection.commit()
        except BaseException:
            self.connection.rollback()
            raise

    def atomic(self, fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            with self.transaction():
                return fn(*args, **kwargs)
        return wrapped

    def records(self, name, initial=None, model=None):
        records = Records(self.connection, name, model)
        for key, value in (initial or {}).items():
            records.setdefault(key, value)
        return records


class Records(MutableMapping):
    def __init__(self, connection, bucket, model=None):
        self.db = connection
        self.bucket = bucket
        self.model = model

    def __getitem__(self, key):
        row = self.db.execute("SELECT value FROM records WHERE bucket=? AND id=?",
                              (self.bucket, json.dumps(key))).fetchone()
        if row is None:
            raise KeyError(key)
        return self.model.model_validate_json(row[0]) if self.model else json.loads(row[0])

    def __setitem__(self, key, value):
        data = value.model_dump_json() if self.model else json.dumps(value)
        self.db.execute("INSERT OR REPLACE INTO records VALUES (?,?,?)", (self.bucket, json.dumps(key), data))

    def __delitem__(self, key):
        if not self.db.execute("DELETE FROM records WHERE bucket=? AND id=?",
                               (self.bucket, json.dumps(key))).rowcount:
            raise KeyError(key)

    def __iter__(self):
        for row in self.db.execute("SELECT id FROM records WHERE bucket=?", (self.bucket,)).fetchall():
            key = json.loads(row[0])
            yield tuple(key) if isinstance(key, list) else key

    def __len__(self):
        return self.db.execute("SELECT count(*) FROM records WHERE bucket=?", (self.bucket,)).fetchone()[0]
