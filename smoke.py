import faulthandler
faulthandler.dump_traceback_later(60, exit=True)
import tkinter as tk
import time
from gamesight.ui import Dashboard
from gamesight.demo import BeaconRun
from gamesight.controls import windows
from gamesight import performance
from gamesight.frames import Timeline

root = tk.Tk()
app = Dashboard(root,None)
from gamesight.frontend.lab import open_lab
open_lab(app)
root.update()
assert app.lab_window.winfo_ismapped()
app.lab_window.destroy()
for tab in app.tabs:
    tab.invoke()
    root.update()
    assert all(w.winfo_ismapped() for w in app.control if isinstance(w,tk.Button))
app.performance()
root.update()
assert app.performance_window.winfo_ismapped()
import subprocess
import sys
app.tabs[0].invoke()
with subprocess.Popen([sys.executable,"-B","-m","gamesight.demo"]) as process:
    try:
        for _ in range(80):
            matches=[w for w in windows() if w.pid==process.pid and w.title=="Beacon Run"]
            if matches:
                break
            time.sleep(.05)
        assert matches, "Missing demo window"
        app.choose_window(matches[0])
        root.update()
        assert app.selected.pid == process.pid
        print("Selected",app.selected.title)
        from gamesight import studio,storage,coach
        from unittest.mock import patch
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        import numpy as np
        with tempfile.TemporaryDirectory() as d,patch.object(storage,"DATA",Path(d)):
            from gamesight import research
            from contextlib import nullcontext
            public="Example Platform Game"
            example={"goal":"Reach the gate","control_version":2,
                     "keys":["Left","Right","Up","Down","z","","",""],
                     "labels":["jump","","",""]}
            storage.atomic(research.path(public),example)
            app.game_name.set(public)
            app.resolve_plan()
            app.describe()
            assert app.objective.get()==example["goal"] and app.mapping.buttons["jump"]==("z",)
            with patch("gamesight.ui.Run") as factory,patch("gamesight.ui.monitor",return_value=nullcontext()):
                app.start("preview")
                app.worker.join(3)
                time.sleep(.12)
                root.update()
                assert factory.call_args.args[1].keys[4]=="z"
                assert factory.call_args.args[3]=="Reach the gate"
            print("Cached game objective and key mapping reached Preview")
            app.game_name.set("")
            app.resolve_plan()
            assert app.objective.get()!=example["goal"]
            session=coach.Coach(app.selected.slug,"collect","demo",True)
            fake=SimpleNamespace(sent=1,reward_total=-10,timeline=Timeline())
            fake.timeline.image(np.zeros((200,360,3),dtype="uint8"),"test")
            session.snapshot(fake,fake.timeline.latest(),"blocked")
            session.save(fake,"Complete")
            view=studio.studio(app)
            root.update()
            assert view.winfo_ismapped()
            view.destroy()
    finally:
        process.terminate()
@performance.measured("test")
def sample():
    time.sleep(.01)
sample()
output=app.metrics.sample(Timeline(),"Ready",False)
assert "Last test" in output and "RAM" in output
print(output)
# Only send test input inside the private virtual display from verify.sh.
import os
if os.environ.get("GV_TEST_DEMO")=="1":
    with tempfile.TemporaryDirectory() as d,patch.object(storage,"DATA",Path(d)),patch.dict(os.environ,{"XDG_RUNTIME_DIR":d}):
        app.open_demo()
        try:
            def until(fn,seconds):
                end=time.monotonic()+seconds
                while not fn() and time.monotonic()<end:
                    root.update()
                    time.sleep(.002)
                assert fn(),app.log.get("1.0","end")
            until(lambda:app.selected and app.selected.pid==app.demo.pid,4)
            xid=app.selected.xid
            app.start("autoplay")
            subprocess.run(["xdotool","windowraise",str(xid),"windowfocus",str(xid)],check=True)
            until(lambda:app.log.get("1.0","end").count("Beacon collected")>=2,10)
            root.focus_force()
            leaked=[]
            root.bind("<KeyPress>",lambda e:leaked.append(e.keysym))
            until(lambda:app.log.get("1.0","end").count("Beacon collected")>=4,10)
            assert app.worker is not None and not leaked,leaked
            print("Capture FPS",round(app.timeline.fps,1))
            assert app.timeline.fps>10, "Preview stalled between actions"
            print("Two additional beacons in background, no keyboard events in dashboard")
            app.stop_run()
            until(lambda:app.worker is None,4)
            root.update()
            log=app.log.get("1.0","end")
            print(log[-640:])
            assert "Game lost focus" not in log and "· 0 input attempts ·" not in log
            assert "Active gameplay unconfirmed" not in log and "· 0 matching marker moves" not in log
            assert "Window-only controls" in log
            app.background.set(False)
            app.start("autoplay")
            subprocess.run(["xdotool","windowfocus",str(xid)],check=True)
            until(lambda:app.log.get("1.0","end").count("Window-only controls")>=2,4)
            root.focus_force()
            until(lambda:"Waiting for game focus" in app.log.get("1.0","end"),4)
            subprocess.run(["xdotool","windowfocus",str(xid)],check=True)
            until(lambda:"AI resumed" in app.log.get("1.0","end"),4)
            try:
                subprocess.run(["xdotool","keydown","a"],check=True)
                until(lambda:"Manual control · AI resumes" in app.log.get("1.0","end"),4)
                assert app.worker is not None
                until(lambda:"Watching manual gameplay" in app.log.get("1.0","end"),3)
                time.sleep(.65)
            finally:
                subprocess.run(["xdotool","keyup","a"],check=True)
            until(lambda:app.log.get("1.0","end").count("AI resumed")>=2,4)
            assert "manual examples" in app.log.get("1.0","end"),app.log.get("1.0","end")
            learned=app.mapping.memory(app.selected)
            print("Manual examples saved and reloaded:",learned.count)
            assert learned.count>=5 and learned.moves[learned.y[0]]=="left|none"
            until(lambda:"Beacon collected" in app.log.get("1.0","end").split("AI resumed")[-1],9)
            subprocess.run(["xdotool","key","F8"],check=True)
            until(lambda:app.worker is None,4)
            print("Manual pause, automatic resume, collection and F8 verified")
            app.start("step")
            subprocess.run(["xdotool","windowfocus",str(xid)],check=True)
            until(lambda:app.worker is None,5)
            assert "Sent d for one step" in app.log.get("1.0","end"),app.log.get("1.0","end")
            print("Foreground test step verified")
            if os.environ.get("GV_FULL_RUN")=="1":
                app.length.set("30 sec")
                app.start("autoplay")
                subprocess.run(["xdotool","windowfocus",str(xid)],check=True)
                until(lambda:app.worker is None,36)
                root.update()
                log=app.log.get("1.0","end")
                print(log[-510:])
                assert "Session complete." in log and "Beacon collected · 5 this run." in log
        finally:
            app.stop_run()
            app.demo.terminate()
            app.demo.wait(timeout=3)
root.destroy()

faulthandler.cancel_dump_traceback_later()
