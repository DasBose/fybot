#!/usr/bin/env python3
"""CLI launcher for configurable programs in the programs/ directory."""

from __future__ import annotations

import argparse
import importlib.util
import inspect
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
PROGRAMS_DIR = ROOT / "programs"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from program_elements.program import Program  # noqa: E402


def discover_programs(programs_dir: Path) -> dict[str, type[Program]]:
    """Load Program subclasses from Python files in programs_dir."""
    from program_elements.program import Program as ProgramBase

    discovered: dict[str, type[Program]] = {}
    if not programs_dir.is_dir():
        return discovered

    for path in sorted(programs_dir.glob("*.py")):
        if path.name.startswith("_"):
            continue
        module_name = f"programs.{path.stem}"
        spec = importlib.util.spec_from_file_location(module_name, path)
        if spec is None or spec.loader is None:
            continue
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        try:
            spec.loader.exec_module(module)
        except Exception as exc:
            print(f"Skipping {path.name}: {exc}", file=sys.stderr)
            continue

        for _, obj in inspect.getmembers(module, inspect.isclass):
            if (
                issubclass(obj, ProgramBase)
                and obj is not ProgramBase
                and obj.__module__ == module_name
            ):
                discovered[obj.__name__] = obj

    return discovered


def load_config(path: Path) -> tuple[str, dict]:
    """Return the program name and parameter values stored in a YAML config."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"Could not read {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise ValueError(f"Invalid YAML: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError("Config must be a YAML mapping")

    program_name = data.get("program")
    if not isinstance(program_name, str) or not program_name:
        raise ValueError("Config must include a program name")

    return program_name, {key: value for key, value in data.items() if key != "program"}


def apply_parameters(program: Program, parameters: dict) -> None:
    for key, value in parameters.items():
        if key not in program.PARAMETERS:
            raise ValueError(f"Unknown parameter: {key}")
        if isinstance(value, list):
            value = tuple(value)
        try:
            program.set_parameter(key, value)
        except ValueError as exc:
            raise ValueError(f"Invalid value for parameter {key}: {exc}") from exc


def generate_config(program_name: str, program_class: type[Program]) -> str:
    """YAML text of program_name plus the program's default parameter values."""
    data: dict = {"program": program_name}
    for key, param in program_class.PARAMETERS.items():
        value = param.get_value()
        if isinstance(value, tuple):
            value = list(value)
        data[key] = value
    return yaml.dump(data, indent=4, sort_keys=False)


def main() -> None:
    programs = discover_programs(PROGRAMS_DIR)
    if not programs:
        print(f"No programs found in {PROGRAMS_DIR}", file=sys.stderr)
        sys.exit(1)

    parser = argparse.ArgumentParser(
        description="Run fybot programs (Program subclasses from programs/)."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--config",
        type=Path,
        metavar="FILE",
        help="YAML config naming the program and its parameter values",
    )
    mode.add_argument(
        "--generate-config",
        choices=sorted(programs),
        metavar="NAME",
        help=(
            "write a default YAML config for NAME to stdout, including the program name "
            f"({', '.join(sorted(programs))})"
        ),
    )
    args = parser.parse_args()

    if args.generate_config:
        print(
            generate_config(args.generate_config, programs[args.generate_config]),
            end="",
        )
        sys.exit(0)

    try:
        program_name, parameters = load_config(args.config)
    except ValueError as exc:
        print(f"Config error: {exc}", file=sys.stderr)
        sys.exit(1)

    program_class = programs.get(program_name)
    if program_class is None:
        print(f"Config error: Unknown program: {program_name}", file=sys.stderr)
        sys.exit(1)

    program = program_class()
    try:
        apply_parameters(program, parameters)
    except ValueError as exc:
        print(f"Config error: {exc}", file=sys.stderr)
        sys.exit(1)

    try:
        program.start()
    except KeyboardInterrupt:
        print("Keyboard interrupt, stopping...", file=sys.stderr)
        program.stop()
        print("Stopped.", file=sys.stderr)
        sys.exit(130)


if __name__ == "__main__":
    main()
