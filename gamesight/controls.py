"""Choose one local game window and map a small vocabulary of actions to keys."""

import hashlib
import itertools
import json
import os
import re
import string
import time
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path

from Xlib import X, display, error
from Xlib.ext import res, xtest
from Xlib.protocol import event

from . import storage
from .backend.lessons import Memory
from .observe import FocusAway, ManualInput, Stop, Window, TransientView
from .storage import atomic

# Match executable names as well as WM_CLASS. Browser app windows may
# advertise the site's name rather than the browser in WM_CLASS.
BROWSER = re.compile(
    r"(?<![a-z0-9])(?:chrome|chromium|firefox|brave|msedge|microsoft-edge|edge|"
    r"vivaldi|opera|librewolf|waterfox|floorp|zen-browser|epiphany|falkon|"
    r"qutebrowser|thorium|google-chrome)(?![a-z0-9])", re.I,
)

KEYS = (
    "",
    "space",
    "Shift_L", "Shift_R",
    "Up",
    "Down",
    "Left",
    "Right",
    *string.ascii_lowercase,
    *string.digits,
)
SLOTS = ("left", "right", "up", "down")
PRESETS = {
    "WASD": ("a", "d", "w", "s", "space", "e", "f", "q"),
    "Arrows": ("Left", "Right", "Up", "Down", "space", "z", "x", "c"),
    "Platform": ("Left", "Right", "", "", "z", "x", "c", ""),
    "Racing": ("a", "d", "w", "s", "space", "", "", ""),
    "Mouse": ("",) * 8,
}
LABELS = {
    "WASD": ("jump", "interact", "attack", "special"),
    "Arrows": ("jump", "attack", "special", "interact"),
    "Platform": ("jump", "attack", "dash", ""),
    "Racing": ("handbrake", "", "", ""),
    "Mouse": ("",) * 4,
}
POINTER = ("look_left", "look_right", "look_up", "look_down", "click")
OFFSETS = {
    "look_left": (-44, 0),
    "look_right": (44, 0),
    "look_up": (0, -34),
    "look_down": (0, 34),
}


def identity(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=True).encode()).hexdigest()[
        :24
    ]


@dataclass(frozen=True)
class Target:
    xid: int
    pid: int
    birth: str
    exe: str
    kind: str
    title: str

    @property
    def browser(self):
        return bool(BROWSER.search(Path(self.exe).name + " " + self.kind))

    @property
    def application(self):
        return Path(self.exe).name

    @property
    def label(self):
        return f"{self.title[:45]}  ·  {self.xid:x}"

    @property
    def slug(self):
        # Browser games share an executable. Keep their profiles apart
        # without writing the page title into a file name.
        if self.browser:
            return identity(self.exe, self.kind, self.title)
        return identity(self.exe, self.kind)

    def same(self, other):
        return (
            other is not None
            and self.xid == other.xid
            and self.pid == other.pid
            and self.birth == other.birth
            and self.exe == other.exe
            and self.kind == other.kind
        )

    def same_selection(self, other):
        # A release still belongs to the original window if its title
        # changed. Further presses and captures require a matching tab title.
        return self.same(other) and (not self.browser or self.title == other.title)

    @property
    def settings(self):
        return storage.DATA / "games" / (self.slug + ".json")

    def load(self):
        if not self.settings.exists():
            return Mapping.preset("WASD")
        cfg = json.loads(self.settings.read_text())
        return Mapping(tuple(cfg["keys"]), tuple(cfg["labels"]), cfg.get("profile", ""))

    def save(self, layout):
        atomic(
            self.settings,
            dict(keys=layout.keys, labels=layout.labels, profile=layout.profile),
        )


