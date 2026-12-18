"""Atomic additive activation and append-only execution evidence."""

ACTIVATION_V11 = (
    """
    CREATE TABLE evolution_executable (
        workspace_id TEXT NOT NULL, id TEXT NOT NULL, proposal_id TEXT NOT NULL, body TEXT NOT NULL,
        PRIMARY KEY(workspace_id,id),
        FOREIGN KEY(workspace_id,proposal_id) REFERENCES evolution_proposal(workspace_id,id)
    ) STRICT
    """,
    """
    CREATE TABLE evolution_execution_approval (
        workspace_id TEXT NOT NULL, id TEXT NOT NULL, body TEXT NOT NULL,
        PRIMARY KEY(workspace_id,id),
        FOREIGN KEY(workspace_id,id) REFERENCES evolution_executable(workspace_id,id)
    ) STRICT
    """,
    """
    CREATE TABLE evolution_execution_event (
        workspace_id TEXT NOT NULL, id TEXT NOT NULL,
        stage TEXT NOT NULL CHECK(stage IN ('planned','running','validated','applied')),
        from_revision INTEGER NOT NULL, to_revision INTEGER NOT NULL CHECK(to_revision=from_revision+1),
        body TEXT NOT NULL,
        PRIMARY KEY(workspace_id,id,stage),
        FOREIGN KEY(workspace_id,id) REFERENCES evolution_executable(workspace_id,id)
    ) STRICT
    """,
    """
    CREATE TABLE evolution_enabled_schema (
        workspace_id TEXT NOT NULL, type_id TEXT NOT NULL, version INTEGER NOT NULL,
        plan_id TEXT NOT NULL, registry_revision INTEGER NOT NULL,
        PRIMARY KEY(workspace_id,type_id,version),
        FOREIGN KEY(workspace_id,type_id,version) REFERENCES evolution_schema(workspace_id,type_id,version),
        FOREIGN KEY(workspace_id,plan_id) REFERENCES evolution_execution_approval(workspace_id,id),
        FOREIGN KEY(workspace_id,registry_revision) REFERENCES evolution_registry(workspace_id,revision)
    ) STRICT
    """,
    """
    CREATE UNIQUE INDEX evolution_one_activation_per_revision ON evolution_execution_event(workspace_id,to_revision)
    WHERE stage='applied'
    """,
    """
    CREATE TRIGGER evolution_execution_order BEFORE INSERT ON evolution_execution_event
    WHEN NEW.stage!='planned' AND (
        NOT EXISTS (SELECT 1 FROM evolution_execution_approval a WHERE a.workspace_id=NEW.workspace_id AND a.id=NEW.id)
        OR NOT EXISTS (
            SELECT 1 FROM evolution_execution_event e WHERE e.workspace_id=NEW.workspace_id AND e.id=NEW.id
            AND e.from_revision=NEW.from_revision AND e.to_revision=NEW.to_revision
            AND e.stage=CASE NEW.stage WHEN 'running' THEN 'planned' WHEN 'validated' THEN 'running' ELSE 'validated' END
        )
    )
    BEGIN SELECT RAISE(ABORT, 'invalid activation event order'); END
    """,
    "DROP TRIGGER evolution_active_registry_update",
    """
    CREATE TRIGGER evolution_active_registry_update BEFORE UPDATE ON evolution_active_registry
    WHEN NEW.workspace_id != OLD.workspace_id OR NEW.revision != OLD.revision+1 OR NOT EXISTS (
        SELECT 1 FROM evolution_execution_event e JOIN evolution_execution_approval a USING(workspace_id,id)
        WHERE e.workspace_id=OLD.workspace_id AND e.stage='applied'
          AND e.from_revision=OLD.revision AND e.to_revision=NEW.revision
    )
    BEGIN SELECT RAISE(ABORT, 'immutable evolution record except approved activation'); END
    """,
    *(
        f"""CREATE TRIGGER {table}_insert_once BEFORE INSERT ON {table}
        WHEN EXISTS (SELECT 1 FROM {table} WHERE workspace_id=NEW.workspace_id AND {key})
        BEGIN SELECT RAISE(ABORT, 'immutable activation record'); END"""
        for table, key in (
            ("evolution_executable", "id=NEW.id"),
            ("evolution_execution_approval", "id=NEW.id"),
            ("evolution_execution_event", "id=NEW.id AND stage=NEW.stage"),
            ("evolution_enabled_schema", "type_id=NEW.type_id AND version=NEW.version"),
        )
    ),
    *(
        f"""CREATE TRIGGER {table}_{kind.lower()} BEFORE {kind} ON {table}
        BEGIN SELECT RAISE(ABORT, 'immutable activation record'); END"""
        for table in ("evolution_executable", "evolution_execution_approval", "evolution_execution_event",
                      "evolution_enabled_schema")
        for kind in ("UPDATE", "DELETE")
    ),
)
