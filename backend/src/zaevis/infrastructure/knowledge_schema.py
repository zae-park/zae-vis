"""Frozen SQL statements for knowledge migration v4."""

KNOWLEDGE_V4 = (
    """
    CREATE TABLE knowledge_asset (
        id TEXT PRIMARY KEY NOT NULL,
        workspace_id TEXT NOT NULL REFERENCES workspace(id),
        project_id TEXT,
        type_id TEXT NOT NULL,
        current_revision INTEGER NOT NULL CHECK (current_revision > 0),
        lifecycle TEXT NOT NULL CHECK (lifecycle IN ('active', 'archived')),
        FOREIGN KEY (workspace_id, project_id) REFERENCES project(workspace_id, id),
        FOREIGN KEY (id, current_revision) REFERENCES knowledge_revision(asset_id, revision)
            DEFERRABLE INITIALLY DEFERRED
    ) STRICT
    """,
    """
    CREATE TABLE knowledge_proposal (
        id TEXT PRIMARY KEY NOT NULL,
        workspace_id TEXT NOT NULL REFERENCES workspace(id),
        project_id TEXT,
        operation TEXT NOT NULL CHECK (operation IN ('create', 'update', 'archive')),
        target_id TEXT REFERENCES knowledge_asset(id),
        expected_revision INTEGER,
        author_id TEXT NOT NULL,
        reason TEXT,
        type_id TEXT,
        schema_version INTEGER,
        payload TEXT,
        epistemic_state TEXT CHECK (epistemic_state IN ('asserted', 'inferred', 'disputed')),
        valid_from TEXT,
        valid_until TEXT,
        source_reliability TEXT,
        extraction_confidence REAL CHECK (extraction_confidence BETWEEN 0 AND 1),
        FOREIGN KEY (workspace_id, project_id) REFERENCES project(workspace_id, id),
        CHECK ((
            operation = 'create' AND target_id IS NULL AND expected_revision IS NULL
        ) OR (
            operation <> 'create' AND target_id IS NOT NULL
            AND expected_revision IS NOT NULL AND expected_revision > 0
        )),
        CHECK ((
            operation = 'archive' AND type_id IS NULL AND schema_version IS NULL
            AND payload IS NULL AND epistemic_state IS NULL
        ) OR (
            operation <> 'archive' AND type_id IS NOT NULL AND schema_version IS NOT NULL
            AND schema_version > 0 AND payload IS NOT NULL AND epistemic_state IS NOT NULL
        ))
    ) STRICT
    """,
    """
    CREATE TABLE knowledge_source (
        proposal_id TEXT NOT NULL REFERENCES knowledge_proposal(id)
            DEFERRABLE INITIALLY DEFERRED,
        position INTEGER NOT NULL CHECK (position >= 0),
        locator TEXT NOT NULL,
        observed_hash TEXT NOT NULL,
        event_id TEXT REFERENCES event(id),
        artifact_version_id TEXT REFERENCES artifact_version(id),
        PRIMARY KEY (proposal_id, position),
        CHECK ((event_id IS NULL) <> (artifact_version_id IS NULL))
    ) STRICT
    """,
    """
    CREATE TABLE knowledge_decision (
        proposal_id TEXT PRIMARY KEY NOT NULL REFERENCES knowledge_proposal(id),
        status TEXT NOT NULL CHECK (status IN ('approved', 'rejected', 'conflict', 'withdrawn')),
        actor_id TEXT NOT NULL,
        reviewed_at TEXT NOT NULL,
        support_confirmed INTEGER NOT NULL CHECK (support_confirmed IN (0, 1)),
        explanation TEXT,
        approved_asset_id TEXT REFERENCES knowledge_asset(id),
        CHECK ((status = 'approved') = (approved_asset_id IS NOT NULL)),
        CHECK (status = 'approved' OR support_confirmed = 0)
    ) STRICT
    """,
    """
    CREATE TABLE knowledge_revision (
        asset_id TEXT NOT NULL REFERENCES knowledge_asset(id),
        revision INTEGER NOT NULL CHECK (revision > 0),
        proposal_id TEXT NOT NULL UNIQUE REFERENCES knowledge_decision(proposal_id),
        PRIMARY KEY (asset_id, revision)
    ) STRICT
    """,
    """
    CREATE INDEX knowledge_current_scope ON knowledge_asset(workspace_id, project_id, type_id)
        WHERE lifecycle = 'active'
    """,
    """
    CREATE TRIGGER knowledge_asset_transition BEFORE UPDATE ON knowledge_asset
    WHEN NEW.id IS NOT OLD.id OR NEW.workspace_id IS NOT OLD.workspace_id
        OR NEW.project_id IS NOT OLD.project_id OR NEW.type_id IS NOT OLD.type_id
        OR OLD.lifecycle <> 'active'
        OR NOT (
            (NEW.lifecycle = 'active' AND NEW.current_revision = OLD.current_revision + 1)
            OR (NEW.lifecycle = 'archived' AND NEW.current_revision = OLD.current_revision)
        )
    BEGIN SELECT RAISE(ABORT, 'invalid asset transition'); END
    """,
    """
    CREATE TRIGGER knowledge_archive_approval BEFORE UPDATE OF lifecycle ON knowledge_asset
    WHEN NEW.lifecycle = 'archived' AND NOT EXISTS (
        SELECT 1 FROM knowledge_decision AS d
        JOIN knowledge_proposal AS p ON p.id = d.proposal_id
        WHERE d.status = 'approved' AND d.approved_asset_id = OLD.id
            AND p.operation = 'archive' AND p.target_id = OLD.id
            AND p.expected_revision = OLD.current_revision
            AND p.workspace_id = OLD.workspace_id AND p.project_id IS OLD.project_id
    )
    BEGIN SELECT RAISE(ABORT, 'archive requires matching approval'); END
    """,
    """
    CREATE TRIGGER knowledge_revision_approval BEFORE INSERT ON knowledge_revision
    WHEN NOT EXISTS (
        SELECT 1 FROM knowledge_decision AS d
        JOIN knowledge_proposal AS p ON p.id = d.proposal_id
        JOIN knowledge_asset AS a ON a.id = NEW.asset_id
        WHERE d.proposal_id = NEW.proposal_id AND d.status = 'approved'
            AND d.approved_asset_id = NEW.asset_id AND a.type_id = p.type_id
            AND a.workspace_id = p.workspace_id AND a.project_id IS p.project_id
            AND ((p.operation = 'create' AND NEW.revision = 1) OR (
                p.operation = 'update' AND p.target_id = NEW.asset_id
                AND NEW.revision = p.expected_revision + 1
            ))
    )
    BEGIN SELECT RAISE(ABORT, 'revision requires matching approval'); END
    """,
    """
    CREATE TRIGGER knowledge_sources_sealed BEFORE INSERT ON knowledge_source
    WHEN EXISTS (SELECT 1 FROM knowledge_proposal WHERE id = NEW.proposal_id)
    BEGIN SELECT RAISE(ABORT, 'knowledge sources sealed'); END
    """,
    """
    CREATE TRIGGER knowledge_proposal_evidence BEFORE INSERT ON knowledge_proposal
    WHEN (
        NEW.operation <> 'archive' AND NOT EXISTS (
            SELECT 1 FROM knowledge_source WHERE proposal_id = NEW.id
        )
    ) OR EXISTS (
        SELECT 1 FROM knowledge_source AS s
        LEFT JOIN event AS e ON e.id = s.event_id
        LEFT JOIN artifact_version AS v ON v.id = s.artifact_version_id
        LEFT JOIN artifact AS a ON a.id = v.artifact_id
        WHERE s.proposal_id = NEW.id AND (
            NEW.operation = 'archive'
            OR coalesce(e.workspace_id, a.workspace_id) IS NOT NEW.workspace_id
            OR (coalesce(e.project_id, a.project_id) IS NOT NULL
                AND coalesce(e.project_id, a.project_id) IS NOT NEW.project_id)
        )
    )
    BEGIN SELECT RAISE(ABORT, 'invalid knowledge evidence'); END
    """,
    *(
        f"""CREATE TRIGGER knowledge_{table.removeprefix("knowledge_")}_insert_once
        BEFORE INSERT ON {table}
        WHEN EXISTS (SELECT 1 FROM {table} WHERE {key})
        BEGIN SELECT RAISE(ABORT, 'knowledge identity already exists'); END"""
        for table, key in (
            ("knowledge_asset", "id = NEW.id"),
            ("knowledge_proposal", "id = NEW.id"),
            ("knowledge_decision", "proposal_id = NEW.proposal_id"),
            (
                "knowledge_revision",
                "(asset_id = NEW.asset_id AND revision = NEW.revision) OR proposal_id = NEW.proposal_id",
            ),
        )
    ),
    *(
        f"""CREATE TRIGGER {table}_{operation.lower()}
        BEFORE {operation} ON {table}
        BEGIN SELECT RAISE(ABORT, 'immutable knowledge history'); END"""
        for table in ("knowledge_proposal", "knowledge_decision", "knowledge_revision",
                      "knowledge_source", "knowledge_asset")
        for operation in ("UPDATE", "DELETE")
        if (table, operation) != ("knowledge_asset", "UPDATE")
    ),
)


