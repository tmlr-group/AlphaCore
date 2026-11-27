"""Serve and operate the optional native Diana workspace on loopback."""

import argparse
import getpass
import json
import os
import sys
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path)
    parser.add_argument("--configs-dir", type=Path)
    parser.add_argument("--dotenv", type=Path)
    parser.add_argument(
        "--identity-dir",
        type=Path,
        help="Enable multi-user identity; omitted means explicit local mode",
    )
    parser.add_argument("--workspace-id", default="local")
    parser.add_argument(
        "--engine-profile",
        type=Path,
        help="Read the explicitly managed default-workspace engine status; never starts it",
    )
    parser.add_argument(
        "--register-workspace", nargs=2, action="append", default=[], metavar=("ID", "PATH")
    )
    parser.add_argument(
        "--bootstrap-admin",
        metavar="USERNAME",
        help="Create the first administrator using an interactive password prompt",
    )
    parser.add_argument(
        "--callout-targets",
        type=Path,
        help="Server-owned destination JSON with credential references",
    )
    parser.add_argument(
        "--workspace-policy",
        type=Path,
        help="Server-owned per-workspace provider, callout and object destination grants",
    )
    parser.add_argument(
        "--object-targets", type=Path, help="Server-owned immutable HTTP object destinations JSON"
    )
    parser.add_argument(
        "--export-interval",
        type=int,
        default=0,
        help="Enable default-workspace export polling in seconds; 0 disables it",
    )
    parser.add_argument(
        "--observation-targets",
        type=Path,
        help="Server-owned OTLP project bindings JSON; no keys are accepted from browser clients",
    )
    parser.add_argument(
        "--evaluation-interval",
        type=int,
        default=0,
        help="Opt in to default-workspace evaluator polling; 0 disables it",
    )
    parser.add_argument(
        "--evaluation-token-ref",
        default="DIANA_EVALUATION_TOKEN",
        help="Service credential revalidated before each evaluation admission",
    )
    parser.add_argument(
        "--observation-interval",
        type=int,
        default=0,
        help="Opt in to default-workspace remote indexing in seconds; 0 disables it",
    )
    parser.add_argument(
        "--observation-token-ref",
        default="DIANA_OBSERVATION_TOKEN",
        help="Scoped service credential revalidated before each remote indexing operation",
    )
    parser.add_argument(
        "--export-token-ref",
        default="DIANA_EXPORT_TOKEN",
        help="Service credential reference, revalidated before every export batch",
    )
    parser.add_argument(
        "--monitor-interval",
        type=int,
        default=0,
        help="Explicitly enable default-workspace alert polling (seconds); 0 disables it",
    )
    parser.add_argument(
        "--monitor-token-ref",
        default="DIANA_MONITOR_TOKEN",
        help="Server service credential reference for authenticated monitoring",
    )
    parser.add_argument(
        "--deliver-alerts",
        action="store_true",
        help="Explicitly allow admitted alert destinations to be delivered by the poller",
    )
    parser.add_argument(
        "--doctor",
        action="store_true",
        help="Check native storage/capabilities without starting services",
    )
    parser.add_argument(
        "--restore",
        type=Path,
        help="Restore a private backup into an empty --results-dir, then exit",
    )
    parser.add_argument(
        "--restore-identity",
        type=Path,
        help="Empty destination for the coordinated credential snapshot",
    )
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("ALPHADIANA_BACKEND_PORT", "8000"))
    )
    args = parser.parse_args(argv)
    try:
        from .providers import load_diana

        provider = load_diana()
        root = args.results_dir or provider.default_dashboard_paths()[0]
        if args.restore:
            from alphadiana.research.governance import GovernanceWorkspace

            if args.results_dir is None:
                parser.error("--restore requires an explicit new --results-dir")
            result = GovernanceWorkspace.restore_workspace(
                args.restore, root, identity_destination=args.restore_identity
            )
            print(json.dumps(result, indent=2))
            return 0
        access = None
        if args.identity_dir:
            from alphacore.access import AccessStore

            access = AccessStore(args.identity_dir)
            access.register_workspace(args.workspace_id, args.workspace_id, root)
            for identity, directory in args.register_workspace:
                access.register_workspace(identity, identity, directory)
            if args.bootstrap_admin:
                password = getpass.getpass("Administrator password (12+ characters): ")
                if password != getpass.getpass("Repeat password: "):
                    raise ValueError("Passwords do not match")
                access.bootstrap(
                    args.bootstrap_admin,
                    password,
                    [args.workspace_id, *(i for i, _ in args.register_workspace)],
                )
                print("Initial administrator created.")
        elif args.bootstrap_admin or args.register_workspace:
            parser.error("identity operations require --identity-dir")
        engine_status = None
        if args.engine_profile:
            from alphacore.services.langfuse import LangfuseProfile

            engine_status = LangfuseProfile(args.engine_profile).status
        observation_targets = (
            json.loads(args.observation_targets.read_text()) if args.observation_targets else None
        )
        if args.doctor:
            from alphadiana.research.governance import GovernanceWorkspace

            from alphacore.observation_targets import ObservationTargets

            report = GovernanceWorkspace(
                root, identity_path=access.path if access else None
            ).doctor()
            destinations = ObservationTargets(observation_targets).available()
            report["capabilities"]["otlp_engine"] = (
                "configured" if destinations else "not_configured"
            )
            print(
                json.dumps(
                    {
                        **report,
                        **({"engine": engine_status()} if engine_status else {}),
                        "observations": {
                            "destinations": destinations,
                            "configured_interval_seconds": args.observation_interval,
                            "autostart": False,
                        },
                    },
                    indent=2,
                )
            )
            return 0
        targets = json.loads(args.callout_targets.read_text()) if args.callout_targets else None
        import uvicorn

        from .app import create_app

        app = create_app(
            results_dir=root,
            configs_dir=args.configs_dir,
            dotenv_path=args.dotenv,
            identity_dir=args.identity_dir,
            workspace_id=args.workspace_id,
            callout_targets=targets,
            workspace_policy=json.loads(args.workspace_policy.read_text())
            if args.workspace_policy
            else None,
            monitor_interval=args.monitor_interval,
            monitor_token_ref=args.monitor_token_ref,
            deliver_alerts=args.deliver_alerts,
            object_targets=json.loads(args.object_targets.read_text())
            if args.object_targets
            else None,
            export_interval=args.export_interval,
            export_token_ref=args.export_token_ref,
            engine_status=engine_status,
            observation_targets=observation_targets,
            observation_interval=args.observation_interval,
            observation_token_ref=args.observation_token_ref,
            evaluation_interval=args.evaluation_interval,
            evaluation_token_ref=args.evaluation_token_ref,
        )
    except (ImportError, RuntimeError, ValueError, OSError) as error:
        print(f"alpha-evaluation-dashboard: {error}", file=sys.stderr)
        return 2
    uvicorn.run(app, host="127.0.0.1", port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