@dataclass(frozen=True)
class Mapping:
    keys: tuple
    labels: tuple
    profile: str = ""
    bindings: tuple = ()
    combos: tuple = ()

    def configured(self, target):
        from .profiles import Profile
        return self.with_rules(Profile.load(target))

    def with_rules(self,rules):
        if rules.controls:
            # A complete whitelist. Unspecified actions, including defaults from the
            # UI preset, are unavailable in both Teach and Play.
            keys = dict(rules.controls)
            actions = tuple((k,v) for k,v in rules.controls if k not in SLOTS)
            return Mapping(tuple(keys.get(d,"") for d in SLOTS)+("",)*4,
                           ("",)*4, self.profile, actions+rules.bindings, rules.combos)
        if not rules.bindings and not rules.combos:
            return self
        return replace(self,bindings=rules.bindings,combos=rules.combos)

    @classmethod
    def preset(cls, name):
        return cls(PRESETS[name], LABELS[name])

    def __post_init__(self):
        if len(self.keys) != 8 or any(key not in KEYS for key in self.keys):
            raise ValueError("Pick keys from the list.")
        if any(k not in KEYS or not k for _,k in self.bindings):
            raise ValueError("Choose a supported action key")
        if len(set(self.bound)) != len(self.bound):
            raise ValueError("Each key can have only one function.")
        if len(self.labels) != 4 or any(
            not re.fullmatch("[a-zA-Z0-9 _-]{0,22}", x) for x in self.labels
        ):
            raise ValueError(
                "Use short labels with letters, spaces, numbers or hyphens."
            )
        active = [
            label.lower().strip()
            for key, label in zip(self.keys[4:], self.labels)
            if key
        ]
        active.extend(name for name,_ in self.bindings)
        if any(any(name not in active for name in row) for row in self.combos):
            raise ValueError("Combination requires mapped actions")
        if len(self.actions)>255:
            raise ValueError("Too many configured actions")
        if len(set(active)) != len(active) or any(
            not name or name in (*POINTER, "none", "wait") for name in active
        ):
            raise ValueError("Give each enabled action its own name.")
        if not re.fullmatch("[a-zA-Z0-9 _-]{0,32}", self.profile):
            raise ValueError(
                "Use up to 32 letters, spaces, numbers or hyphens for the profile."
            )

    def playable(self, target):
        # Legacy profiles with a direction assigned as attack need review.
        if self.labels == LABELS["WASD"] and self.keys[5:] == ("e", "Right", "q"):
            return Mapping((*self.keys[:5], "", "", ""), self.labels, self.profile)
        return self

    @property
    def bound(self):
        return tuple(key for key in self.keys if key)+tuple(key for _,key in self.bindings)

    @property
    def moves(self):
        return {"still": ()} | {
            "_".join(SLOTS[i] for i in pair): tuple(self.keys[i] for i in pair)
            for pair in ((0,), (1,), (2,), (3,), (2, 0), (2, 1), (3, 0), (3, 1))
            if all(self.keys[i] for i in pair)
        }

    @property
    def buttons(self):
        base={"none": ()} | {
            label: (key,) for label, key in zip(self.labels, self.keys[4:]) if key
        } | {name:(key,) for name,key in self.bindings}
        return base | {"+".join(row):tuple(base[name][0] for name in row) for row in self.combos}

    @property
    def actions(self):
        return {
            self.pack(m, b): (*keys, *extra)
            for (m, keys), (b, extra) in itertools.product(
                self.moves.items(), self.buttons.items()
            )
        }

    @staticmethod
    def pack(direction, button):
        return direction + "|" + button

    def decode(self, held):
        return next(
            (a for a, keys in self.actions.items() if set(keys) == set(held)), None
        )

    def memory(self, target):
        if not self.bindings and not self.combos and hasattr(target,"settings") and target.settings.with_suffix(".realtime.json").is_file():
            configured=self.configured(target)
            if configured!=self:
                return configured.memory(target)
        stamp = identity(target.slug, self.profile, self.keys, self.labels)
        if self.bindings or self.combos:
            stamp=identity(stamp,self.bindings,self.combos)
        memory = Memory(
            stamp, directory=storage.DATA / "games", moves=tuple(self.actions)
        )
        # Copy only equivalent movement lessons into a new verified profile.
        base = Mapping.preset("WASD")
        if (not memory.path.exists() and not self.bindings and not self.combos and not self.profile and self != base
                and self.keys[:5] == base.keys[:5] and self.labels[0] == "jump"):
            old = base.memory(target)
            for i in range(old.count):
                action = old.moves[old.y[i]]
                if action in self.actions and action.split("|")[1] in ("none","jump"):
                    memory.add(old.x[i],action,old.holds[i])
        return memory

    @property
    def summary(self):
        return next(
            (
                key
                for key in PRESETS
                if self.keys == PRESETS[key] and self.labels == LABELS[key]
            ),
            "Custom",
        )


