"""Own a private X server for one explicitly launched offline game.

Only a dedicated process may switch its display. The Tk connection is opened
on the host before launch, so its event loop stays on the user's desktop.
"""

import os
from pathlib import Path
import secrets
import select
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from .observe import Stop

active = None


def supported():
    return bool(
        os.getenv("WAYLAND_DISPLAY")
        and shutil.which("Xwayland")
        and shutil.which("xauth")
    )


class Guest:
    def __init__(self, display, server):
        self.display, self.server, self.game = display, server, None

    def launch(self, command):
        if self.game is not None:
            raise Stop("Session already owns a game")
        env = dict(
            os.environ,
            SDL_VIDEODRIVER="x11",
            SDL_VIDEO_DRIVER="x11",
            GDK_BACKEND="x11",
            QT_QPA_PLATFORM="xcb",
        )
        for key in (
            "WAYLAND_DISPLAY",
            "WAYLAND_SOCKET",
            "XDG_ACTIVATION_TOKEN",
            "DESKTOP_STARTUP_ID",
        ):
            env.pop(key, None)
        env["WAYLAND_DISPLAY"] = "/nonexistent/game-vision-no-host-socket"
        self.game = subprocess.Popen(
            command,
            cwd=Path(command[0]).parent,
            env=env,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
        )
        return self.game

    def focus(self, win):
        from Xlib import X

        self.check(win.selected)
        if win.d.get_display_name() != self.display:
            raise Stop("Display mismatch")
        # Rootful Xwayland has no window manager to notify SDL on launch.
        win.d.screen().root.set_input_focus(X.RevertToParent, X.CurrentTime)
        win.d.sync()
        if self.game.poll() is not None:
            raise Stop("Game exited before activation")
        win.client.set_input_focus(X.RevertToParent, X.CurrentTime)
        win.d.sync()

    def check(self, target):
        if (
            not target.pid
            or self.server.poll() is not None
            or self.display != os.getenv("DISPLAY")
        ):
            raise Stop("Isolated display unavailable")
        try:
            group = os.getpgid(target.pid)
        except OSError as exc:
            raise Stop("Selected game exited") from exc
        if self.game is None or self.game.poll() is not None or group != self.game.pid:
            raise Stop("Window is outside this game's private process group")


@contextmanager
def session():
    global active
    if active or not supported():
        raise Stop("Requires a separate GNOME Wayland process, Xwayland and xauth")
    old = {k: os.environ.get(k) for k in ("XAUTHORITY", "DISPLAY")}
    with tempfile.TemporaryDirectory(prefix="game-vision-display-") as folder:
        auth = Path(folder) / "authority"
        auth.touch(mode=0o600)
        cookie = secrets.token_hex(16)

        def authorize(name):
            subprocess.run(
                ["xauth", "-f", str(auth), "source", "-"],
                input=f"add {name} MIT-MAGIC-COOKIE-1 {cookie}\n",
                text=True,
                timeout=4,
                check=True,
            )

        authorize(":65534")
        rd, wr = os.pipe()
        server = None
        try:
            # No host grabs, input emulation portal, TCP listener or shared Xauthority.
            server = subprocess.Popen(
                [
                    "Xwayland",
                    "-displayfd",
                    str(wr),
                    "-auth",
                    str(auth),
                    "-geometry",
                    "1280x994",
                    "-nolisten",
                    "tcp",
                    "-noreset",
                ],
                pass_fds=(wr,),
            )
            os.close(wr)
            wr = None
            if not select.select([rd], [], [], 8)[0]:
                raise Stop("Private Xwayland timed out")
            number = os.read(rd, 32).strip()
            if not number.isdigit() or server.poll() is not None:
                raise Stop("Could not start a private Xwayland server")
            name = ":" + number.decode()
            if name == old["DISPLAY"]:
                raise Stop("Refusing primary display")
            authorize(name)
            os.environ.update(DISPLAY=name, XAUTHORITY=str(auth))
            active = Guest(name, server)
            yield active
        finally:
            active = None
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            os.close(rd)
            if wr is not None:
                os.close(wr)
            if server and server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


def main():
    import tkinter as tk
    from tkinter import messagebox
    from .ui import Dashboard

    root = tk.Tk()
    root.withdraw()
    try:
        with session() as private:
            if len(sys.argv) < 2 or not Path(sys.argv[1]).is_absolute():
                raise Stop("Choose the absolute path to an offline game executable")
            process = private.launch(sys.argv[1:])
            app = Dashboard(root, None)
            app.input_mode.set("Isolated Session")
            app.show("Play")
            root.title("Game Vision · Isolated Session")
            root.deiconify()
            app.tell(
                "Isolated display · select the game inside this session. Exit the game normally to end it."
            )
            root.mainloop()
            # Closing the controller releases inputs, never kills a running game.
            process.wait()
    except (OSError, Stop, subprocess.SubprocessError) as exc:
        messagebox.showerror("Isolated session", str(exc), parent=root)


if __name__ == "__main__":
    from .isolated import main as entry

    entry()
