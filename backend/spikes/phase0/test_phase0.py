"""Disposable Phase 0 spike: synthetic data only, not production code."""
import hashlib
import sqlite3
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, ValidationError
from pydantic import BaseModel, ConfigDict, PositiveInt
from sqlalchemy import create_engine, text


class Package(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    schema_version: PositiveInt
    task_id: str
    revision: PositiveInt
    next_action: str


def test_package_roundtrip():
    raw = {'schema_version': 1, 'task_id': 'synthetic', 'revision': 2, 'next_action': 'test'}
    package = Package.model_validate(raw)
    assert Package.model_validate_json(package.model_dump_json()) == package
    with pytest.raises(ValueError):
        Package.model_validate({**raw, 'actor_grant': 'admin'})
    with pytest.raises(ValueError):
        Package.model_validate({**raw, 'revision': '2'})


def test_schema_evolution():
    v1 = {'type': 'object', 'required': ['metric'], 'properties': {'metric': {'type': 'string'}}, 'additionalProperties': False}
    v2 = {**v1, 'properties': {**v1['properties'], 'dataset_ref': {'type': ['string', 'null']}}}
    old = {'metric': 'accuracy'}
    Draft202012Validator(v1).validate(old)
    view = {**old, 'dataset_ref': None}
    Draft202012Validator(v2).validate(view)
    assert old == {'metric': 'accuracy'}
    with pytest.raises(ValidationError):
        Draft202012Validator(v2).validate({'metric': 5})


def test_import_and_transaction(tmp_path: Path):
    source = tmp_path / 'legacy.md'
    source.write_text('synthetic record', encoding='utf-8')
    original = source.read_bytes()
    digest = hashlib.sha256(original).hexdigest()
    db = tmp_path / 'state.db'
    engine = create_engine(f'sqlite:///{db.as_posix()}')
    try:
        with engine.begin() as conn:
            conn.execute(text('CREATE TABLE events (id TEXT PRIMARY KEY, digest TEXT NOT NULL)'))
            conn.execute(text('CREATE TABLE tasks (id TEXT PRIMARY KEY, owner TEXT, revision INTEGER)'))
            conn.execute(text("INSERT INTO tasks VALUES ('t','a',1)"))
        for _ in range(2):
            with engine.begin() as conn:
                conn.execute(text('INSERT INTO events VALUES (:id,:digest) ON CONFLICT(id) DO NOTHING'), {'id': 'fixture', 'digest': digest})
        with pytest.raises(RuntimeError):
            with engine.begin() as conn:
                conn.execute(text("UPDATE tasks SET owner='b',revision=2 WHERE id='t' AND revision=1"))
                raise RuntimeError('rollback')
        with engine.begin() as conn:
            assert conn.execute(text('SELECT count(*) FROM events')).scalar_one() == 1
            assert tuple(conn.execute(text('SELECT owner,revision FROM tasks')).one()) == ('a', 1)
            assert conn.execute(text("UPDATE tasks SET owner='b',revision=2 WHERE id='t' AND revision=1")).rowcount == 1
            assert conn.execute(text("UPDATE tasks SET owner='c',revision=2 WHERE id='t' AND revision=1")).rowcount == 0
        assert source.read_bytes() == original
    finally:
        engine.dispose()
    with sqlite3.connect(db) as src, sqlite3.connect(tmp_path / 'backup.db') as dst:
        src.backup(dst)
        assert dst.execute('PRAGMA integrity_check').fetchone() == ('ok',)
        assert dst.execute('SELECT owner,revision FROM tasks').fetchone() == ('b', 2)
