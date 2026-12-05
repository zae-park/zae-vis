"""Bind immutable validation metadata to the existing Proposal lifecycle."""

LIFECYCLE_V9 = (
    """
    CREATE TABLE knowledge_lifecycle_binding (
        proposal_id TEXT PRIMARY KEY NOT NULL REFERENCES knowledge_proposal(id),
        policy_version INTEGER NOT NULL CHECK (policy_version > 0),
        fingerprint TEXT NOT NULL CHECK (length(fingerprint) = 64),
        batch_digest TEXT NOT NULL CHECK (length(batch_digest) = 64),
        comparison_digest TEXT NOT NULL CHECK (length(comparison_digest) = 64),
        proposal_digest TEXT NOT NULL CHECK (length(proposal_digest) = 64)
    ) STRICT
    """,
    """
    CREATE TRIGGER knowledge_lifecycle_insert_once BEFORE INSERT ON knowledge_lifecycle_binding
    WHEN EXISTS (SELECT 1 FROM knowledge_lifecycle_binding WHERE proposal_id = NEW.proposal_id)
         OR EXISTS (SELECT 1 FROM knowledge_decision WHERE proposal_id = NEW.proposal_id)
    BEGIN SELECT RAISE(ABORT, 'immutable lifecycle binding'); END
    """,
    *(
        f"""CREATE TRIGGER knowledge_lifecycle_{operation.lower()}
        BEFORE {operation} ON knowledge_lifecycle_binding
        BEGIN SELECT RAISE(ABORT, 'immutable lifecycle binding'); END"""
        for operation in ("UPDATE", "DELETE")
    ),
)
