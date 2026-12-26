"""CLI launcher config generation and loading."""

from __future__ import annotations

import sys
import textwrap

import pytest
import yaml

import cli_launcher

DEMO_SOURCE = textwrap.dedent(
    """
    from program_elements.program import IntegerParameter, Program, RangeParameter


    class Demo(Program):
        NAME = "Demo"
        PARAMETERS = {
            "count": IntegerParameter("Count", 0, 10, 2),
            "span": RangeParameter("Span", 0, 20, (1, 4)),
        }
        launched = None

        def run(self):
            Demo.launched = {
                "count": self.get_parameter("count"),
                "span": self.get_parameter("span"),
            }
    """
)


@pytest.fixture
def programs_dir(tmp_path, monkeypatch, service):
    programs = tmp_path / "programs"
    programs.mkdir()
    (programs / "demo.py").write_text(DEMO_SOURCE, encoding="utf-8")
    monkeypatch.setattr(cli_launcher, "PROGRAMS_DIR", programs)
    yield programs
    sys.modules.pop("programs.demo", None)


def test_generate_config_includes_program_name_and_defaults(programs_dir, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["cli_launcher.py", "--generate-config", "Demo"])
    with pytest.raises(SystemExit) as exc:
        cli_launcher.main()
    assert exc.value.code == 0

    data = yaml.safe_load(capsys.readouterr().out)
    assert data["program"] == "Demo"
    assert data["count"] == 2
    assert data["span"] == [1, 4]


def test_config_selects_program_and_applies_parameters(programs_dir, monkeypatch, tmp_path):
    config = tmp_path / "demo.yml"
    config.write_text(
        "program: Demo\ncount: 3\nspan:\n- 2\n- 6\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["cli_launcher.py", "--config", str(config)])
    cli_launcher.main()

    demo = sys.modules["programs.demo"].Demo
    assert demo.launched == {"count": 3, "span": (2, 6)}


def test_config_requires_a_program_name(programs_dir, monkeypatch, tmp_path, capsys):
    config = tmp_path / "demo.yml"
    config.write_text("count: 3\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["cli_launcher.py", "--config", str(config)])
    with pytest.raises(SystemExit) as exc:
        cli_launcher.main()
    assert exc.value.code == 1
    assert "program name" in capsys.readouterr().err


def test_config_rejects_an_unknown_program(programs_dir, monkeypatch, tmp_path, capsys):
    config = tmp_path / "demo.yml"
    config.write_text("program: Missing\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["cli_launcher.py", "--config", str(config)])
    with pytest.raises(SystemExit) as exc:
        cli_launcher.main()
    assert exc.value.code == 1
    assert "Unknown program" in capsys.readouterr().err


def test_program_option_is_removed(programs_dir, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["cli_launcher.py", "--program", "Demo"])
    with pytest.raises(SystemExit) as exc:
        cli_launcher.main()
    assert exc.value.code == 2
