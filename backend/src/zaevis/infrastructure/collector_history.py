"""Cross-check v12 links both on live lookup and offline snapshot inspection."""

import sqlite3
from uuid import UUID

from zaevis.domain.command import CollectorOperation, canonical_hash
from zaevis.infrastructure.managed_files import MANAGED_PREFIX

OP = CollectorOperation.APPLY


def request(plan: str, effect: str) -> str:
    return canonical_hash((OP, plan, effect))


def check_history(db: sqlite3.Connection) -> None:
    if db.execute(
        """SELECT 1 FROM command_receipt r LEFT JOIN collector_apply_result a ON a.receipt=r.id
       WHERE r.operation=? AND a.id IS NULL
       UNION ALL SELECT 1 FROM collector_apply_result a JOIN command_receipt r ON r.id=a.receipt
       JOIN collector_authority g ON (g.workspace_id,g.project_id,g.actor)=(a.workspace_id,a.project_id,a.actor)
       JOIN collector_policy p ON (p.workspace_id,p.project_id)=(a.workspace_id,a.project_id)
       JOIN collector_producer s ON s.producer=a.producer
       LEFT JOIN collector_effect f ON f.effect=a.effect
       WHERE r.operation<>? OR r.actor_id<>a.actor OR r.workspace_id<>a.workspace_id OR r.project_id<>a.project_id
       OR r.task_id<>'' OR r.request_hash<>a.request_hash OR r.processed_at<a.consent OR r.processed_at>=a.expiry
       OR a.generation>g.generation OR a.grants_revision>g.revision OR a.producer_revision>s.revision
       OR a.policy>p.revision OR a.redaction>p.redaction
       OR r.outcome<>CASE a.disposition WHEN 'collect' THEN 'applied' ELSE 'replayed' END
       OR r.target_id IS NOT coalesce(f.event,a.id) OR r.result_ref IS NOT f.version OR r.aggregate_id IS NOT f.artifact
       OR r.before_revision IS NOT NULL OR r.after_revision IS NOT NULL
       OR (a.effect IS NOT NULL AND (a.identity<>f.identity OR a.policy<>f.policy OR a.redaction<>f.redaction))
       UNION ALL SELECT 1 FROM collector_effect f
       JOIN collector_apply_result a ON a.id=f.apply_id JOIN event e ON e.id=f.event
       JOIN command_receipt original ON original.id=f.origin
       JOIN artifact t ON t.id=f.artifact JOIN artifact_version v ON v.id=f.version
       LEFT JOIN artifact_version_source l ON l.version_id=v.id
       WHERE a.receipt<>f.origin OR a.disposition<>'collect' OR a.effect IS NOT f.effect
       OR julianday(e.recorded_at) IS NOT julianday(original.processed_at)
       OR julianday(e.occurred_at) IS NULL OR julianday(e.occurred_at)>julianday(a.consent)
       OR e.workspace_id<>f.workspace_id OR e.project_id IS NOT f.project_id
       OR t.workspace_id<>f.workspace_id OR t.project_id IS NOT f.project_id OR v.artifact_id<>t.id
       OR e.source_instance<>'collector:'||f.producer OR e.external_id<>f.identity OR e.event_kind<>'collector.received.v1'
       OR e.payload_hash<>f.selected OR e.payload_ref<>?||f.selected OR v.storage_ref<>e.payload_ref
       OR v.digest<>f.selected OR v.media_type<>f.media
       OR e.redaction IS NOT CASE WHEN f.retention<>'original' THEN 'collector:protected' END
       OR l.position IS NOT 0 OR l.event_id IS NOT e.id OR l.locator<>'whole' OR l.observed_hash<>f.selected
       LIMIT 1""",
        (OP, OP, MANAGED_PREFIX),
    ).fetchone():
        raise ValueError("inconsistent collector history")
    # Hash every immutable column, including locator and authorization revisions.
    for row in db.execute("SELECT * FROM collector_effect"):
        (
            effect,
            ws,
            project,
            producer,
            actor,
            identity,
            item_digest,
            _,
            selected,
            _,
            _,
            _,
            processor,
            retention,
            assurance,
            version,
            _,
            _,
            policy,
            redaction,
            *_,
        ) = row
        source = canonical_hash(
            (
                "portable.v1",
                "local-manual",
                producer,
                "local",
                ("external", "manual"),
                version,
            )
        )
        content = {
            "identity": identity,
            "item_digest": item_digest,
            "selected_digest": selected,
            "assurance": assurance,
        }
        expected_effect = canonical_hash(
            (
                "collector.item.v1",
                {"workspace": ws, "project": project},
                actor,
                actor,
                policy,
                content,
                processor,
                retention,
                redaction,
            )
        )
        if (
            source != identity
            or effect != expected_effect
            or canonical_hash((*row[:-2], row[-1])) != row[-2]
        ):
            raise ValueError("inconsistent collector effect")
    for row in db.execute("""SELECT a.*,r.request_key FROM collector_apply_result a
                              JOIN command_receipt r ON r.id=a.receipt"""):
        _, _, ws, project, _, actor, _, command, plan, digest, *_ = row
        expected = canonical_hash(
            (actor, {"workspace": ws, "project": project}, OP, row[-1])
        )
        if (
            canonical_hash(row[:-2]) != row[-2]
            or command != expected
            or request(plan, row[17]) != digest
            or str(UUID(actor)) != actor
        ):
            raise ValueError("inconsistent collector result")
