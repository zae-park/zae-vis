"""Frozen SQL statements for evidence migration v3."""

EVIDENCE_V3 = (
    """
    CREATE TABLE event (
        id TEXT PRIMARY KEY NOT NULL,
        workspace_id TEXT NOT NULL REFERENCES workspace(id),
        project_id TEXT,
        source_instance TEXT NOT NULL,
        external_id TEXT NOT NULL,
        event_kind TEXT NOT NULL,
        occurred_at TEXT NOT NULL,
        recorded_at TEXT NOT NULL,
        payload_ref TEXT NOT NULL,
        payload_hash TEXT NOT NULL,
        redaction TEXT,
        UNIQUE (workspace_id, source_instance, external_id),
        FOREIGN KEY (workspace_id, project_id) REFERENCES project(workspace_id, id)
    ) STRICT
    """,
    """
    CREATE TABLE artifact (
        id TEXT PRIMARY KEY NOT NULL,
        workspace_id TEXT NOT NULL REFERENCES workspace(id),
        project_id TEXT,
        FOREIGN KEY (workspace_id, project_id) REFERENCES project(workspace_id, id)
    ) STRICT
    """,
    """
    CREATE TABLE artifact_version (
        id TEXT PRIMARY KEY NOT NULL,
        artifact_id TEXT NOT NULL REFERENCES artifact(id),
        digest TEXT NOT NULL,
        media_type TEXT NOT NULL,
        storage_ref TEXT NOT NULL
    ) STRICT
    """,
    """
    CREATE TABLE artifact_version_source (
        version_id TEXT NOT NULL REFERENCES artifact_version(id)
            DEFERRABLE INITIALLY DEFERRED,
        position INTEGER NOT NULL,
        locator TEXT NOT NULL,
        observed_hash TEXT NOT NULL,
        event_id TEXT REFERENCES event(id),
        artifact_version_id TEXT REFERENCES artifact_version(id),
        PRIMARY KEY (version_id, position),
        CHECK ((event_id IS NULL) <> (artifact_version_id IS NULL))
    ) STRICT
    """,
    """
    CREATE TRIGGER evidence_event_insert_once BEFORE INSERT ON event
    WHEN EXISTS (
        SELECT 1 FROM event WHERE id = NEW.id OR (
            workspace_id = NEW.workspace_id AND source_instance = NEW.source_instance
            AND external_id = NEW.external_id
        )
    )
    BEGIN SELECT RAISE(ABORT, 'event already exists'); END
    """,
    """
    CREATE TRIGGER evidence_artifact_insert_once BEFORE INSERT ON artifact
    WHEN EXISTS (SELECT 1 FROM artifact WHERE id = NEW.id)
    BEGIN SELECT RAISE(ABORT, 'artifact already exists'); END
    """,
    """
    CREATE TRIGGER evidence_version_insert_once BEFORE INSERT ON artifact_version
    WHEN EXISTS (SELECT 1 FROM artifact_version WHERE id = NEW.id)
    BEGIN SELECT RAISE(ABORT, 'artifact version already exists'); END
    """,
    """
    CREATE TRIGGER evidence_source_sealed BEFORE INSERT ON artifact_version_source
    WHEN EXISTS (SELECT 1 FROM artifact_version WHERE id = NEW.version_id)
    BEGIN SELECT RAISE(ABORT, 'artifact provenance sealed'); END
    """,
    """
    CREATE TRIGGER evidence_version_scope BEFORE INSERT ON artifact_version
    WHEN EXISTS (
        SELECT 1
        FROM artifact_version_source AS s
        JOIN artifact AS owner ON owner.id = NEW.artifact_id
        LEFT JOIN event AS e ON e.id = s.event_id
        LEFT JOIN artifact_version AS v ON v.id = s.artifact_version_id
        LEFT JOIN artifact AS a ON a.id = v.artifact_id
        WHERE s.version_id = NEW.id AND (
            coalesce(e.workspace_id, a.workspace_id) IS NOT owner.workspace_id
            OR (coalesce(e.project_id, a.project_id) IS NOT NULL
                AND coalesce(e.project_id, a.project_id) IS NOT owner.project_id)
        )
    )
    BEGIN SELECT RAISE(ABORT, 'source outside artifact scope'); END
    """,
    *(
        f"""CREATE TRIGGER evidence_{table}_{operation.lower()}
        BEFORE {operation} ON {table}
        BEGIN SELECT RAISE(ABORT, 'immutable evidence'); END"""
        for table in ("event", "artifact", "artifact_version", "artifact_version_source")
        for operation in ("UPDATE", "DELETE")
    ),
)