KNOWLEDGE_V5 = (
    """
    CREATE TABLE knowledge_evidence_policy (
        proposal_id TEXT PRIMARY KEY NOT NULL REFERENCES knowledge_proposal(id)
            DEFERRABLE INITIALLY DEFERRED,
        evidence_change TEXT NOT NULL CHECK (evidence_change IN ('correct', 'withdraw'))
    ) STRICT
    """,
    """CREATE TRIGGER knowledge_evidence_policy_sealed BEFORE INSERT ON knowledge_evidence_policy
       WHEN EXISTS (SELECT 1 FROM knowledge_proposal WHERE id = NEW.proposal_id)
       BEGIN SELECT RAISE(ABORT, 'immutable knowledge evidence policy'); END""",
    """CREATE TRIGGER knowledge_evidence_policy_update BEFORE UPDATE ON knowledge_evidence_policy
       BEGIN SELECT RAISE(ABORT, 'immutable knowledge evidence policy'); END""",
    """CREATE TRIGGER knowledge_evidence_policy_delete BEFORE DELETE ON knowledge_evidence_policy
       BEGIN SELECT RAISE(ABORT, 'immutable knowledge evidence policy'); END""",
    """
    CREATE TABLE knowledge_conflict (
        proposal_id TEXT PRIMARY KEY REFERENCES knowledge_decision(proposal_id),
        kind TEXT NOT NULL CHECK (kind IN ('stale_revision', 'conflict', 'additional_evidence')),
        asset_id TEXT NOT NULL,
        revision INTEGER NOT NULL,
        FOREIGN KEY (asset_id, revision) REFERENCES knowledge_revision(asset_id, revision)
    ) STRICT
    """,
    """CREATE TRIGGER knowledge_conflict_update BEFORE UPDATE ON knowledge_conflict
       BEGIN SELECT RAISE(ABORT, 'immutable knowledge conflict'); END""",
    """CREATE TRIGGER knowledge_conflict_delete BEFORE DELETE ON knowledge_conflict
       BEGIN SELECT RAISE(ABORT, 'immutable knowledge conflict'); END""",
    """CREATE TRIGGER knowledge_conflict_insert_once BEFORE INSERT ON knowledge_conflict
       WHEN EXISTS (SELECT 1 FROM knowledge_conflict WHERE proposal_id = NEW.proposal_id)
       BEGIN SELECT RAISE(ABORT, 'immutable knowledge conflict'); END""",
)
