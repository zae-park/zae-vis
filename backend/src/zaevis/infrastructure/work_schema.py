"""Frozen project, task and handoff migration v6."""

WORK_V6 = (
    """
    CREATE TABLE project_state (
        workspace_id TEXT NOT NULL,
        project_id TEXT NOT NULL,
        objective TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('active', 'archived')),
        revision INTEGER NOT NULL CHECK (revision > 0),
        decisions TEXT NOT NULL,
        PRIMARY KEY (workspace_id, project_id),
        FOREIGN KEY (workspace_id, project_id) REFERENCES project(workspace_id, id)
    ) STRICT
    """,
    """
    CREATE TABLE work_task (
        id TEXT PRIMARY KEY NOT NULL,
        workspace_id TEXT NOT NULL,
        project_id TEXT NOT NULL,
        current_revision INTEGER NOT NULL CHECK (current_revision > 0),
        UNIQUE (workspace_id, project_id, id),
        FOREIGN KEY (workspace_id, project_id) REFERENCES project_state(workspace_id, project_id),
        FOREIGN KEY (id, current_revision) REFERENCES task_revision(task_id, revision)
            DEFERRABLE INITIALLY DEFERRED
    ) STRICT
    """,
    """
    CREATE TABLE task_revision (
        task_id TEXT NOT NULL REFERENCES work_task(id),
        revision INTEGER NOT NULL CHECK (revision > 0),
        status TEXT NOT NULL CHECK (
            status IN ('proposed', 'ready', 'in_progress', 'blocked', 'completed', 'cancelled')
        ),
        owner_id TEXT,
        lease_until TEXT,
        fence INTEGER NOT NULL CHECK (fence >= 0),
        details TEXT NOT NULL,
        PRIMARY KEY (task_id, revision),
        CHECK ((status = 'in_progress') = (owner_id IS NOT NULL)),
        CHECK ((status = 'in_progress') = (lease_until IS NOT NULL)),
        CHECK (status <> 'in_progress' OR fence > 0)
    ) STRICT
    """,
    """
    CREATE TABLE task_checkpoint (
        id TEXT PRIMARY KEY NOT NULL,
        task_id TEXT NOT NULL,
        task_revision INTEGER NOT NULL,
        created_by TEXT NOT NULL,
        notes TEXT NOT NULL,
        UNIQUE (task_id, task_revision, id),
        FOREIGN KEY (task_id, task_revision) REFERENCES task_revision(task_id, revision)
    ) STRICT
    """,
    """
    CREATE TABLE task_handoff (
        id TEXT PRIMARY KEY NOT NULL,
        task_id TEXT NOT NULL,
        expected_revision INTEGER NOT NULL,
        checkpoint_id TEXT NOT NULL,
        source_id TEXT NOT NULL,
        target_id TEXT NOT NULL CHECK (target_id <> source_id),
        fence INTEGER NOT NULL CHECK (fence > 0),
        expires_at TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('offered', 'accepted', 'rejected', 'expired', 'revoked')),
        accepted_revision INTEGER,
        accepted_checkpoint_id TEXT,
        CHECK ((status = 'accepted') = (accepted_checkpoint_id IS NOT NULL)),
        CHECK ((status = 'accepted') = (accepted_revision IS NOT NULL)),
        CHECK (accepted_revision IS NULL OR accepted_revision = expected_revision + 1),
        FOREIGN KEY (task_id, expected_revision, checkpoint_id)
            REFERENCES task_checkpoint(task_id, task_revision, id),
        FOREIGN KEY (task_id, accepted_revision, accepted_checkpoint_id)
            REFERENCES task_checkpoint(task_id, task_revision, id)
    ) STRICT
    """,
    """
    CREATE TRIGGER task_pointer_transition BEFORE UPDATE ON work_task
    WHEN NEW.id IS NOT OLD.id OR NEW.workspace_id IS NOT OLD.workspace_id
        OR NEW.project_id IS NOT OLD.project_id OR NEW.current_revision <> OLD.current_revision + 1
    BEGIN SELECT RAISE(ABORT, 'invalid task pointer transition'); END
    """,
    """
    CREATE TRIGGER handoff_transition BEFORE UPDATE ON task_handoff
    WHEN OLD.status <> 'offered' OR NEW.status = 'offered'
        OR NEW.id IS NOT OLD.id OR NEW.task_id IS NOT OLD.task_id
        OR NEW.expected_revision IS NOT OLD.expected_revision OR NEW.checkpoint_id IS NOT OLD.checkpoint_id
        OR NEW.source_id IS NOT OLD.source_id OR NEW.target_id IS NOT OLD.target_id
        OR NEW.fence IS NOT OLD.fence OR NEW.expires_at IS NOT OLD.expires_at
    BEGIN SELECT RAISE(ABORT, 'invalid handoff transition'); END
    """,
    *(
        f"""CREATE TRIGGER {table}_insert_once BEFORE INSERT ON {table}
        WHEN EXISTS (SELECT 1 FROM {table} WHERE {key})
        BEGIN SELECT RAISE(ABORT, 'work identity already exists'); END"""
        for table, key in (
            ("project_state", "workspace_id = NEW.workspace_id AND project_id = NEW.project_id"),
            ("work_task", "id = NEW.id"),
            ("task_revision", "task_id = NEW.task_id AND revision = NEW.revision"),
            ("task_checkpoint", "id = NEW.id"),
            ("task_handoff", "id = NEW.id"),
        )
    ),
    *(
        f"""CREATE TRIGGER {table}_{operation.lower()} BEFORE {operation} ON {table}
        BEGIN SELECT RAISE(ABORT, 'immutable work history'); END"""
        for table in ("work_task", "task_revision", "task_checkpoint", "task_handoff")
        for operation in ("UPDATE", "DELETE")
        if operation == "DELETE" or table in {"task_revision", "task_checkpoint"}
    ),
)
