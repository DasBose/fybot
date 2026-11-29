"""Kivy controls for Program IO Test mode."""

from __future__ import annotations

from typing import Any

from kivy.clock import Clock
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.uix.switch import Switch

from lib.ui.gui_widgets import (
    CONTROL_HEIGHT,
    TOUCH_FONT,
    IntStepper,
    TouchButton,
    make_scroll,
    wrapping_label,
)
from program_elements.program import Program

POLL_S = 0.15


class IOTestPanel(BoxLayout):
    """On/off switches, level controls, and input state displays driven by a Program's IO config."""

    def __init__(self, **kwargs) -> None:
        kwargs.setdefault("orientation", "vertical")
        kwargs.setdefault("spacing", dp(4))
        super().__init__(**kwargs)
        self._program: Program | None = None
        self._poll_ev = None
        self._built = False
        self._input_labels: dict[str, Label] = {}
        self._switches: dict[str, Switch] = {}
        self._steppers: dict[str, IntStepper] = {}

        self.status_label = Label(
            text="Waiting for IO…",
            font_size=TOUCH_FONT,
            halign="left",
            valign="middle",
            size_hint_y=None,
            height=CONTROL_HEIGHT,
        )
        self.status_label.bind(
            size=lambda inst, size: setattr(inst, "text_size", size)
        )
        self.add_widget(self.status_label)

        self._body = BoxLayout(
            orientation="vertical",
            size_hint_y=None,
            spacing=dp(6),
            padding=(0, dp(4)),
        )
        self._body.bind(minimum_height=self._body.setter("height"))
        self._scroll = make_scroll(self._body)
        self.add_widget(self._scroll)

    def attach(self, program: Program) -> None:
        self.detach()
        self._program = program
        self.status_label.text = "Waiting for IO…"
        self._poll()

    def detach(self) -> None:
        if self._poll_ev is not None:
            self._poll_ev.cancel()
            self._poll_ev = None
        self._program = None
        self._clear_body()
        self._built = False

    def _clear_body(self) -> None:
        self._body.clear_widgets()
        self._input_labels.clear()
        self._switches.clear()
        self._steppers.clear()

    def _poll(self, _dt: float | None = None) -> None:
        program = self._program
        if program is None:
            return

        try:
            if not self._built and program.io_ready.is_set():
                self._build_controls(program)
                self._built = True
                self.status_label.text = "IO Test active"

            if self._built:
                self._refresh_inputs(program)
        except Exception as exc:
            self.status_label.text = f"IO error: {exc}"
        finally:
            if self._program is program:
                if self._poll_ev is not None:
                    self._poll_ev.cancel()
                self._poll_ev = Clock.schedule_once(self._poll, POLL_S)

    def _build_controls(self, program: Program) -> None:
        self._clear_body()
        self._scroll.scroll_y = 1
        self._input_labels.clear()
        self._switches.clear()
        self._steppers.clear()

        if program.boolean_outputs:
            self._add_header("Boolean outputs")
            for key, output in program.boolean_outputs.items():
                self._add_boolean_row(key, output)

        if program.variable_outputs:
            self._add_header("Variable outputs")
            for key, output in program.variable_outputs.items():
                self._add_variable_row(key, output)

        if program.inputs:
            self._add_header("Inputs")
            for key, inp in program.inputs.items():
                self._add_input_row(key, inp)

        if not (program.boolean_outputs or program.variable_outputs or program.inputs):
            self._body.add_widget(
                wrapping_label("No IO channels configured for this program.")
            )

    def _add_header(self, text: str) -> None:
        self._body.add_widget(wrapping_label(text, height=dp(36)))

    def _add_row(self, name: str, control) -> None:
        row = BoxLayout(
            orientation="horizontal",
            size_hint_y=None,
            height=CONTROL_HEIGHT,
            spacing=dp(8),
        )
        row.add_widget(wrapping_label(name, height=CONTROL_HEIGHT))
        row.add_widget(control)
        self._body.add_widget(row)

    def _add_boolean_row(self, key: str, output: Any) -> None:
        switch = Switch(
            active=bool(output.get_value()),
            size_hint=(None, None),
            size=(dp(100), CONTROL_HEIGHT),
            pos_hint={"center_y": 0.5},
        )
        self._switches[key] = switch

        def on_active(_switch: Switch, active: bool, k: str = key) -> None:
            program = self._program
            if program is None or k not in program.boolean_outputs:
                return
            try:
                program.boolean_outputs[k].set_value(bool(active))
            except Exception as exc:
                self.status_label.text = f"Output error: {exc}"

        switch.bind(active=on_active)
        holder = BoxLayout(size_hint_x=None, width=dp(110))
        holder.add_widget(switch)
        self._add_row(output.name, holder)

    def _add_variable_row(self, key: str, output: Any) -> None:
        def apply_level(k: str = key) -> None:
            program = self._program
            stepper = self._steppers.get(k)
            if program is None or stepper is None or k not in program.variable_outputs:
                return
            try:
                program.variable_outputs[k].set_value(stepper.get_value())
            except Exception as exc:
                self.status_label.text = f"Output error: {exc}"

        stepper = IntStepper(
            value=int(output.get_value()),
            min_value=output.min_value,
            max_value=output.max_value,
            on_change=apply_level,
        )
        self._steppers[key] = stepper
        controls = BoxLayout(spacing=dp(8))
        controls.add_widget(stepper)
        controls.add_widget(
            TouchButton(
                text="Set",
                size_hint_x=None,
                width=dp(88),
                on_release=lambda *_args: apply_level(),
            )
        )
        self._add_row(output.name, controls)

    def _add_input_row(self, key: str, inp: Any) -> None:
        value = Label(
            text="Off",
            font_size=TOUCH_FONT,
            halign="left",
            valign="middle",
            size_hint_x=None,
            width=dp(120),
        )
        value.bind(size=lambda inst, size: setattr(inst, "text_size", size))
        self._input_labels[key] = value
        self._add_row(inp.name, value)

    def _refresh_inputs(self, program: Program) -> None:
        for key, label in self._input_labels.items():
            inp = program.inputs.get(key)
            if inp is None:
                continue
            try:
                label.text = "On" if inp.get_value() else "Off"
            except Exception:
                label.text = "Error"
