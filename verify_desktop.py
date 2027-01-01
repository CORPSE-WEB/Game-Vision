"""Exercise navigation under contention and live SDL/Tk input in a disposable X server."""

import argparse
import os
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
import tkinter as tk

from gamesight import storage, ui
from gamesight.desktop import PAGES
from gamesight.configuration import CATEGORIES


def verify(directory=None):
    if os.getenv("GV_TEST_DEMO") != "1":
        raise SystemExit("Run under a private xvfb-run with GV_TEST_DEMO=1")
    with ExitStack() as stack:
        tmp = stack.enter_context(tempfile.TemporaryDirectory())
        stack.enter_context(
            patch.dict(os.environ, XDG_RUNTIME_DIR=tmp, GV_NO_LANGUAGE_MODELS="1")
        )
        stack.enter_context(patch.object(storage, "DATA", Path(tmp)))
        stack.enter_context(patch("gamesight.tips.catalog", return_value=[]))
        root = tk.Tk()
        errors = []

        def error(t, e, tb):
            import traceback

            traceback.print_exception(t, e, tb)
            errors.append(str(e))

        root.report_callback_exception = error
        app = ui.Dashboard(root, None)

        def pump(seconds=0):
            until = time.monotonic() + seconds
            while True:
                root.update()
                assert not errors, errors
                if time.monotonic() >= until:
                    return
                time.sleep(0.005)

        def wait(fn, seconds=6):
            end = time.monotonic() + seconds
            while not fn() and time.monotonic() < end:
                pump(0.02)
            if not fn():
                raise AssertionError(app.log.get("1.0", "end")[-530:])

        def capture(name):
            if directory:
                from PIL import ImageGrab

                root.lift()
                pump(0.2)
                directory.mkdir(parents=True, exist_ok=True)
                box = (
                    root.winfo_rootx(),
                    root.winfo_rooty(),
                    root.winfo_rootx() + root.winfo_width(),
                    root.winfo_rooty() + root.winfo_height(),
                )
                ImageGrab.grab(bbox=box, xdisplay=os.environ["DISPLAY"]).save(
                    directory / (name + ".png")
                )

        def slow(job, *args):
            job.report("Waiting for test inference")
            job.stop.wait(25)

        try:
            root.geometry("1320x860+0+0")
            pump(0.4)
            pages = []
            times = []

            def navigate():
                for name, b in app.nav_buttons.items():
                    start = time.monotonic()
                    b.invoke()
                    pump()
                    times.append(time.monotonic() - start)
                    assert app.section == name and app.cancel.winfo_ismapped(), name
                    pages.append(name)

            with patch.object(app, "run_ai_module", slow):
                for mode in ("experience", "team", "continuous", "development"):
                    app.start(mode)
                    wait(lambda: mode in app.jobs.running)
                    owner = app.jobs.running[mode]
                    app.start(mode)
                    assert app.jobs.running[mode] is owner
                    navigate()
                    assert owner.thread.is_alive()
                    app.task_manager()
                    pump()
                    app.task_table.selection_set(str(id(owner)))
                    app.task_action(False)
                    wait(lambda: mode not in app.jobs.running)
                    assert owner.state == "Cancelled"
                    app.task_panel.destroy()
            assert set(pages) == set(PAGES)
            print(
                f"Pages {len(pages)}, slow workers cancelled individually, max page switch {1000*max(times):.2f} ms",
                flush=True,
            )
            for section, group in PAGES.items():
                for key in group:
                    app.show(section, key)
                    pump()
            for category in CATEGORIES:
                app.settings_tab.set(category)
                app.populate()
                pump()
            app.show("Settings")
            app.pref("reserve_mb", 2048)
            app.collapse()
            root.geometry("924x620+0+0")
            pump(0.1)
            navigate()
            root.geometry("1320x860+0+0")
            app.collapse()
            app.open_demo()
            wait(lambda: app.selected and app.selected.pid == app.demo.pid)
            if root.winfo_screenwidth() >= 2240:
                import subprocess

                subprocess.run(
                    ["xdotool", "windowmove", str(app.selected.xid), "1350", "30"],
                    check=True,
                )
            pump(0.2)
            app.show("Play")
            pump(0.2)
            app.start("autoplay")
            app.show("Dashboard")
            wait(lambda: app.timeline.count > 90)
            owner = app.game
            assert owner and not owner.language_enabled
            app.pause_game()
            wait(lambda: not owner.win.held)
            pump(0.16)
            sent = owner.sent
            pump(0.28)
            assert owner.sent == sent and app.current_job.paused.is_set()
            app.pause_game()
            wait(lambda: owner.sent > sent)
            navigate()
            app.show("Dashboard")
            wait(lambda: owner.beacons >= 2, 10)
            pump(0.5)
            capture("dashboard")
            app.show("Play")
            pump(0.2)
            capture("play")
            app.show("Performance")
            pump(0.5)
            capture("performance")
            print(
                f"Live demo · {app.timeline.count} frames · {app.timeline.fps:.2f} fps · {owner.beacons} collections · pause and resume verified",
                flush=True,
            )
            app.cancel.invoke()
            wait(lambda: not app.worker)
            assert not owner.win.held
            from verify_gameplay import check_private_devices

            check_private_devices(app.demo, app.selected, pump)
            app.input_mode.set("Observe Only")
            app.start("autoplay")
            wait(lambda: app.worker and app.timeline.count >= 10)
            assert not app.game
            app.cancel.invoke()
            wait(lambda: not app.worker)
            app.show("Dashboard")
            app.step(-1)
            app.overlays()
            pump(0.05)
            app.fullscreen()
            pump(0.05)
            app.full.destroy()
            app.show("Learning")
            pump(0.4)
            app.show("Settings")
            pump(0.1)
            app.close()
            while True:
                try:
                    if not root.winfo_exists():
                        break
                    root.update()
                    time.sleep(0.01)
                except tk.TclError:
                    break
            assert not errors, errors
            from gamesight.preferences import load

            assert load()["reserve_mb"] == 2048
            print(
                "Settings and layout persisted, no callback errors, emergency release verified",
                flush=True,
            )
        finally:
            app.jobs.cancel_all()
            if app.demo:
                app.demo.terminate()
                app.demo.wait(timeout=4)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--screenshots", type=Path)
    verify(p.parse_args().screenshots)
