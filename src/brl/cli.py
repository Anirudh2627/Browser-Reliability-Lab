"""Command-line entry point.

argparse instead of typer/click: four subcommands do not justify two extra dependencies, and a
stdlib CLI keeps ``bootstrap_run.sh`` portable on a machine we cannot debug interactively
(docs/dev/conventions.md §Dependency policy, ADR-0003).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from brl import __version__
from brl.core.config import Config, ConfigError
from brl.core.doctor import (
    EXIT_CONFIG,
    EXIT_INTERNAL,
    DoctorReport,
    compare_reports,
    format_compare,
    format_text,
    load_report,
    run_doctor,
)

PROG = "brl"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="Browser Reliability Lab — evaluation harness for browser-agent failure analysis.",
        epilog="exit codes for `doctor`: 0 ok, 10 blocking failure, 20 invalid config, 30 internal error",
    )
    parser.add_argument("--version", action="version", version=f"{PROG} {__version__}")
    parser.add_argument("--config", type=Path, default=None, help="path to default TOML config")
    parser.add_argument(
        "--local-config",
        type=Path,
        default=None,
        help="path to a local (git-ignored) config overlay",
    )
    parser.add_argument(
        "--no-local-config",
        action="store_true",
        help="ignore configs/local.toml even if it exists (reproduce the committed "
        "baseline exactly)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    doctor = subparsers.add_parser(
        "doctor", help="measure this machine, the pinned browser and the model endpoint"
    )
    doctor.add_argument("--json", action="store_true", help="emit the pasteable JSON report")
    doctor.add_argument("--out", type=Path, default=None, help="also write the JSON report here")
    doctor.add_argument(
        "--role",
        choices=("auto", "dev", "run"),
        default="auto",
        help="dev: this sandbox (GPU absence is a warning); run: experiment host",
    )
    doctor.add_argument(
        "--no-network", action="store_true", help="skip egress and endpoint probes (offline runs)"
    )
    doctor.add_argument(
        "--probe-llm",
        action="store_true",
        help="make one tiny completion to measure reported throughput",
    )
    doctor.add_argument(
        "--compare",
        type=Path,
        default=None,
        metavar="REPORT.json",
        help="compare this report with a doctor.json from another machine",
    )
    doctor.add_argument(
        "--exit-zero",
        action="store_true",
        help="always exit 0 (for non-blocking CI-free pipelines)",
    )

    config_cmd = subparsers.add_parser("config", help="inspect the resolved configuration")
    config_cmd.add_argument("action", choices=("show", "hashes"), default="show", nargs="?")
    config_cmd.add_argument("--json", action="store_true", help="machine-readable dump")

    return parser


def _load_config(args: argparse.Namespace) -> Config:
    # Note: argparse types an empty --local-config value as Path("."), not "", which is why
    # disabling the overlay is an explicit flag rather than a magic string.
    include_local = not getattr(args, "no_local_config", False)
    return Config.load(
        config_path=args.config,
        local_path=args.local_config,
        include_local=include_local,
    )


def _cmd_doctor(args: argparse.Namespace) -> int:
    if args.compare:
        try:
            remote = load_report(args.compare)
            report = run_doctor(
                config=_load_config(args),
                role=args.role,
                network=not args.no_network,
                probe_llm=False,
            )
        except ConfigError as exc:
            print(f"config error: {exc}", file=sys.stderr)
            return EXIT_CONFIG
        result = compare_reports(_report_to_dict(report), remote)
        if args.json:
            import json

            print(json.dumps(result, indent=2, default=str))
        else:
            print(format_compare(result))
        return 0 if (result["comparable"] or args.exit_zero) else EXIT_CONFIG

    try:
        config = _load_config(args)
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return EXIT_CONFIG

    report = run_doctor(
        config=config,
        role=args.role,
        network=not args.no_network,
        probe_llm=args.probe_llm,
    )
    if args.json:
        payload = report.as_json()
        print(payload)
    else:
        print(format_text(report))
    if args.out:
        args.out.write_text(report.as_json(), encoding="utf-8")
        if not args.json:
            print(f"(JSON also written to {args.out})", file=sys.stderr)
    return report.exit_code if not args.exit_zero else 0


def _cmd_config(args: argparse.Namespace) -> int:
    try:
        config = _load_config(args)
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return EXIT_CONFIG

    if args.action == "hashes":
        lines = [
            f"config_hash        {config.config_hash}",
            f"env_config_hash    {config.env_config_hash}",
            f"serving_config_hash {config.serving_config_hash}",
            f"loaded             {', '.join(p.as_posix() for p in config.loaded_files)}",
            f"phase              {config.meta.phase}",
            f"verify.enabled     {config.runtime.verify.enabled} "
            f"(frozen until phase {config.runtime.verify.frozen_until_phase})",
            f"reps               {config.experiment.reps} (frozen k=3)",
        ]
        print("\n".join(lines))
        return 0

    dump = config.redacted_dump()
    if args.json:
        import json

        print(json.dumps(dump, indent=2, sort_keys=True, default=str))
    else:
        _print_tree(dump)
    return 0


def _print_tree(payload: dict[str, Any], indent: int = 0) -> None:
    for key in sorted(payload):
        value = payload[key]
        if isinstance(value, dict):
            print(f"{'  ' * indent}{key}:")
            _print_tree(value, indent + 1)
        else:
            print(f"{'  ' * indent}{key} = {value!r}")


_COMMANDS = {"doctor": _cmd_doctor, "config": _cmd_config}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handler = _COMMANDS.get(args.command)
    if handler is None:  # pragma: no cover - argparse enforces required subcommand
        print(f"unknown command {args.command!r}", file=sys.stderr)
        return 2
    try:
        return handler(args)
    except KeyboardInterrupt:  # pragma: no cover
        print("interrupted", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"{PROG} {args.command} failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_INTERNAL


def _report_to_dict(report: DoctorReport) -> dict[str, Any]:
    import json

    return json.loads(report.as_json(indent=None))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