def atom(d, name):
    # Atom IDs last for the life of the X server. Cache on this connection
    # only, never cache identity, focus, geometry or visibility.
    atoms = vars(d).setdefault("_gv_atoms", {})
    if name not in atoms:
        atoms[name] = d.intern_atom(name)
    return atoms[name]


def owner(d, w):
    # Prefer the local client PID from the X server. Many games lack _NET_WM_PID.
    if d.has_extension("X-Resource"):
        try:
            ids = res.query_client_ids(
                d, [{"client": w.id, "mask": res.LocalClientPIDMask}]
            ).ids
            for entry in ids:
                if entry.value and 0 < int(entry.value[0]) < 2**31:
                    return int(entry.value[0])
        except (error.XError, AttributeError):
            pass
    p = w.get_full_property(atom(d, "_NET_WM_PID"), X.AnyPropertyType)
    return int(p.value[0]) if p and len(p.value) else None


def inspect_window(d, w):
    try:
        if w.get_attributes().map_state != X.IsViewable:
            return None
        size = w.get_geometry()
        if size.width < 240 or size.height < 160:
            return None
        types = w.get_full_property(
            atom(d, "_NET_WM_WINDOW_TYPE"), X.AnyPropertyType
        )
        if types and any(
            d.get_atom_name(t).endswith(
                ("_DOCK", "_DESKTOP", "_MENU", "_DIALOG", "_NOTIFICATION", "_TOOLTIP")
            )
            for t in types.value
        ):
            return None
        pid = owner(d, w)
        if not pid or pid == os.getpid():
            return None
        proc = Path("/proc") / str(pid)
        if proc.stat().st_uid != os.getuid():
            return None
        exe = str((proc / "exe").resolve(strict=True))
        birth = (proc / "stat").read_text().rsplit(")", 1)[1].split()[19]
        kind = " ".join(w.get_wm_class() or ()) or Path(exe).name
        prop = w.get_full_property(atom(d, "_NET_WM_NAME"), X.AnyPropertyType)
        name = prop.value if prop else w.get_wm_name()
        if isinstance(name, bytes):
            name = name.decode("utf-8", "replace")
        title = " ".join((name or kind).split())
        if title.startswith(("Game Vision", "Remote Control MCP")) or re.search(
            r"\b(?:hidamari|chatgpt|obs|codex|gnome-terminal|ptyxis|terminal|xterm|konsole|alacritty|kitty|nautilus)\b",
            kind + " " + Path(exe).name,
            re.I,
        ):
            return None
        return Target(w.id, pid, birth, exe, kind, title)
    except (OSError, IndexError, ValueError, AttributeError, error.XError):
        return None


