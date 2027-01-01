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
callback_errors = []
def failed(*args):
    import traceback
    traceback.print_exception(*args)
    callback_errors.append(args[1])
root.report_callback_exception = failed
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
            # Exercise the real picker and binding editor before handing the
            # controller to the demo. Changes stay in the temporary profile.
            from gamesight.frontend import options, picker
            from gamesight import temporal
            from tkinter import ttk
            from unittest.mock import Mock
            import io

            def children(parent):
                for w in parent.winfo_children():
                    yield w
                    yield from children(w)

            def invoke(parent,name):
                next(w for w in children(parent) if isinstance(w,tk.Button) and w.cget("text")==name).invoke()
                root.update()

            chosen=[]
            picker.pick_window(root,app.selected,chosen.append)
            root.update()
            top=root.grab_current()
            search=next(w for w in children(top) if isinstance(w,tk.Entry))
            search.insert(0,"Missing window")
            root.update()
            tree=next(w for w in children(top) if isinstance(w,ttk.Treeview))
            assert not tree.get_children()
            search.delete(0,"end")
            invoke(top,"Refresh")
            with patch.object(picker,"windows",return_value=[]):
                invoke(top,"Select window")
            assert not chosen and top.winfo_exists()
            invoke(top,"Refresh")
            invoke(top,"Select window")
            assert chosen==[app.selected]
            saved=[]
            options.edit(root,app.selected,app.mapping,saved.append)
            root.update()
            top=root.grab_current()
            combos=[w for w in children(top) if isinstance(w,ttk.Combobox)]
            combos[0].set("Arrows")
            combos[0].event_generate("<<ComboboxSelected>>")
            root.update()
            combos[1].set("Right")
            invoke(top,"Save controls")
            assert not saved
            combos[1].set("Left")
            invoke(top,"Save controls")
            assert saved[0].keys[:2]==("Left","Right")
            open_lab(app)
            root.update()
            panel=app.lab_window
            for caption in ("Restore previous","Train movement","Train GRU + inverse","Dataset","Session scores"):
                invoke(panel,caption)
            memory=app.mapping.memory(app.selected)
            dataset=temporal.Dataset(memory.path,"trial")
            dataset.add(np.zeros((80,100,3),np.uint8),"left|none",1)
            dataset.close()
            invoke(panel,"Dataset")
            until=time.monotonic()+3
            while any(k.startswith("lab-") for k in app.jobs.running) and time.monotonic()<until:
                time.sleep(.02)
                root.update()
            task=Mock(stdout=io.StringIO("local test\\n"))
            task.wait.return_value=0
            task.poll.return_value=0
            task.returncode=0
            with patch("gamesight.jobs.subprocess.Popen",return_value=task) as start,patch("gamesight.frontend.lab.filedialog.askopenfilename",return_value="trial.avi"):
                for caption in ("Train GRU + inverse","Estimate video actions","Index video","Roll back GRU","Search commentary"):
                    task.stdout=io.StringIO("local test\n")
                    invoke(panel,caption)
                    until=time.monotonic()+3
                    while "lab" in app.jobs.running and time.monotonic()<until:
                        time.sleep(.02)
                        root.update()
                assert start.call_count==5, (start.call_count,[(j.key,j.state,j.message[:80]) for j in app.jobs.recent],list(app.jobs.running))
                invoke(panel,"Stop task")
            panel.destroy()
            print("Picker revalidation, binding editor, dataset and lab command routing verified")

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
            app.input_mode.set("Foreground")
            app.start("autoplay")
            subprocess.run(["xdotool","windowfocus",str(xid)],check=True)
            # The backend announcement precedes focus acquisition and the first action.
            # Exercise loss of an established hold, never the initial focus wait.
            until(lambda: app.game and not app.game.background and app.game.sent > 0, 5)
            root.focus_force()
            until(lambda:"Waiting for game focus" in app.log.get("1.0","end"),4)
            subprocess.run(["xdotool","windowfocus",str(xid)],check=True)
            until(lambda:"Control returned" in app.log.get("1.0","end"),4)
            try:
                subprocess.run(["xdotool","keydown","a"],check=True)
                until(lambda:"Manual control · AI resumes" in app.log.get("1.0","end"),4)
                assert app.worker is not None
                until(lambda:"Watching manual gameplay" in app.log.get("1.0","end"),3)
                time.sleep(.65)
            finally:
                subprocess.run(["xdotool","keyup","a"],check=True)
            until(lambda:app.log.get("1.0","end").count("Control returned")>=2,4)
            assert "manual examples" in app.log.get("1.0","end"),app.log.get("1.0","end")
            learned=app.mapping.memory(app.selected)
            print("Manual examples saved and reloaded:",learned.count)
            assert learned.count>=5 and learned.moves[learned.y[0]]=="left|none"
            until(lambda:"Beacon collected" in app.log.get("1.0","end").split("Control returned")[-1],9)
            subprocess.run(["xdotool","key","F8"],check=True)
            until(lambda:app.worker is None,4)
            print("Manual pause, automatic resume, collection and F8 verified")
            app.start("step")
            subprocess.run(["xdotool","windowfocus",str(xid)],check=True)
            until(lambda:app.worker is None,5)
            assert "Sent d for one step" in app.log.get("1.0","end"),app.log.get("1.0","end")
            print("Foreground test step verified")
            # Hard exit with a confirmed chord and a mouse button down. The independent
            # guard owns no press capability and must release both on pipe EOF.
            from Xlib import X, display, XK
            from contextlib import closing
            subprocess.run(["xdotool","windowfocus",str(xid),"mousemove","--window",str(xid),"390","250"],check=True)
            hard_exit = """
import os, sys, time, threading
from gamesight.controls import GameWindow, Mapping, windows
from gamesight.autoplay import Run, Decision
from gamesight.frames import Timeline
from Xlib import X
t = next(t for t in windows() if t.xid==int(sys.argv[1]) and t.pid==int(sys.argv[2]) and t.title=="Beacon Run")
m = Mapping.preset("WASD")
r = Run(t,m,"play","test",5,True,lambda _:None,threading.Event(),Timeline())
r.win=GameWindow(t,m,True)
r.win.enable_watch(r.stop)
r.act(Decision("guard","right","click","hold",50,50),"Test",("jump",))
keys=r.win.d.query_keymap()
assert all(keys[k//8] & (1<<(k%8)) for k in [r.win.codes["d"],r.win.codes["space"]])
assert r.win.win.query_pointer().mask & X.Button1Mask
os._exit(42)
"""
            with closing(display.Display()) as conn:
                child=subprocess.run([sys.executable,"-B","-c",hard_exit,str(xid),str(app.demo.pid)],timeout=8)
                assert child.returncode==42
                codes=[conn.keysym_to_keycode(XK.string_to_keysym(k)) for k in ("d","space")]
                def released():
                    keys=conn.query_keymap()
                    return not any(keys[k//8] & (1<<(k%8)) for k in codes) and not conn.screen().root.query_pointer().mask & X.Button1Mask
                until(released,1)
            print("Crash release verified for movement, jump and mouse button")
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

assert not callback_errors, callback_errors
