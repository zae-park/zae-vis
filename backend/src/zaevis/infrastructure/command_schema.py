"""Frozen command, audit and outbox migration v7."""

COMMAND_V7 = (
    """
    CREATE TABLE command_receipt (
        id TEXT PRIMARY KEY NOT NULL,
        actor_id TEXT NOT NULL,
        workspace_id TEXT NOT NULL,
        project_id TEXT NOT NULL,
        task_id TEXT NOT NULL,
        operation TEXT NOT NULL,
        request_key TEXT NOT NULL,
        request_hash TEXT NOT NULL,
        target_id TEXT NOT NULL,
        outcome TEXT NOT NULL,
        before_revision INTEGER,
        after_revision INTEGER,
        result_ref TEXT,
        aggregate_id TEXT,
        processed_at TEXT NOT NULL,
        UNIQUE (actor_id, workspace_id, project_id, task_id, operation, request_key)
    ) STRICT
    """,
    """
    CREATE TABLE command_audit (
        id TEXT PRIMARY KEY NOT NULL,
        receipt_id TEXT NOT NULL UNIQUE REFERENCES command_receipt(id),
        actor_id TEXT NOT NULL,
        workspace_id TEXT NOT NULL,
        project_id TEXT NOT NULL,
        task_id TEXT NOT NULL,
        operation TEXT NOT NULL,
        target_id TEXT NOT NULL,
        outcome TEXT NOT NULL,
        before_revision INTEGER,
        after_revision INTEGER,
        occurred_at TEXT NOT NULL
    ) STRICT
    """,
    """
    CREATE TABLE outbox_event (
        id TEXT PRIMARY KEY NOT NULL,
        receipt_id TEXT NOT NULL UNIQUE REFERENCES command_receipt(id),
        event_type TEXT NOT NULL,
        schema_version INTEGER NOT NULL CHECK (schema_version > 0),
        workspace_id TEXT NOT NULL,
        project_id TEXT NOT NULL,
        task_id TEXT NOT NULL,
        aggregate_id TEXT NOT NULL,
        aggregate_revision INTEGER,
        occurred_at TEXT NOT NULL,
        outcome TEXT NOT NULL,
        result_ref TEXT
    ) STRICT
    """,
    """
    CREATE TABLE outbox_delivery (
        event_id TEXT PRIMARY KEY NOT NULL REFERENCES outbox_event(id),
        available_at TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
        claim_token TEXT,
        lease_until TEXT,
        delivered_at TEXT
    ) STRICT
    """,
    """CREATE INDEX outbox_pending ON outbox_delivery(available_at, event_id)
       WHERE delivered_at IS NULL""",
    *(
        f"""CREATE TRIGGER {table}_insert_once BEFORE INSERT ON {table}
        WHEN EXISTS (SELECT 1 FROM {table} WHERE id = NEW.id{extra})
        BEGIN SELECT RAISE(ABORT, 'immutable command history'); END"""
        for table, extra in (
            ("command_receipt",
             (" OR (actor_id = NEW.actor_id AND workspace_id = NEW.workspace_id "
              "AND project_id = NEW.project_id AND task_id = NEW.task_id "
              "AND operation = NEW.operation AND request_key = NEW.request_key)")),
            ("command_audit", " OR receipt_id = NEW.receipt_id"),
            ("outbox_event", " OR receipt_id = NEW.receipt_id"),
        )
    ),
    *(
        f"""CREATE TRIGGER {table}_{operation.lower()} BEFORE {operation} ON {table}
        BEGIN SELECT RAISE(ABORT, 'immutable command history'); END"""
        for table in ("command_receipt", "command_audit", "outbox_event")
        for operation in ("UPDATE", "DELETE")
    ),
)
