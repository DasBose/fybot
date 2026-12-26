"""Headless checks for the Kivy program launcher and IO test panel."""

from __future__ import annotations

import os
import textwrap
import time

os.environ.setdefault("KIVY_NO_ARGS", "1")
if not os.environ.get("DISPLAY") and os.path.exists("/tmp/.X11-unix/X0"):
    os.environ["DISPLAY"] = ":0"
runtime_dir = os.environ.get("XDG_RUNTIME_DIR", "")
if runtime_dir and not os.environ.get("WAYLAND_DISPLAY"):
    if os.path.exists(os.path.join(runtime_dir, "wayland-0")):
        os.environ["WAYLAND_DISPLAY"] = "wayland-0"

from kivy.config import Config

Config.set("graphics", "window_state", "hidden")

import pytest
import program_launcher
from lib.ui.gui_widgets import IntStepper
from kivy.core.window import Window
from kivy.uix.popup import Popup
from kivy.uix.vkeyboard import VKeyboard
from program_launcher import ProgramLauncher

DEMO_SOURCE = textwrap.dedent(
    '''
    from program_elements.program import (
        BooleanOutput,
        BooleanParameter,
        DigitalInput,
        EnumParameter,
        IntegerParameter,
        Program,
        RangeParameter,
        StringParameter,
        VariableOutput,
    )


    class Demo(Program):
        NAME = "Demo"
        PARAMETERS = {
            "count": IntegerParameter("Count", 0, 10, 2),
            "enabled": BooleanParameter("Enabled", True),
            "mode": EnumParameter("Mode", ["Fast", "Slow"], "Slow"),
            "label": StringParameter("Label", "hello"),
            "span": RangeParameter("Span", 0, 20, (1, 4)),
        }

        def run(self):
            self.ran_with = {
                name: self.get_parameter(name) for name in self.PARAMETERS
            }
            self.main_stop_event.wait(timeout=5)

        def io_test(self):
            self.bool_calls = []
            self.level_calls = []
            self.boolean_outputs = {
                "pump": BooleanOutput(
                    "Pump", lambda on: self.bool_calls.append(bool(on))
                ),
            }
            self.variable_outputs = {
                "level": VariableOutput(
                    "Level",
                    0,
                    10,
                    lambda value: self.level_calls.append(int(value)),
                    default_value=3,
                ),
            }
            self.inputs = {
                "button": DigitalInput("Button", lambda: True),
            }
            self.io_ready.set()
            try:
                self.main_stop_event.wait(timeout=5)
            finally:
                self.clear_io()
    '''
)


@pytest.fixture(autouse=True)
def _dismiss_popups():
    yield
    for child in list(Window.children):
        if isinstance(child, Popup):
            child.dismiss()


@pytest.fixture
def programs_dir(tmp_path, monkeypatch):
    programs = tmp_path / "programs"
    programs.mkdir()
    (programs / "demo.py").write_text(DEMO_SOURCE, encoding="utf-8")
    monkeypatch.setattr(program_launcher, "PROGRAMS_DIR", programs)
    monkeypatch.setattr(program_launcher, "LOGS_DIR", tmp_path / "logs")
    yield programs
    import sys

    sys.modules.pop("programs.demo", None)


def _popup_titles() -> list[str]:
    return [child.title for child in Window.children if isinstance(child, Popup)]


def test_int_stepper_clamps_and_rejects_blank():
    stepper = IntStepper(value=1, min_value=0, max_value=3)
    stepper._nudge(1)
    assert stepper.get_value() == 2
    stepper._nudge(10)
    assert stepper.get_value() == 3
    stepper._nudge(-10)
    assert stepper.get_value() == 0
    stepper.field.text = ""
    with pytest.raises(ValueError):
        stepper.get_value()


def test_loads_and_applies_every_parameter_type(programs_dir):
    launcher = ProgramLauncher()
    try:
        assert launcher.status_label.text == "Loaded Demo"
        widgets = launcher.param_widgets
        assert set(widgets) == {"count", "enabled", "mode", "label", "span"}
        widgets["count"]["stepper"].field.text = "3"
        widgets["enabled"]["switch"].active = False
        widgets["mode"]["spinner"].text = "Fast"
        widgets["label"]["field"].text = "world"
        widgets["span"]["low"].field.text = "2"
        widgets["span"]["high"].field.text = "6"
        launcher._apply_parameters()
        program = launcher.program_instance
        assert program is not None
        assert program.get_parameter("count") == 3
        assert program.get_parameter("enabled") is False
        assert program.get_parameter("mode") == "Fast"
        assert program.get_parameter("label") == "world"
        assert program.get_parameter("span") == (2, 6)
    finally:
        launcher.shutdown()


def test_string_field_opens_the_touch_keyboard(programs_dir):
    launcher = ProgramLauncher()
    field = launcher.param_widgets["label"]["field"]
    try:
        field.focus = True
        assert any(isinstance(child, VKeyboard) for child in Window.children)
    finally:
        field.focus = False
        Window.release_all_keyboards()
        launcher.shutdown()


