"""Immutable workspace conceptual snapshots and records."""

EVOLUTION_V10 = (
    """
    CREATE TABLE evolution_schema (
        workspace_id TEXT NOT NULL REFERENCES workspace(id),
        type_id TEXT NOT NULL,
        version INTEGER NOT NULL CHECK (version > 0),
        body TEXT NOT NULL,
        PRIMARY KEY(workspace_id, type_id, version)
    ) STRICT
    """,
    """
    CREATE TABLE evolution_concept (
        workspace_id TEXT NOT NULL REFERENCES workspace(id),
        id TEXT NOT NULL,
        revision INTEGER NOT NULL CHECK (revision > 0),
        body TEXT NOT NULL,
        PRIMARY KEY(workspace_id, id, revision)
    ) STRICT
    """,
    """
    CREATE TABLE evolution_registry (
        workspace_id TEXT NOT NULL REFERENCES workspace(id),
        revision INTEGER NOT NULL CHECK (revision > 0),
        body TEXT NOT NULL,
        PRIMARY KEY(workspace_id, revision)
    ) STRICT
    """,
    """
    CREATE TABLE evolution_active_registry (
        workspace_id TEXT PRIMARY KEY NOT NULL,
        revision INTEGER NOT NULL,
        FOREIGN KEY(workspace_id, revision) REFERENCES evolution_registry(workspace_id, revision)
    ) STRICT
    """,
    """
    CREATE TABLE evolution_proposal (
        workspace_id TEXT NOT NULL REFERENCES workspace(id),
        id TEXT NOT NULL,
        body TEXT NOT NULL,
        PRIMARY KEY(workspace_id, id)
    ) STRICT
    """,
    """
    CREATE TABLE evolution_decision (
        workspace_id TEXT NOT NULL,
        id TEXT NOT NULL,
        body TEXT NOT NULL,
        PRIMARY KEY(workspace_id, id),
        FOREIGN KEY(workspace_id, id) REFERENCES evolution_proposal(workspace_id, id)
    ) STRICT
    """,
    """
    CREATE TABLE evolution_run (
        workspace_id TEXT NOT NULL,
        id TEXT NOT NULL,
        proposal_id TEXT NOT NULL,
        body TEXT NOT NULL,
        PRIMARY KEY(workspace_id, id),
        UNIQUE(workspace_id, proposal_id),
        FOREIGN KEY(workspace_id, proposal_id) REFERENCES evolution_decision(workspace_id, id)
    ) STRICT
    """,
    *(
        f"""CREATE TRIGGER {table}_insert_once BEFORE INSERT ON {table}
        WHEN EXISTS (SELECT 1 FROM {table} WHERE workspace_id = NEW.workspace_id {match})
        BEGIN SELECT RAISE(ABORT, 'immutable evolution record'); END"""
        for table, match in (
            ("evolution_schema", "AND type_id = NEW.type_id AND version = NEW.version"),
            ("evolution_concept", "AND id = NEW.id AND revision = NEW.revision"),
            ("evolution_registry", "AND revision = NEW.revision"),
            ("evolution_active_registry", ""),
            ("evolution_proposal", "AND id = NEW.id"),
            ("evolution_decision", "AND id = NEW.id"),
            ("evolution_run", "AND (id = NEW.id OR proposal_id = NEW.proposal_id)"),
        )
    ),
    *(
        f"""CREATE TRIGGER {table}_{operation.lower()} BEFORE {operation} ON {table}
        BEGIN SELECT RAISE(ABORT, 'immutable evolution record'); END"""
        for table in ("evolution_schema", "evolution_concept", "evolution_registry", "evolution_active_registry",
                      "evolution_proposal", "evolution_decision", "evolution_run")
        for operation in ("UPDATE", "DELETE")
    ),
)
