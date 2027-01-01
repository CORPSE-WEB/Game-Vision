"""Window capture and bounded controls for the selected game."""

import cv2
import numpy as np
from Xlib import XK, X, display, error
from Xlib.ext import xtest


class Stop(Exception):
    pass


class ManualInput(Exception):
    """Yield live control until physical keys are released."""


class FocusAway(ManualInput):
    """Wait for the selected game before continuing foreground input."""


class TransientView(Stop):
    """Window still exists but there is no usable image yet."""


class RetiredInput(Stop):
    """An observation expired while checking the target or sending a chord."""


class Window:
    def check_lease(self):
        valid = getattr(self, "input_valid", None)
        if valid is not None and not valid():
            raise RetiredInput("Command retired during device validation")

    def __init__(self, movement):
        self.read_only = True
        self.move_keys = movement
        self.d = display.Display()
        self.win = None
        self.pid = None
        self.held = set()
        self.help_code = self.d.keysym_to_keycode(XK.string_to_keysym("F7"))
        self.help_pressed = self.request_help = False
        guard = (
            "F8",
            "Control_L",
            "Control_R",
            "Alt_L",
            "Alt_R",
            "Escape",
            "Return",
            "Super_L",
            "Super_R",
            "Tab",
        )
        required = movement
        self.codes = {
            k: self.d.keysym_to_keycode(XK.string_to_keysym(k))
            for k in guard + required
        }
        if not all(self.codes[k] for k in ("F8", *required)) or (
            not self.read_only and not self.d.has_extension("XTEST")
        ):
            self.d.close()
            raise Stop("X11 keyboard support unavailable.")

    def movement(self):
        if not self.read_only or not self.check():
            raise Stop("Game lost focus.")
        keys = self.d.query_keymap()
        self.check()
        return tuple(
            bool(keys[c // 8] & (1 << (c % 8)))
            for c in (self.codes[k] for k in self.move_keys)
        )

    def focused(self):
        raise NotImplementedError

    def check(self):
        win, pid = self.focused()
        if self.win is not None and (
            not win or win.id != self.win.id or pid != self.pid
        ):
            if getattr(self,"resume_focus",False):
                raise FocusAway()
            raise Stop("Game lost focus. Stopped.")
        keymap = self.d.query_keymap()
        if win is not None and self.win is not None and self.help_code:
            down = bool(keymap[self.help_code // 8] & (1 << (self.help_code % 8)))
            if down and not self.help_pressed:
                self.request_help = True
            self.help_pressed = down
        for k, code in self.codes.items():
            if (
                k in self.move_keys
                or not code
                or not keymap[code // 8] & (1 << (code % 8))
            ):
                continue
            if k in self.held and not getattr(self,"demo_direct",False):
                continue
            if k == "F8":
                raise Stop("Stopped by F8.")
            if self.win is None:
                return False
            if not self.read_only:
                raise ManualInput()
            raise Stop(f"Stopped on manual input ({k}).")
        if self.win is None:
            if win is None:
                return False
            self.win, self.pid = win, pid
        if not win or win.id != self.win.id or pid != self.pid:
            raise Stop("Game lost focus. Stopped.")
        return True

    def read_pixels(self, size):
        # A compositing window manager may obscure the game. Read its own
        # backing pixmap when available, never the root window or other apps.
        if getattr(self, "background", False) and self.d.has_extension("Composite"):
            problem = error.CatchError()
            pixmap = self.win.composite_name_window_pixmap(onerror=problem)
            try:
                self.d.sync()
                if not problem.get_error():
                    return pixmap.get_image(size.border_width, size.border_width,
                                            size.width, size.height, X.ZPixmap, 0xFFFFFFFF)
            finally:
                pixmap.free(onerror=error.CatchError())
        return self.win.get_image(0, 0, size.width, size.height, X.ZPixmap, 0xFFFFFFFF)

    def frame(self):
        if not self.check():
            raise Stop("Focus the selected game window.")
        return self.read_frame(self.check)

    def read_frame(self, validate):
        size = self.win.get_geometry()
        if (
            size.width < self.min_size[0]
            or size.height < self.min_size[1]
            or size.width > 5120
            or size.height > 2880
        ):
            raise Stop("Unexpected game window dimensions.")
        try:
            view = self.read_pixels(size)
        except (error.BadMatch, error.BadDrawable) as exc:
            validate()
            raise TransientView("Game window is resizing or not yet drawable.") from exc
        validate()
        if not view or len(view.data) != size.height * size.width * 4:
            raise TransientView("Cannot read the game window.")
        arr = np.frombuffer(view.data, np.uint8).reshape(size.height, size.width, 4)
        image = cv2.cvtColor(arr, cv2.COLOR_BGRA2BGR)
        if image[::16, ::16].std() < 2:
            raise TransientView("Blank frame or loading screen.")
        return image

    def delivered(self,kind):
        timing=getattr(self,"timing",None)
        if timing:
            timing.delivered(kind)

    def release(self):
        for k in list(self.held):
            xtest.fake_input(self.d, X.KeyRelease, self.codes[k])
            self.held.remove(k)
            self.delivered("release")
        self.d.sync()

    def set_keys(self, keys):
        if self.read_only:
            raise Stop("Read-only demonstration.")
        if frozenset(keys) not in self.permitted:
            raise Stop("Unknown action.")
        if keys == self.held:
            return
        for k in self.held - keys:
            xtest.fake_input(self.d, X.KeyRelease, self.codes[k])
            self.held.remove(k)
            self.delivered("release")
        self.d.sync()
        for k in keys - self.held:
            if not self.check():
                raise Stop("Game not active.")
            self.check_lease()
            self.held.add(k)
            xtest.fake_input(self.d, X.KeyPress, self.codes[k])
            self.d.sync()
            self.delivered("press")

    def close(self):
        try:
            self.release()
        finally:
            self.d.close()