def test_open_config_chooser(programs_dir):
    launcher = ProgramLauncher()
    try:
        launcher.open_config_chooser()
        assert "Load config" in _popup_titles()
    finally:
        launcher.shutdown()


def test_load_config_file_fills_the_form(programs_dir, tmp_path):
    config = tmp_path / "demo.yml"
    config.write_text(
        "program: Demo\ncount: 7\nenabled: false\nmode: Fast\nlabel: loaded\nspan:\n- 2\n- 9\n",
        encoding="utf-8",
    )
    launcher = ProgramLauncher()
    try:
        launcher.param_widgets["count"]["stepper"].field.text = "4"
        launcher.load_config_file(config)
        widgets = launcher.param_widgets
        assert launcher.program_spinner.text == "Demo"
        assert widgets["count"]["stepper"].get_value() == 7
        assert widgets["enabled"]["switch"].active is False
        assert widgets["mode"]["spinner"].text == "Fast"
        assert widgets["label"]["field"].text == "loaded"
        assert (
            widgets["span"]["low"].get_value(),
            widgets["span"]["high"].get_value(),
        ) == (2, 9)
        assert launcher.status_label.text == "Loaded config demo.yml"
        launcher._apply_parameters()
        assert launcher.program_instance.get_parameter("count") == 7
    finally:
        launcher.shutdown()


def test_load_config_file_keeps_the_form_when_invalid(programs_dir, tmp_path):
    config = tmp_path / "bad.yml"
    config.write_text("program: Demo\ncount: 99\n", encoding="utf-8")
    launcher = ProgramLauncher()
    try:
        launcher.param_widgets["count"]["stepper"].field.text = "4"
        launcher.load_config_file(config)
        assert launcher.param_widgets["count"]["stepper"].get_value() == 4
        assert launcher.status_label.text == "Config not loaded"
        assert "Load Config" in _popup_titles()
    finally:
        launcher.shutdown()


def test_load_config_is_locked_while_running(programs_dir, tmp_path):
    config = tmp_path / "demo.yml"
    config.write_text("program: Demo\ncount: 7\n", encoding="utf-8")
    launcher = ProgramLauncher()
    try:
        launcher.run_program()
        assert launcher.load_config_button.disabled
        launcher.load_config_file(config)
        assert "Program Running" in _popup_titles()
        assert launcher.param_widgets["count"]["stepper"].get_value() == 2
    finally:
        launcher.shutdown()


def test_invalid_parameter_does_not_start(programs_dir):
    launcher = ProgramLauncher()
    try:
        launcher.param_widgets["label"]["field"].text = ""
        launcher.run_program()
        assert launcher.run_thread is None
        assert launcher.status_label.text == "Invalid parameters"
        assert "Invalid Parameters" in _popup_titles()
    finally:
        launcher.shutdown()


def test_run_locks_selection_until_stop(programs_dir):
    launcher = ProgramLauncher()
    try:
        launcher.run_program()
        assert launcher.run_thread is not None
        assert launcher.run_button.disabled
        assert launcher.stop_button.disabled is False
        assert launcher.program_spinner.disabled
        deadline = time.time() + 2
        while time.time() < deadline:
            ran_with = getattr(launcher.program_instance, "ran_with", None)
            if ran_with is not None:
                break
            time.sleep(0.02)
        assert launcher.program_instance.ran_with["count"] == 2
        launcher.reload_programs()
        assert "Program Running" in _popup_titles()
        assert launcher._program_is_running()
    finally:
        launcher.shutdown()
        assert launcher.run_thread is None
        assert launcher.status_label.text == "Finished"


def test_io_test_controls_drive_program_outputs(programs_dir):
    launcher = ProgramLauncher()
    try:
        launcher.run_io_test()
        program = launcher.program_instance
        assert program is not None
        assert launcher.io_section.parent is launcher.content
        deadline = time.time() + 2
        while not program.io_ready.is_set() and time.time() < deadline:
            time.sleep(0.02)
        assert program.io_ready.is_set()
        assert launcher.io_panel is not None
        launcher.io_panel._poll()
        assert launcher.io_panel._built
        assert launcher.io_panel.status_label.text == "IO Test active"
        assert launcher.io_panel._input_labels["button"].text == "On"

        launcher.io_panel._switches["pump"].active = True
        assert program.bool_calls == [True]

        stepper = launcher.io_panel._steppers["level"]
        assert stepper.get_value() == 3
        stepper.field.text = "8"
        stepper.on_change()
        assert program.level_calls[-1] == 8

        stepper.field.text = "99"
        stepper.on_change()
        assert launcher.io_panel.status_label.text.startswith("Output error:")
    finally:
        launcher.shutdown()
        assert launcher.params_section.parent is launcher.content


def test_empty_program_directory(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setattr(program_launcher, "PROGRAMS_DIR", empty)
    monkeypatch.setattr(program_launcher, "LOGS_DIR", tmp_path / "logs")
    launcher = ProgramLauncher()
    try:
        assert "No programs found" in launcher.status_label.text
        launcher.run_program()
        assert "Run" in _popup_titles()
        assert launcher.run_thread is None
    finally:
        launcher.shutdown()
