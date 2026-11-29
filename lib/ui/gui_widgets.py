"""Touch-sized Kivy widgets shared by the program launcher."""

from __future__ import annotations

from collections.abc import Callable

from kivy.clock import Clock
from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner, SpinnerOption
from kivy.uix.textinput import TextInput

TOUCH_FONT = sp(18)
CONTROL_HEIGHT = dp(48)


class TouchButton(Button):
    def __init__(self, **kwargs):
        kwargs.setdefault("font_size", TOUCH_FONT)
        super().__init__(**kwargs)


class TouchSpinnerOption(SpinnerOption):
    def __init__(self, **kwargs):
        kwargs.setdefault("font_size", TOUCH_FONT)
        super().__init__(**kwargs)


class TouchSpinner(Spinner):
    """Dropdown whose rows stay large enough to hit with a finger."""

    def __init__(self, **kwargs):
        kwargs.setdefault("font_size", TOUCH_FONT)
        kwargs.setdefault("sync_height", True)
        kwargs.setdefault("option_cls", TouchSpinnerOption)
        kwargs.setdefault("text_autoupdate", False)
        super().__init__(**kwargs)
        if self._dropdown is not None:
            self._dropdown.max_height = dp(480)


class IntStepper(BoxLayout):
    """Integer field with touch +/- buttons. Holding a button repeats the step."""

    def __init__(
        self,
        value: int,
        min_value: int,
        max_value: int,
        *,
        on_change: Callable[[], None] | None = None,
        **kwargs,
    ) -> None:
        kwargs.setdefault("spacing", dp(4))
        kwargs.setdefault("size_hint_y", None)
        kwargs.setdefault("height", CONTROL_HEIGHT)
        super().__init__(**kwargs)
        self.min_value = min_value
        self.max_value = max_value
        self.on_change = on_change
        self._hold_ev = None
        self._repeat_ev = None

        down = TouchButton(text="-", size_hint_x=None, width=CONTROL_HEIGHT)
        self.field = TextInput(
            text=str(int(value)),
            font_size=TOUCH_FONT,
            multiline=False,
            halign="center",
            input_filter="int",
            padding=[dp(6), dp(12), dp(6), dp(12)],
            write_tab=False,
        )
        up = TouchButton(text="+", size_hint_x=None, width=CONTROL_HEIGHT)
        self.add_widget(down)
        self.add_widget(self.field)
        self.add_widget(up)
        self._bind_repeat(down, -1)
        self._bind_repeat(up, 1)
        self.field.bind(focus=self._on_focus)
        self.field.bind(on_text_validate=lambda *_args: self._emit_change())
        self.bind(parent=self._release_hold_when_removed)

    def _on_focus(self, _instance, focused: bool) -> None:
        if not focused:
            self._emit_change()

    def _emit_change(self) -> None:
        if self.on_change is not None:
            self.on_change()

    def _bind_repeat(self, button: Button, delta: int) -> None:
        button.bind(on_press=lambda *_args: self._start_hold(delta))
        button.bind(on_release=lambda *_args: self._stop_hold())
        button.bind(on_touch_up=lambda *_args: self._stop_hold())

    def _start_hold(self, delta: int) -> None:
        self._stop_hold()
        self._nudge(delta)
        self._hold_ev = Clock.schedule_once(lambda _dt: self._begin_repeat(delta), 0.4)

    def _begin_repeat(self, delta: int) -> None:
        self._hold_ev = None
        self._repeat_ev = Clock.schedule_interval(lambda _dt: self._nudge(delta), 0.08)

    def _stop_hold(self) -> None:
        if self._hold_ev is not None:
            self._hold_ev.cancel()
            self._hold_ev = None
        if self._repeat_ev is not None:
            self._repeat_ev.cancel()
            self._repeat_ev = None

    def _nudge(self, delta: int) -> None:
        try:
            current = self.get_value()
        except ValueError:
            current = self.min_value if delta > 0 else self.max_value
        new_value = max(self.min_value, min(self.max_value, current + delta))
        if self.field.text.strip() == str(new_value):
            return
        self.field.text = str(new_value)
        self._emit_change()

    def _release_hold_when_removed(self, _instance, parent) -> None:
        if parent is None:
            self._stop_hold()

    def set_value(self, value: int) -> None:
        value = max(self.min_value, min(self.max_value, int(value)))
        self.field.text = str(value)

    def get_value(self) -> int:
        text = self.field.text.strip()
        if text in ("", "+", "-"):
            raise ValueError("Enter a whole number")
        try:
            return int(text)
        except ValueError as exc:
            raise ValueError(f"Invalid whole number: {text}") from exc


def wrapping_label(text: str, *, height: float | None = None) -> Label:
    """Left-aligned label. With no fixed height, it grows to fit wrapped text."""
    label = Label(
        text=text,
        font_size=TOUCH_FONT,
        halign="left",
        valign="middle",
        size_hint_y=None,
        height=CONTROL_HEIGHT if height is None else height,
    )

    def _sync_width(instance: Label, width: float) -> None:
        if height is None:
            instance.text_size = (width, None)
        else:
            instance.text_size = (width, height)

    def _sync_height(instance: Label, texture_size: tuple[float, float]) -> None:
        if height is None:
            instance.height = max(dp(32), texture_size[1])

    label.bind(width=_sync_width, texture_size=_sync_height)
    return label


def make_scroll(child) -> ScrollView:
    scroll = ScrollView(
        do_scroll_x=False,
        scroll_type=["bars", "content"],
        bar_width=dp(16),
        bar_color=(0.75, 0.75, 0.75, 0.9),
        bar_inactive_color=(0.6, 0.6, 0.6, 0.45),
    )
    scroll.add_widget(child)
    return scroll


def show_message(title: str, message: str) -> None:
    label = Label(
        text=message,
        font_size=TOUCH_FONT,
        halign="left",
        valign="top",
    )
    label.bind(size=lambda inst, size: setattr(inst, "text_size", (size[0], size[1])))
    ok = TouchButton(text="OK", size_hint_y=None, height=CONTROL_HEIGHT)
    body = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(12))
    body.add_widget(label)
    body.add_widget(ok)
    popup = Popup(
        title=title,
        title_size=TOUCH_FONT,
        content=body,
        size_hint=(0.8, 0.4),
        auto_dismiss=True,
    )
    ok.bind(on_release=popup.dismiss)
    popup.open()