def windows():
    with closing(display.Display()) as d:
        root = d.screen().root
        ids = root.get_full_property(
            d.intern_atom("_NET_CLIENT_LIST"), X.AnyPropertyType
        )
        candidates = (
            [d.create_resource_object("window", int(i)) for i in ids.value]
            if ids is not None and len(ids.value)
            else []
        )
        # Some SDL clients are absent from the EWMH list during startup.
        # Check both stacking order and direct children, including empty lists.
        stack = root.get_full_property(d.intern_atom("_NET_CLIENT_LIST_STACKING"),
                                       X.AnyPropertyType)
        if stack is not None:
            candidates.extend(d.create_resource_object("window", int(i)) for i in stack.value)
        candidates.extend(root.query_tree().children)
        unique = {w.id: w for w in candidates}
        # Window-manager frames share a process identity across unrelated games.
        return [obj for w in unique.values() if (obj := inspect_window(d,w))
                and obj.application != "mutter-x11-frames"]


class WindowChanged(Stop):
    """The validated client disappeared during a transition."""


class GameWindow(Window):
    """Pin focus to one chosen client, including process start time and window ID."""

    min_size = (240, 160)

    def __init__(self, target, layout, play=False, foreground=True):
        self.background = play and not foreground
        self.direct = False
        self.demo_direct = False
        self.selected = target
        self.layout = layout
        super().__init__(movement=layout.bound)
        if self.background and self.d.has_extension("Composite"):
            try:
                self.d.composite_query_version()
            except error.XError:
                self.close()
                raise Stop("Cannot initialize the X11 background capture extension.")
        # Pin both capture and input connections to the private server.
        from . import isolated
        self.private = isolated.active
        if self.private:
            try:
                self.private.check(target)
                if self.d.get_display_name() != self.private.display:
                    raise Stop("Private display mismatch")
            except Exception:
                self.d.close()
                raise
        if play:
            if not self.background and not self.d.has_extension("XTEST"):
                self.close()
                raise Stop("XTest is unavailable. Play requires X11 or XWayland.")
            self.read_only = False
            self.move_keys = ()
        self.permitted = {frozenset(keys) for keys in layout.actions.values()}
        if not self.background:
            for button in ("attack", "interact"):
                if "jump" in layout.buttons and button in layout.buttons:
                    self.permitted.update(
                        frozenset((*keys,*layout.buttons["jump"],*layout.buttons[button]))
                        for keys in layout.moves.values())
        self.client = self.d.create_resource_object("window", target.xid)
        if not target.same_selection(inspect_window(self.d, self.client)):
            self.close()
            raise WindowChanged("Game window changed. Refresh and select it again.")

    def check(self):
        if getattr(self,"private",None):
            self.private.check(self.selected)
        if getattr(self,"watch",None):
            self.watch.check()
        if getattr(self,"pressed",False) and not self.pointer_over_game():
            self.release()
            raise FocusAway()
        if not self.background:
            try:
                return super().check()
            except FocusAway:
                info = inspect_window(self.d,self.client)
                if not self.selected.same_selection(info):
                    raise WindowChanged("Selected game closed or changed.")
                raise

        info = inspect_window(self.d, self.client)
        if not self.selected.same(info):
            raise WindowChanged("Selected game closed or changed.")

        if not self.selected.same_selection(info):
            raise Stop("Browser title changed. Select the window again.")
        self.check_visibility()

        keys = self.d.query_keymap()
        code = self.codes["F8"]

        if keys[code // 8] & (1 << (code % 8)):
            raise Stop("Manual control restored by F8.")

        if self.help_code:
            down = bool(keys[self.help_code // 8] & (1 << (self.help_code % 8)))
            if down and not self.help_pressed:
                self.request_help = True
            self.help_pressed = down
        if getattr(self,"require_focus",False) and not self.focused()[0]:
            self.release()
            raise FocusAway()
        if self.focused()[0]:
            for name,code in self.codes.items():
                if code and (self.direct or name not in self.held) and keys[code//8] & (1 << (code%8)):
                    raise ManualInput()
        if self.held and not self.direct and not self.focused()[0]:
            self.release()
        self.win = self.client
        self.pid = self.selected.pid
        return True

    def validate_client(self):
        if getattr(self, "private", None):
            self.private.check(self.selected)
        info=inspect_window(self.d,self.client)
        if not self.selected.same_selection(info):
            raise WindowChanged("Selected window unavailable, hidden or changed")
        self.check_visibility()

    def check_visibility(self):
        state=self.client.get_full_property(atom(self.d, "_NET_WM_STATE"),X.AnyPropertyType)
        if state and atom(self.d, "_NET_WM_STATE_HIDDEN") in state.value:
            raise TransientView("Selected window minimized")

    def demonstration(self):
        """Only observe mapped keys in the verified foreground game after AI release."""
        def validate():
            if self.held or self.win is None or not self.focused()[0]:
                raise FocusAway()
            state=self.d.query_keymap()
            down={name for name,code in self.codes.items()
                  if code and state[code//8] & (1 << (code%8))}
            if "F8" in down:
                raise Stop("Stopped by F8.")
            if not down or not down.issubset(self.layout.bound):
                raise ManualInput()
            return tuple(k for k in self.layout.bound if k in down)
        held=validate()
        frame=self.read_frame(validate)
        if held!=validate():
            raise ManualInput()
        return frame,held

    def send_key(self, key, pressed):
        if pressed:
            self.check_lease()
        pipe=getattr(self,"demo_pipe",None)
        if pipe is not None:
            try:
                packet=(("+" if pressed else "-")+key+"\n").encode("ascii")
                if pipe.write(packet)!=len(packet):
                    raise WindowChanged("Demo input pipe full.")
                self.delivered("packet")
            except (OSError,ValueError) as exc:
                raise WindowChanged("Demo control connection closed.") from exc
            return
        cls = event.KeyPress if pressed else event.KeyRelease
        mask = X.KeyPressMask if pressed else X.KeyReleaseMask

        message = cls(
            time=X.CurrentTime,
            root=self.d.screen().root,
            window=self.client,
            child=X.NONE,
            root_x=0,
            root_y=0,
            event_x=0,
            event_y=0,
            state=0,
            detail=self.codes[key],
            same_screen=1
        )

        failed = error.CatchError()
        self.client.send_event(message, event_mask=mask, propagate=False, onerror=failed)
        self.d.sync()
        if failed.get_error():
            raise Stop("The selected window rejected the keyboard event.")
        self.delivered("press" if pressed else "release")

    def pointer_sample(self):
        if not self.read_only or not self.check() or not self.pointer_over_game():
            return None
        pos=self.win.query_pointer()
        geom=self.win.get_geometry()
        if (not self.check() or not 0<=pos.win_x<geom.width or not 0<=pos.win_y<geom.height):
            return None
        return (pos.win_x,pos.win_y,geom.width,geom.height,(pos.mask>>8)&7)

    def enable_watch(self, stop):
        from .watch import CrashGuard
        self.watch=CrashGuard()

    def close(self):
        try:
            super().close()
        finally:
            if getattr(self,"watch",None):
                self.watch.close()

    def release_button(self):
        if getattr(self,"pressed",False):
            xtest.fake_input(self.d,X.ButtonRelease,1)
            self.d.sync()
            self.pressed=False

    def release(self):
        watch=getattr(self,"watch",None)
        from .devices import release_auxiliary
        release_auxiliary(self)
        self.release_button()
        if not self.direct:
            super().release()
            if watch:
                watch.cancel()
            return
        if watch:
            watch.cancel()

        same = self.selected.same(inspect_window(self.d, self.client))
        for key in list(self.held):
            try:
                if same:
                    self.send_key(key, False)
            except (error.XError, Stop):
                pass
            finally:
                self.held.discard(key)

    def set_keys(self, keys):
        if getattr(self,"demo_direct",False):
            if self.read_only or frozenset(keys) not in self.permitted:
                raise Stop("Invalid demo action.")
            self.check()
            self.direct = True
            now = time.monotonic()
            if self.held == set(keys) and getattr(self,"demo_pipe",None) is not None:
                if now >= getattr(self,"refresh_at",0):
                    for key in keys:
                        self.send_key(key,True)
                    self.refresh_at = now + .25
            if self.held != set(keys):
                self.release()
                for key in keys:
                    self.check()
                    self.held.add(key)
                    self.send_key(key,True)
            return
        if not self.background:
            return super().set_keys(keys)

        if self.read_only:
            raise Stop("Read-only mode.")

        keys = set(keys)

        if frozenset(keys) not in self.permitted:
            raise Stop("Unknown action.")

        self.check()
        # Background delivery is always addressed to the original client.
        # Changing focus must never change the input transport.
        self.direct = True
        for key in self.held - keys:
            self.send_key(key, False)
            self.held.discard(key)

        for key in keys - self.held:
            self.check()
            self.held.add(key)
            self.send_key(key, True)

    def focused(self):
        w = self.d.get_input_focus().focus
        for _ in range(8):
            if not hasattr(w, "id"):
                break
            if w.id == self.selected.xid:
                info = inspect_window(self.d, self.client)
                if not self.selected.same(info):
                    raise Stop("Selected game process changed.")
                if not self.selected.same_selection(info):
                    raise Stop("Browser title changed. Select the window again.")
                return self.client, self.selected.pid
            w = w.query_tree().parent
        return None, None

    def pointer_over_game(self):
        # A floating window may cover a focused game even when the relative
        # coordinates still fall inside its rectangle.
        w = self.win
        root = self.d.screen().root
        top = root.query_pointer().child
        for _ in range(8):
            if not hasattr(w, "id") or w.id == root.id:
                break
            if getattr(top, "id", 0) == w.id:
                return True
            w = w.query_tree().parent
        return False

    def pointer(self, button, x, y, hold=False):
        if self.background:
            raise Stop("Background mouse input is disabled.")
        codes={"click":1,"right_click":3,"middle_click":2,"scroll_up":4,"scroll_down":5}
        if self.read_only or button not in (*OFFSETS,*codes,"aim") or not self.check():
            raise Stop("Mouse input unavailable.")
        point = self.win.query_pointer()
        geom = self.win.get_geometry()

        def inside(a, b):
            return 8 < a < geom.width - 8 and 12 < b < geom.height - 8

        if (
            not point.same_screen
            or not self.pointer_over_game()
            or not inside(point.win_x, point.win_y)
            or point.mask & (X.Button1Mask | X.Button2Mask | X.Button3Mask)
        ):
            raise Stop("Keep the mouse inside the game and release mouse buttons.")
        if button in OFFSETS:
            dx, dy = OFFSETS[button]
            if inside(point.win_x + dx, point.win_y + dy) and self.check():
                self.check_lease()
                xtest.fake_input(self.d, X.MotionNotify, 1, x=dx, y=dy)
                self.d.sync()
                return
            raise Stop('Camera movement would leave the selected window.')
        if not (5 <= x <= 95 and 7 <= y <= 95):
            raise Stop("Click too close to the edge.")
        px, py = round(geom.width * x / 100), round(geom.height * y / 100)
        if not inside(px, py) or not self.check():
            raise Stop("Unsafe pointer position.")
        self.check_lease()
        self.win.warp_pointer(px, py)
        self.d.sync()
        pos = self.win.query_pointer()
        if (
            abs(pos.win_x - px) > 3
            or abs(pos.win_y - py) > 3
            or not self.pointer_over_game()
            or not self.check()
        ):
            raise Stop("Could not verify the pointer target.")
        if button=="aim":
            return
        self.check_lease()
        if hold and button!="click":
            raise Stop("Unsupported sustained pointer button")
        if hold:
            self.pressed=True
            xtest.fake_input(self.d,X.ButtonPress,1)
            self.d.sync()
            return
        try:
            xtest.fake_input(self.d, X.ButtonPress, codes[button])
            self.d.sync()
        finally:
            xtest.fake_input(self.d, X.ButtonRelease, codes[button])
            self.d.sync()
