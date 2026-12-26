#!/usr/bin/env python3
"""GUI launcher for configurable programs in the programs/ directory."""

from __future__ import annotations

import os
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

os.environ.setdefault("KIVY_NO_ARGS", "1")

from kivy.config import Config

Config.set("graphics", "width", "800")
Config.set("graphics", "height", "480")
Config.set("graphics", "minimum_width", "420")
Config.set("graphics", "minimum_height", "480")
Config.set("graphics", "resizable", "1")
Config.set("input", "mouse", "mouse,multitouch_on_demand")
Config.set("kivy", "exit_on_escape", "1")
Config.set("kivy", "keyboard_mode", "systemanddock")
Config.set("kivy", "log_level", "warning")

from loguru import logger
from kivy.logger import LOG_LEVELS, Logger

Logger.setLevel(LOG_LEVELS["warning"])
from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window

# Nested parameter rows schedule many layout passes. Let the first frame finish them.
Clock.max_iteration = 250
# Keep the focused field above the docked touch keyboard.
Window.softinput_mode = "below_target"
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.filechooser import FileChooserListView
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.switch import Switch
from kivy.uix.textinput import TextInput

ROOT = Path(__file__).resolve().parent
PROGRAMS_DIR = ROOT / "programs"
LOGS_DIR = ROOT / "logs"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lib.ui.gui_widgets import (
    CONTROL_HEIGHT,
    TOUCH_FONT,
    IntStepper,
    TouchButton,
    TouchSpinner,
    make_scroll,
    show_message,
    wrapping_label,
)
from cli_launcher import apply_parameters, load_config, discover_programs
from lib.runner_client import hardware_lock, request
from lib.ui.io_test_panel import IOTestPanel
from program_elements.program import (
    BooleanParameter,
    EnumParameter,
    IntegerParameter,
    Program,
    RangeParameter,
    StringParameter,
)


