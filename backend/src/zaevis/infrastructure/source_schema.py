"""Append-only source decisions. Published migrations remain intact."""

SOURCE_V8 = (
    """
    CREATE TABLE source_decision (
        id TEXT PRIMARY KEY NOT NULL,
        event_id TEXT UNIQUE REFERENCES event(id),
        artifact_version_id TEXT UNIQUE REFERENCES artifact_version(id),
        replacement_event_id TEXT REFERENCES event(id),
        replacement_version_id TEXT REFERENCES artifact_version(id),
        actor_id TEXT NOT NULL,
        recorded_at TEXT NOT NULL,
        CHECK ((event_id IS NULL) <> (artifact_version_id IS NULL)),
        CHECK (replacement_event_id IS NULL OR replacement_version_id IS NULL),
        CHECK (event_id IS NOT replacement_event_id OR event_id IS NULL),
        CHECK (artifact_version_id IS NOT replacement_version_id OR artifact_version_id IS NULL)
    ) STRICT
    """,
    """
    CREATE TRIGGER source_decision_insert_once BEFORE INSERT ON source_decision
    WHEN EXISTS (SELECT 1 FROM source_decision WHERE id = NEW.id OR event_id = NEW.event_id
                 OR artifact_version_id = NEW.artifact_version_id)
    BEGIN SELECT RAISE(ABORT, 'immutable source decision'); END
    """,
    """
    CREATE TRIGGER source_decision_replacement_scope BEFORE INSERT ON source_decision
    WHEN (NEW.replacement_event_id IS NOT NULL OR NEW.replacement_version_id IS NOT NULL)
         AND NOT EXISTS (
            SELECT 1 FROM (
                SELECT workspace_id, project_id FROM event WHERE id = NEW.event_id
                UNION ALL
                SELECT a.workspace_id, a.project_id FROM artifact_version v
                JOIN artifact a ON a.id = v.artifact_id WHERE v.id = NEW.artifact_version_id
            ) target JOIN (
                SELECT workspace_id, project_id FROM event WHERE id = NEW.replacement_event_id
                UNION ALL
                SELECT a.workspace_id, a.project_id FROM artifact_version v
                JOIN artifact a ON a.id = v.artifact_id WHERE v.id = NEW.replacement_version_id
            ) replacement ON replacement.workspace_id = target.workspace_id
                         AND replacement.project_id IS target.project_id
         )
    BEGIN SELECT RAISE(ABORT, 'replacement outside source scope'); END
    """,
    *(
        f"""CREATE TRIGGER source_decision_{operation.lower()}
        BEFORE {operation} ON source_decision
        BEGIN SELECT RAISE(ABORT, 'immutable source decision'); END"""
        for operation in ("UPDATE", "DELETE")
    ),
)
