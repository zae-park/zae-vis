// Phase 0 disposable storage experiment, not the production domain schema.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

function open(path: string) {
  const db = new DatabaseSync(path);
  db.exec('PRAGMA foreign_keys=ON; PRAGMA busy_timeout=2000;');
  return db;
}
function fixture(db: DatabaseSync) {
  db.exec(`
    PRAGMA journal_mode=WAL;
    CREATE TABLE events (id TEXT PRIMARY KEY, payload TEXT NOT NULL) STRICT;
    CREATE TABLE tasks (id TEXT PRIMARY KEY, owner TEXT NOT NULL, revision INTEGER NOT NULL CHECK (revision > 0)) STRICT;
    CREATE TABLE checkpoints (task_id TEXT REFERENCES tasks(id), revision INTEGER, owner TEXT NOT NULL,
      PRIMARY KEY (task_id, revision)) STRICT;
    CREATE TABLE handoffs (id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id),
      expected_revision INTEGER NOT NULL, target TEXT NOT NULL,
      status TEXT NOT NULL CHECK (status IN ('offered','accepted'))) STRICT;
    INSERT INTO tasks VALUES ('task-1', 'agent-a', 1);
    INSERT INTO checkpoints VALUES ('task-1', 1, 'agent-a');
    INSERT INTO handoffs VALUES ('h-1','task-1',1,'agent-b','offered');
    INSERT INTO handoffs VALUES ('h-2','task-1',1,'agent-c','offered');
  `);
}
function transaction<T>(db: DatabaseSync, run: () => T): T {
  db.exec('BEGIN IMMEDIATE');
  try { const value = run(); db.exec('COMMIT'); return value; }
  catch (error) { db.exec('ROLLBACK'); throw error; }
}
function ingest(db: DatabaseSync, id: string, payload: string) {
  return transaction(db, () => {
    const prior = db.prepare('SELECT payload FROM events WHERE id=?').get(id);
    if (prior) {
      if (prior.payload !== payload) throw new Error('idempotency conflict');
      return false;
    }
    db.prepare('INSERT INTO events VALUES (?,?)').run(id,payload);
    return true;
  });
}
function accept(db: DatabaseSync, id: string, actor: string, fail = false) {
  return transaction(db, () => {
    const h = db.prepare('SELECT * FROM handoffs WHERE id=?').get(id);
    if (!h || h.target !== actor) throw new Error('wrong actor');
    if (h.status === 'accepted') return false;
    const updated = db.prepare('UPDATE tasks SET owner=?, revision=revision+1 WHERE id=? AND revision=?')
      .run(actor,h.task_id,h.expected_revision);
    if (updated.changes !== 1) throw new Error('stale revision');
    db.prepare('INSERT INTO checkpoints SELECT id,revision,owner FROM tasks WHERE id=?').run(h.task_id);
    if (fail) throw new Error('simulated failure');
    db.prepare("UPDATE handoffs SET status='accepted' WHERE id=?").run(id);
    return true;
  });
}
function task(db: DatabaseSync) {
  return { ...db.prepare("SELECT owner,revision FROM tasks WHERE id='task-1'").get() };
}

test('v2 storage spike: event replays are idempotent, divergent payload rejected', () => {
  const db = open(':memory:');
  try {
    fixture(db);
    assert.equal(ingest(db,'e-1','synthetic'),true);
    assert.equal(ingest(db,'e-1','synthetic'),false);
    assert.throws(() => ingest(db,'e-1','changed'),/idempotency conflict/);
    assert.equal(db.prepare('SELECT count(*) AS n FROM events').get()?.n,1);
  } finally { db.close(); }
});

test('v2 storage spike: atomic handoff, retry and stale update across connections', () => {
  const dir = mkdtempSync(join(tmpdir(),'zaevis-spike-'));
  const path = join(dir,'state.db');
  const a = open(path);
  const b = open(path);
  try {
    fixture(a);
    assert.throws(() => accept(a,'h-1','agent-c'),/wrong actor/);
    assert.throws(() => accept(a,'h-1','agent-b',true),/simulated failure/);
    assert.deepEqual(task(b),{owner:'agent-a',revision:1});
    assert.equal(b.prepare('SELECT count(*) AS n FROM checkpoints').get()?.n,1);
    assert.equal(b.prepare("SELECT status FROM handoffs WHERE id='h-1'").get()?.status,'offered');
    assert.equal(accept(b,'h-1','agent-b'),true);
    assert.equal(accept(a,'h-1','agent-b'),false);
    assert.throws(() => accept(a,'h-2','agent-c'),/stale revision/);
    assert.deepEqual(task(a),{owner:'agent-b',revision:2});
    assert.equal(a.prepare('SELECT count(*) AS n FROM checkpoints').get()?.n,2);
  } finally { b.close(); a.close(); rmSync(dir,{recursive:true,force:true}); }
});

test('v2 storage spike: persistence after reopen and consistent database backup', () => {
  const dir = mkdtempSync(join(tmpdir(),'zaevis-spike-'));
  const path = join(dir,'state.db');
  const backup = join(dir,'backup.db');
  let db = open(path);
  try {
    fixture(db);
    ingest(db,'e-1','synthetic');
    accept(db,'h-1','agent-b');
    db.prepare('VACUUM INTO ?').run(backup);
    db.close(); db = open(path);
    assert.deepEqual(task(db),{owner:'agent-b',revision:2});
    const restored = open(backup);
    try {
      assert.deepEqual(task(restored),task(db));
      assert.equal(restored.prepare('SELECT payload FROM events WHERE id=?').get('e-1')?.payload,'synthetic');
      assert.equal(restored.prepare('PRAGMA integrity_check').get()?.integrity_check,'ok');
      assert.equal(restored.prepare('PRAGMA foreign_key_check').all().length,0);
    } finally { restored.close(); }
  } finally { db.close(); rmSync(dir,{recursive:true,force:true}); }
});
