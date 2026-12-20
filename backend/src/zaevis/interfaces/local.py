"""Explicit, loopback-only operator entry point."""

import argparse
import json
from getpass import getpass
from pathlib import Path
from typing import cast
from uuid import UUID

import uvicorn

from zaevis.domain.core import Scope
from zaevis.domain.registry import BUILTIN_TYPES, Registry
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.infrastructure.managed_files import DATABASE_FILE
from zaevis.infrastructure.manual_package import ManualPackageService
from zaevis.infrastructure.schema import JsonSchemaValidator
from zaevis.infrastructure.settings import initialize_runtime, upgrade_runtime
from zaevis.interfaces.agent_access import AgentAccess
from zaevis.interfaces.agent_identity import AgentIdentities
from zaevis.interfaces.agent_secrets import ClientSecrets
from zaevis.interfaces.architecture_demo import make_demo
from zaevis.interfaces.http import create_app
from zaevis.interfaces.http_models import ReceiptResponse
from zaevis.interfaces.local_auth import LocalIdentities


def _package(
    parser: argparse.ArgumentParser, options: argparse.Namespace, identities: LocalIdentities,
    executor: SQLiteCommandExecutor,
) -> None:
    directory = cast(Path | None, options.package_dir)
    if directory is None:
        parser.error("--package-dir is required")
    packages = ManualPackageService(executor.database_path.parent, executor)
    if options.mode == "package-inspect":
        print(packages.inspect(directory).model_dump_json(indent=2))
        return
    workspace = cast(UUID | None, options.workspace)
    if workspace is None:
        parser.error("--workspace is required")
    scope = Scope(workspace, cast(UUID | None, options.project))
    actor = identities.authenticate(getpass("Local bearer credential: "))
    if actor is None:
        parser.error("invalid local identity")
    if options.mode == "package-export":
        result = packages.export(actor, scope, directory, events=tuple(cast(list[UUID], options.event)),
                                 versions=tuple(cast(list[UUID], options.version)))
        print(result.model_dump_json(indent=2))
    elif options.mode == "package-dry-run":
        print(packages.dry_run(actor, scope, directory).model_dump_json(indent=2))
    else:
        key = cast(str | None, options.request_key)
        plan = cast(str | None, options.plan_hash)
        if key is None or plan is None:
            parser.error("--request-key and --plan-hash are required")
        receipt: ReceiptResponse = ReceiptResponse.from_domain(packages.apply(actor, scope, directory, key, plan))
        print(receipt.model_dump_json(indent=2))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("agent-init", "initialize", "adopt-v7", "upgrade", "serve", "architecture-demo", "package-export",
                                         "package-inspect", "package-dry-run", "package-apply"))
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--identity-file", type=Path)
    parser.add_argument("--agent-manager", type=UUID)
    parser.add_argument("--agent-registry", type=Path)
    parser.add_argument("--agent-secrets", type=Path)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--workspace", type=UUID)
    parser.add_argument("--project", type=UUID)
    parser.add_argument("--package-dir", type=Path)
    parser.add_argument("--event", type=UUID, action="append", default=[])
    parser.add_argument("--version", type=UUID, action="append", default=[])
    parser.add_argument("--request-key")
    parser.add_argument("--plan-hash")
    options = parser.parse_args()
    path = cast(Path, options.data_dir) / DATABASE_FILE
    mode = cast(str, options.mode)
    if mode == "architecture-demo":
        print(json.dumps(make_demo(path.parent), ensure_ascii=False))
        return
    if mode in {"initialize", "adopt-v7"}:
        initialize_runtime(path, adopt=mode == "adopt-v7")
        return
    if mode == "upgrade":
        print(upgrade_runtime(path))
        return
    identity_file = cast(Path | None, options.identity_file)
    if identity_file is None:
        parser.error("--identity-file is required")
    identities = LocalIdentities(identity_file)
    registry = Registry(JsonSchemaValidator(), BUILTIN_TYPES)
    executor = SQLiteCommandExecutor(path, registry, identities.grants)
    if mode in {"serve", "agent-init"}:
        server = cast(Path | None, options.agent_registry)
        secrets = cast(Path | None, options.agent_secrets)
        access = None
        if server is not None and secrets is not None:
            managers: dict[UUID, UUID] = {}
            if options.agent_manager:
                if not options.workspace:
                    parser.error("--agent-manager requires --workspace")
                managers[options.workspace] = options.agent_manager
            directory = AgentIdentities(server, ClientSecrets(secrets), identities, managers)
            if mode == "agent-init":
                directory.initialize()
                return
            access = AgentAccess(path, registry, directory)
        elif server is not None or secrets is not None or mode == "agent-init" or options.agent_manager:
            parser.error("--agent-registry and --agent-secrets must be supplied together")
        uvicorn.run(create_app(executor, identities, registry, agent_access=access), host="127.0.0.1",
                    port=cast(int, options.port), access_log=False, proxy_headers=False)
    else:
        _package(parser, options, identities, executor)


if __name__ == "__main__":
    main()