class ProgramLauncher(BoxLayout):
    """Kivy UI to select a :class:`Program`, edit its PARAMETERS, and submit it to fybot.service."""

    def __init__(self, **kwargs) -> None:
        kwargs.setdefault("orientation", "vertical")
        super().__init__(**kwargs)
        self.program_classes = discover_programs(PROGRAMS_DIR)
        self.program_instance: Program | None = None
        self.running_program: Program | None = None
        self.param_widgets: dict[str, dict[str, Any]] = {}
        self.remote_id = None
        self.run_thread: threading.Thread | None = None
        self._run_mode: str | None = None  # "run" | "io_test"
        self._log_sink_id: int | None = None
        self._loaded_name: str | None = None
        self._suppress_program_event = False
        self._shutting_down = False
        self._config_dir = ROOT
        self.io_panel: IOTestPanel | None = None

        self._build_selector()
        self._build_parameters_area()
        self._build_actions()

        self._suppress_program_event = True
        if self.program_classes:
            first = next(iter(self.program_classes))
            self.program_spinner.text = first
        self._suppress_program_event = False

        if self.program_classes:
            self.load_program()
        else:
            self.status_label.text = f"No programs found in {PROGRAMS_DIR}"

        self.program_spinner.bind(text=self._on_program_text)
        self._poll_service()
        self.poll_timer = Clock.schedule_interval(self._poll_service, 1)

    def _build_selector(self) -> None:
        frame = BoxLayout(
            orientation="horizontal",
            size_hint_y=None,
            height=dp(72),
            padding=dp(8),
            spacing=dp(8),
        )
        program_label = Label(
            text="Program",
            font_size=TOUCH_FONT,
            halign="left",
            valign="middle",
            size_hint_x=None,
            width=dp(110),
        )
        program_label.bind(size=lambda inst, size: setattr(inst, "text_size", size))
        frame.add_widget(program_label)

        self.program_spinner = TouchSpinner(
            text="",
            values=sorted(self.program_classes),
        )
        frame.add_widget(self.program_spinner)

        self.reload_button = TouchButton(
            text="Reload",
            size_hint_x=None,
            width=dp(130),
            on_release=lambda *_args: self.reload_programs(),
        )
        frame.add_widget(self.reload_button)
        self.add_widget(frame)

        load_bar = BoxLayout(
            size_hint_y=None,
            height=dp(64),
            padding=(dp(10), dp(4), dp(10), dp(4)),
        )
        self.load_config_button = TouchButton(
            text="Load config",
            on_release=lambda *_args: self.open_config_chooser(),
        )
        load_bar.add_widget(self.load_config_button)
        self.add_widget(load_bar)

    def _build_parameters_area(self) -> None:
        self.content = BoxLayout(
            orientation="vertical",
            padding=(dp(10), 0, dp(10), dp(10)),
            spacing=dp(4),
        )

        self.param_box = BoxLayout(
            orientation="vertical",
            size_hint_y=None,
            spacing=dp(8),
            padding=(0, dp(4)),
        )
        self.param_box.bind(minimum_height=self.param_box.setter("height"))
        self._param_scroll = make_scroll(self.param_box)

        self.params_section = BoxLayout(orientation="vertical", spacing=dp(4))
        self.params_section.add_widget(wrapping_label("Parameters", height=dp(36)))
        self.params_section.add_widget(self._param_scroll)

        self.io_section = BoxLayout(orientation="vertical", spacing=dp(4))
        self.io_section.add_widget(wrapping_label("IO Test", height=dp(36)))
        self.io_panel = IOTestPanel()
        self.io_section.add_widget(self.io_panel)

        self.content.add_widget(self.params_section)
        self.add_widget(self.content)

    def _build_actions(self) -> None:
        frame = BoxLayout(
            orientation="horizontal",
            size_hint_y=None,
            height=dp(72),
            padding=dp(8),
            spacing=dp(8),
        )
        self.run_button = TouchButton(text="Run", on_release=lambda *_args: self.run_program())
        self.io_test_button = TouchButton(
            text="IO Test", on_release=lambda *_args: self.run_io_test()
        )
        self.stop_button = TouchButton(
            text="Stop",
            disabled=True,
            on_release=lambda *_args: self.stop_program(),
        )
        self.status_label = Label(
            text="Ready",
            font_size=TOUCH_FONT,
            halign="left",
            valign="middle",
            shorten=True,
            shorten_from="right",
        )
        self.status_label.bind(size=lambda inst, size: setattr(inst, "text_size", size))
        frame.add_widget(self.run_button)
        frame.add_widget(self.io_test_button)
        frame.add_widget(self.stop_button)
        frame.add_widget(self.status_label)
        self.add_widget(frame)

    def _on_program_text(self, _spinner, text: str) -> None:
        if self._suppress_program_event or not text:
            return
        self.load_program()

    def _set_spinner_text(self, text: str) -> None:
        self._suppress_program_event = True
        try:
            self.program_spinner.text = text
        finally:
            self._suppress_program_event = False

    def _show_params_view(self) -> None:
        if self.io_panel is not None:
            self.io_panel.detach()
        if self.params_section.parent is not self.content:
            self.content.clear_widgets()
            self.content.add_widget(self.params_section)

    def _show_io_test_view(self, program: Program) -> None:
        if self.io_section.parent is not self.content:
            self.content.clear_widgets()
            self.content.add_widget(self.io_section)
        if self.io_panel is not None:
            self.io_panel.attach(program)

    def _program_is_running(self) -> bool:
        return self.remote_id is not None or self.run_thread is not None

    def _set_program_selection_locked(self, locked: bool) -> None:
        self.program_spinner.disabled = locked
        self.reload_button.disabled = locked
        self.load_config_button.disabled = locked

    def reload_programs(self) -> None:
        if self._program_is_running():
            show_message(
                "Program Running", "Stop the program before reloading programs."
            )
            return
        self.program_classes = discover_programs(PROGRAMS_DIR)
        names = sorted(self.program_classes)
        current = self.program_spinner.text
        self._suppress_program_event = True
        try:
            self.program_spinner.values = names
            if names:
                if current not in names:
                    self.program_spinner.text = names[0]
            else:
                self.program_spinner.text = ""
        finally:
            self._suppress_program_event = False
        if names:
            self.load_program()
            self.status_label.text = "Programs reloaded"
        else:
            self.clear_parameters()
            self.status_label.text = f"No programs found in {PROGRAMS_DIR}"

    def clear_parameters(self) -> None:
        self.param_box.clear_widgets()
        self.param_widgets.clear()
        self.program_instance = None
        self._loaded_name = None

    def load_program(self) -> None:
        if self._suppress_program_event:
            return
        if self._program_is_running():
            show_message(
                "Program Running", "Stop the program before switching programs."
            )
            if self._loaded_name:
                self._set_spinner_text(self._loaded_name)
            return
        name = self.program_spinner.text
        program_class = self.program_classes.get(name)
        if program_class is None:
            self.clear_parameters()
            return

        self.clear_parameters()

        try:
            self.program_instance = program_class()
        except Exception as exc:
            show_message("Load Error", f"Could not instantiate {name}:\n{exc}")
            self.status_label.text = "Load failed"
            return

        self._loaded_name = name
        self._param_scroll.scroll_y = 1
        parameters = self.program_instance.PARAMETERS
        if not parameters:
            self.param_box.add_widget(wrapping_label("No configurable parameters."))
        else:
            for key, param in parameters.items():
                self._add_parameter_row(key, param)

        self.status_label.text = f"Loaded {name}"

    def open_config_chooser(self) -> None:
        if self._program_is_running():
            show_message(
                "Program Running", "Stop the program before loading a config."
            )
            return

        start = self._config_dir if self._config_dir.is_dir() else ROOT
        chooser = FileChooserListView(
            path=str(start),
            filters=["*.yml", "*.yaml"],
        )
        path_field = TextInput(
            text="",
            font_size=TOUCH_FONT,
            multiline=False,
            size_hint_y=None,
            height=CONTROL_HEIGHT,
            hint_text="Config file",
            padding=[dp(8), dp(12), dp(8), dp(12)],
            write_tab=False,
        )

        def use_selection(_chooser, selection) -> None:
            if selection:
                path_field.text = selection[0]

        chooser.bind(selection=use_selection)

        popup = Popup(
            title="Load config",
            title_size=TOUCH_FONT,
            size_hint=(0.92, 0.92),
            auto_dismiss=False,
        )

        def close(*_args) -> None:
            self._config_dir = Path(chooser.path)
            popup.dismiss()

        def load_selected(*_args) -> None:
            chosen = path_field.text.strip()
            if not chosen and chooser.selection:
                chosen = chooser.selection[0]
            close()
            if not chosen:
                show_message("Load Config", "Choose a config file.")
                return
            self.load_config_file(Path(chosen).expanduser())

        def submit(_chooser, selection, _touch) -> None:
            if selection:
                path_field.text = selection[0]
            load_selected()

        chooser.bind(on_submit=submit)

        buttons = BoxLayout(
            size_hint_y=None,
            height=CONTROL_HEIGHT,
            spacing=dp(8),
        )
        buttons.add_widget(TouchButton(text="Cancel", on_release=close))
        buttons.add_widget(TouchButton(text="Load", on_release=load_selected))

        body = BoxLayout(orientation="vertical", padding=dp(8), spacing=dp(8))
        body.add_widget(path_field)
        body.add_widget(chooser)
        body.add_widget(buttons)
        popup.content = body
        popup.open()

    def load_config_file(self, path: Path) -> None:
        if self._program_is_running():
            show_message(
                "Program Running", "Stop the program before loading a config."
            )
            return
        if not path.is_file():
            show_message("Load Config", f"File not found:\n{path}")
            return

        try:
            program_name, parameters = load_config(path)
        except ValueError as exc:
            show_message("Load Config", str(exc))
            return
        if program_name not in self.program_classes:
            show_message("Load Config", f"Unknown program: {program_name}")
            return

        switched = self._loaded_name != program_name
        if switched:
            self._set_spinner_text(program_name)
            self.load_program()
        if self.program_instance is None or self._loaded_name != program_name:
            return

        previous = {
            key: param.get_value()
            for key, param in self.program_instance.PARAMETERS.items()
        }
        try:
            apply_parameters(self.program_instance, parameters)
        except ValueError as exc:
            for key, value in previous.items():
                self.program_instance.set_parameter(key, value)
            if switched:
                self._sync_widgets_from_program()
            show_message("Load Config", str(exc))
            self.status_label.text = "Config not loaded"
            return

        self._config_dir = path.parent
        self._sync_widgets_from_program()
        self._show_params_view()
        self.status_label.text = f"Loaded config {path.name}"

    def _sync_widgets_from_program(self) -> None:
        if self.program_instance is None:
            return
        for key, widgets in self.param_widgets.items():
            value = self.program_instance.get_parameter(key)
            kind = widgets["type"]
            if kind == "int":
                widgets["stepper"].set_value(int(value))
            elif kind == "bool":
                widgets["switch"].active = bool(value)
            elif kind == "enum":
                widgets["spinner"].text = str(value)
            elif kind == "string":
                widgets["field"].text = str(value)
            elif kind == "range":
                low, high = value
                widgets["low"].set_value(int(low))
                widgets["high"].set_value(int(high))

    def _add_block(self, title: str, control) -> None:
        block = BoxLayout(
            orientation="vertical",
            size_hint_y=None,
            spacing=dp(4),
            padding=(0, dp(4)),
        )
        label = wrapping_label(title)
        control.size_hint_y = None
        if control.height < CONTROL_HEIGHT:
            control.height = CONTROL_HEIGHT
        block.add_widget(label)
        block.add_widget(control)

        def _sync(*_args) -> None:
            block.height = label.height + control.height + dp(12)

        label.bind(height=_sync)
        control.bind(height=_sync)
        _sync()
        self.param_box.add_widget(block)

    def _add_parameter_row(self, key: str, param: Any) -> None:
        title = getattr(param, "name", key)

        if isinstance(param, IntegerParameter):
            stepper = IntStepper(
                value=param.get_value(),
                min_value=param.min_value,
                max_value=param.max_value,
            )
            self._add_block(title, stepper)
            self.param_widgets[key] = {"type": "int", "stepper": stepper}

        elif isinstance(param, BooleanParameter):
            switch = Switch(
                active=bool(param.get_value()),
                size_hint=(None, None),
                size=(dp(100), CONTROL_HEIGHT),
                pos_hint={"center_y": 0.5},
            )
            holder = BoxLayout(size_hint_y=None, height=CONTROL_HEIGHT)
            holder.add_widget(switch)
            self._add_block(title, holder)
            self.param_widgets[key] = {"type": "bool", "switch": switch}

        elif isinstance(param, EnumParameter):
            spinner = TouchSpinner(
                text=param.get_value(),
                values=sorted(param.values),
                size_hint_y=None,
                height=CONTROL_HEIGHT,
            )
            self._add_block(title, spinner)
            self.param_widgets[key] = {"type": "enum", "spinner": spinner}

        elif isinstance(param, StringParameter):
            field = TextInput(
                text=param.get_value(),
                font_size=TOUCH_FONT,
                multiline=False,
                size_hint_y=None,
                height=CONTROL_HEIGHT,
                padding=[dp(8), dp(12), dp(8), dp(12)],
                write_tab=False,
            )
            self._add_block(title, field)
            self.param_widgets[key] = {"type": "string", "field": field}

        elif isinstance(param, RangeParameter):
            low, high = param.get_value()
            low_stepper = IntStepper(
                value=low,
                min_value=param.min_value,
                max_value=param.max_value,
            )
            high_stepper = IntStepper(
                value=high,
                min_value=param.min_value,
                max_value=param.max_value,
            )
            range_box = BoxLayout(
                orientation="horizontal",
                size_hint_y=None,
                height=CONTROL_HEIGHT,
                spacing=dp(6),
            )
            to_label = Label(
                text="to",
                font_size=TOUCH_FONT,
                size_hint_x=None,
                width=dp(36),
            )
            range_box.add_widget(low_stepper)
            range_box.add_widget(to_label)
            range_box.add_widget(high_stepper)
            self._add_block(title, range_box)
            self.param_widgets[key] = {
                "type": "range",
                "low": low_stepper,
                "high": high_stepper,
            }

    def _apply_parameters(self) -> None:
        if self.program_instance is None:
            raise RuntimeError("No program loaded")

        for key, widgets in self.param_widgets.items():
            param_type = widgets["type"]
            if param_type == "int":
                value = widgets["stepper"].get_value()
            elif param_type == "bool":
                value = bool(widgets["switch"].active)
            elif param_type == "enum":
                value = widgets["spinner"].text
            elif param_type == "string":
                value = widgets["field"].text
            elif param_type == "range":
                value = (widgets["low"].get_value(), widgets["high"].get_value())
            else:
                continue
            self.program_instance.set_parameter(key, value)

    def _safe_log_stem(self, name: str) -> str:
        stem = "".join(c if c.isalnum() or c in "-_" else "_" for c in name).strip("_")
        return stem or "program"

    def _setup_run_logging(self, program: Program) -> Path:
        program_name = getattr(program, "NAME", None) or self.program_spinner.text
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        log_file = LOGS_DIR / f"{timestamp}_{self._safe_log_stem(program_name)}.log"

        if self._log_sink_id is not None:
            logger.remove(self._log_sink_id)
            self._log_sink_id = None

        self._log_sink_id = logger.add(
            log_file,
            format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level:<8} | {name}:{function}:{line} - {message}",
            level="DEBUG",
            encoding="utf-8",
        )
        logger.info(f"Launcher: Logging to {log_file}")
        logger.info(f"Launcher: Running program {program.NAME} with parameters:")
        for key, value in program.PARAMETERS.items():
            logger.info(f"Launcher: {key} = {value.get_value()}")
        return log_file

    def _teardown_run_logging(self) -> None:
        if self._log_sink_id is not None:
            logger.remove(self._log_sink_id)
            self._log_sink_id = None

    def _begin_program_thread(
        self, program: Program, mode: str, entry: Any, status_prefix: str
    ) -> None:
        log_file = self._setup_run_logging(program)
        self.running_program = program
        self._run_mode = mode
        self.run_button.disabled = True
        self.io_test_button.disabled = True
        self.stop_button.disabled = False
        self._set_program_selection_locked(True)
        self.status_label.text = f"{status_prefix} ({log_file.name})"

        def target() -> None:
            try:
                entry()
            except Exception as exc:
                Clock.schedule_once(
                    lambda _dt, e=exc: show_message("Program Error", str(e)), 0
                )
            finally:
                Clock.schedule_once(lambda _dt: self._on_program_finished(), 0)

        self.run_thread = threading.Thread(target=target, daemon=True)
        self.run_thread.start()

    def run_program(self) -> None:
        if self.program_instance is None:
            show_message("Run", "Select a program first.")
            return
        if self._program_is_running():
            show_message("Run", "A program is already running.")
            return

        try:
            self._apply_parameters()
        except ValueError as exc:
            show_message("Invalid Parameters", str(exc))
            self.status_label.text = "Invalid parameters"
            return

        program = self.program_instance
        self._show_params_view()
        try:
            info = request(
                "start",
                program=type(program).__name__,
                parameters={k: p.get_value() for k, p in program.PARAMETERS.items()},
            )
            self.remote_id = info["id"]
            self._display_status(info)
        except (OSError, ValueError) as exc:
            show_message("Run", str(exc))

    def _poll_service(self, *_args):
        if self.run_thread is not None:
            return
        try:
            self._display_status(request("status"))
        except (OSError, ValueError):
            self.status_label.text = "Service unavailable. Run status unknown."

    def _display_status(self, info):
        active = info["state"] in ("running", "stopping")
        if active:
            if self.remote_id != info["id"]:
                self.remote_id = None
                name = info["program"]
                if name in self.program_classes:
                    self._set_spinner_text(name)
                    self.load_program()
                    if self.program_instance:
                        try:
                            apply_parameters(self.program_instance, info["parameters"])
                            self._sync_widgets_from_program()
                        except (ValueError, TypeError, IndexError) as exc:
                            show_message("Cannot display running parameters", str(exc))
                else:
                    self.clear_parameters()
                self.remote_id = info["id"]
            self.status_label.text = f"{info['program']} {info['state']} ({info['elapsed']}s)"
        elif self.remote_id:
            if info["id"] != self.remote_id:
                self.status_label.text = "Run changed or service restarted"
            else:
                self.status_label.text = info.get("failure") or "Finished"
            self.remote_id = None
        elif self.status_label.text.startswith("Service unavailable"):
            self.status_label.text = "Ready"
        self._set_program_selection_locked(active)
        self.param_box.disabled = active
        self.run_button.disabled = self.io_test_button.disabled = active
        self.stop_button.disabled = not active

    def run_io_test(self) -> None:
        if self.program_instance is None:
            show_message("IO Test", "Select a program first.")
            return
        if self._program_is_running():
            show_message("IO Test", "A program is already running.")
            return

        try:
            self._apply_parameters()
        except ValueError as exc:
            show_message("Invalid Parameters", str(exc))
            self.status_label.text = "Invalid parameters"
            return

        program = self.program_instance
        try:
            lock = hardware_lock()
        except (ValueError, OSError) as exc:
            show_message("IO Test", str(exc))
            return

        program.clear_io()
        program.main_stop_event.clear()

        def test():
            with lock:
                program.io_test()

        self._show_io_test_view(program)
        self._begin_program_thread(program, "io_test", test, "IO Test...")

    def stop_program(self) -> None:
        if self.remote_id:
            try:
                self._display_status(request("stop", id=self.remote_id))
            except (ValueError, OSError) as exc:
                show_message("Stop", str(exc))
            return
        if self.running_program is None:
            return
        if self.run_thread is None or not self.run_thread.is_alive():
            return
        self.running_program.stop()
        logger.info("Launcher: Stop requested")
        self.status_label.text = "Stopping..."

    def shutdown(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        self.poll_timer.cancel()
        if self.io_panel is not None:
            self.io_panel.detach()
        thread = self.run_thread
        if thread is not None and thread.is_alive():
            self.stop_program()
            thread.join(timeout=30.0)
            if thread.is_alive():
                logger.warning(
                    "Launcher: Timed out waiting for program to stop on window close"
                )
        if self.running_program is not None or self._log_sink_id is not None:
            self._on_program_finished()

    def _on_program_finished(self) -> None:
        if (
            self.running_program is None
            and self._log_sink_id is None
            and self.run_thread is None
            and self._run_mode is None
        ):
            return
        logger.info("Launcher: Program finished")
        self._teardown_run_logging()
        was_io_test = self._run_mode == "io_test"
        self.running_program = None
        self.run_thread = None
        self._run_mode = None
        self.run_button.disabled = False
        self.io_test_button.disabled = False
        self.stop_button.disabled = True
        self._set_program_selection_locked(False)
        if was_io_test:
            self._show_params_view()
        self.status_label.text = "Finished"


class ProgramLauncherApp(App):
    title = "FYBot Program Launcher"

    def build(self):
        self.launcher = ProgramLauncher()
        return self.launcher

    def on_start(self):
        Window.maximize()

    def on_stop(self):
        self.launcher.shutdown()

    def open_settings(self, *largs):
        return False


def main() -> None:
    PROGRAMS_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    ProgramLauncherApp().run()


if __name__ == "__main__":
    main()
