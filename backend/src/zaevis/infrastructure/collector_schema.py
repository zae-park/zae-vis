"""Internal collector registry and append-only history. SQLite migration 12."""

_SCOPE = "workspace_id TEXT NOT NULL, project_id TEXT NOT NULL"
_PROJECT = "FOREIGN KEY(workspace_id,project_id) REFERENCES project(workspace_id,id)"
_OWNER = "workspace_id,project_id,actor"
_SOURCE = "producer,workspace_id,project_id,actor"
_SOURCE_FK = f"FOREIGN KEY({_SOURCE}) REFERENCES collector_producer({_SOURCE})"

COLLECTOR_V12 = (
    f"""CREATE TABLE collector_authority(
    {_SCOPE}, actor TEXT NOT NULL, generation INTEGER NOT NULL CHECK(generation>0),
    revision INTEGER NOT NULL CHECK(revision>0), rights INTEGER NOT NULL CHECK(rights BETWEEN 0 AND 31),
    active INTEGER NOT NULL CHECK(active IN (0,1)), expiry TEXT NOT NULL,
    snapshot TEXT NOT NULL CHECK(length(snapshot)=64), PRIMARY KEY({_OWNER}), {_PROJECT}) STRICT""",
    f"""CREATE TABLE collector_policy(
    {_SCOPE}, revision INTEGER NOT NULL CHECK(revision>0),
    redaction INTEGER NOT NULL CHECK(redaction>0), policy TEXT NOT NULL CHECK(policy='local-text-v1'),
    PRIMARY KEY(workspace_id,project_id), {_PROJECT}) STRICT""",
    f"""CREATE TABLE collector_producer(
    producer TEXT PRIMARY KEY, {_SCOPE}, actor TEXT NOT NULL,
    product TEXT NOT NULL CHECK(product='local-manual'), revision INTEGER NOT NULL CHECK(revision>0),
    active INTEGER NOT NULL CHECK(active IN (0,1)), UNIQUE({_SOURCE}),
    FOREIGN KEY({_OWNER}) REFERENCES collector_authority({_OWNER}),
    FOREIGN KEY(workspace_id,project_id) REFERENCES collector_policy(workspace_id,project_id)) STRICT""",
    f"""CREATE TABLE collector_effect(
    effect TEXT PRIMARY KEY CHECK(length(effect)=64), {_SCOPE}, producer TEXT NOT NULL, actor TEXT NOT NULL,
    identity TEXT NOT NULL, item_digest TEXT NOT NULL, input_digest TEXT NOT NULL, selected TEXT NOT NULL,
    start INTEGER NOT NULL, end INTEGER NOT NULL CHECK(start>=0 AND end>start AND end<=1048576),
    media TEXT NOT NULL CHECK(media IN ('text/plain','text/markdown')),
    processor TEXT NOT NULL CHECK(processor='local-text-v1'),
    retention TEXT NOT NULL CHECK(retention IN ('original','redacted','report-only')),
    assurance TEXT NOT NULL CHECK(assurance=CASE retention WHEN 'original' THEN 'unverified' ELSE 'report-only' END),
    source_version TEXT NOT NULL, reported_at TEXT CHECK(reported_at IS NULL), source_digest TEXT,
    policy INTEGER NOT NULL, redaction INTEGER NOT NULL,
    event TEXT UNIQUE NOT NULL REFERENCES event(id), artifact TEXT UNIQUE NOT NULL REFERENCES artifact(id),
    version TEXT UNIQUE NOT NULL REFERENCES artifact_version(id),
    origin TEXT UNIQUE NOT NULL REFERENCES command_receipt(id),
    metadata_hash TEXT NOT NULL, apply_id TEXT UNIQUE NOT NULL REFERENCES collector_apply_result(id) DEFERRABLE INITIALLY DEFERRED,
    UNIQUE(producer,identity), UNIQUE(effect,origin,{_SOURCE}), {_SOURCE_FK},
    CHECK(length(identity)=64 AND length(item_digest)=64 AND length(input_digest)=64 AND length(selected)=64),
    CHECK(length(metadata_hash)=64 AND length(source_version) BETWEEN 1 AND 64 AND end-start<=65536),
    CHECK(policy>0 AND redaction>0 AND (source_digest IS NULL OR length(source_digest)=64)),
    CHECK((source_digest IS NOT NULL)=(retention='redacted'))) STRICT""",
    f"""CREATE TABLE collector_apply_result(
    id TEXT PRIMARY KEY, receipt TEXT NOT NULL UNIQUE REFERENCES command_receipt(id),
    {_SCOPE}, producer TEXT NOT NULL, actor TEXT NOT NULL, submitter TEXT NOT NULL CHECK(submitter=actor),
    command TEXT NOT NULL UNIQUE, plan_hash TEXT NOT NULL CHECK(length(plan_hash)=64),
    request_hash TEXT NOT NULL, consent TEXT NOT NULL, expiry TEXT NOT NULL CHECK(expiry>consent),
    generation INTEGER NOT NULL, grants_revision INTEGER NOT NULL, producer_revision INTEGER NOT NULL,
    policy INTEGER NOT NULL, redaction INTEGER NOT NULL,
    selected_effect TEXT NOT NULL CHECK(length(selected_effect)=64), identity TEXT NOT NULL,
    disposition TEXT NOT NULL CHECK(disposition IN ('collect','replayed','skipped')),
    effect TEXT, origin TEXT, metadata_hash TEXT NOT NULL,
    CHECK(length(identity)=64 AND length(command)=64 AND length(request_hash)=64 AND length(metadata_hash)=64),
    CHECK(generation>0 AND grants_revision>0 AND producer_revision>0 AND policy>0 AND redaction>0),
    CHECK((effect IS NULL)=(disposition='skipped') AND (origin IS NULL)=(disposition='skipped')),
    CHECK(effect IS NULL OR (effect=selected_effect AND (origin=receipt)=(disposition='collect'))),
    FOREIGN KEY(effect,origin,{_SOURCE}) REFERENCES collector_effect(effect,origin,{_SOURCE}), {_SOURCE_FK}) STRICT""",
    "CREATE INDEX collector_digest ON collector_effect(selected)",
    *(
        f"""CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table}
          BEGIN SELECT RAISE(ABORT,'collector history'); END"""
        for table in (
            "collector_authority",
            "collector_producer",
            "collector_policy",
            "collector_effect",
            "collector_apply_result",
        )
    ),
    *(
        f"""CREATE TRIGGER {table}_guard BEFORE UPDATE ON {table}
          WHEN {guard} BEGIN SELECT RAISE(ABORT,'collector history'); END"""
        for table, guard in (
            ("collector_effect", "1"),
            ("collector_apply_result", "1"),
            (
                "collector_authority",
                "(NEW.workspace_id,NEW.project_id,NEW.actor)<>(OLD.workspace_id,OLD.project_id,OLD.actor) OR NEW.generation<OLD.generation OR NEW.revision<>OLD.revision+1",
            ),
            (
                "collector_policy",
                "(NEW.workspace_id,NEW.project_id)<>(OLD.workspace_id,OLD.project_id) OR NEW.redaction<OLD.redaction OR NEW.revision<>OLD.revision+1",
            ),
            (
                "collector_producer",
                "(NEW.producer,NEW.workspace_id,NEW.project_id,NEW.actor)<>(OLD.producer,OLD.workspace_id,OLD.project_id,OLD.actor) OR NEW.revision<>OLD.revision+1",
            ),
        )
    ),
    *(
        f"""CREATE TRIGGER {table}_once BEFORE INSERT ON {table} WHEN EXISTS(
        SELECT 1 FROM {table} WHERE {match}) BEGIN SELECT RAISE(ABORT,'collector exists'); END"""
        for table, match in (
            (
                "collector_authority",
                "workspace_id=NEW.workspace_id AND project_id=NEW.project_id AND actor=NEW.actor",
            ),
            (
                "collector_policy",
                "workspace_id=NEW.workspace_id AND project_id=NEW.project_id",
            ),
            ("collector_producer", "producer=NEW.producer"),
            (
                "collector_effect",
                "effect=NEW.effect OR (producer=NEW.producer AND identity=NEW.identity) OR event=NEW.event OR artifact=NEW.artifact OR version=NEW.version OR origin=NEW.origin OR apply_id=NEW.apply_id",
            ),
            (
                "collector_apply_result",
                "id=NEW.id OR receipt=NEW.receipt OR command=NEW.command",
            ),
        )
    ),
)
