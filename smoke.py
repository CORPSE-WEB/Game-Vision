import tkinter as tk
import time
from gamesight.ui import Dashboard
from gamesight.demo import BeaconRun
from gamesight.controls import windows
from gamesight import performance
from gamesight.frames import Timeline

root = tk.Tk()
app = Dashboard(root,None)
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
    finally:
        process.terminate()
@performance.measured("test")
def sample():
    time.sleep(.01)
sample()
output=app.metrics.sample(Timeline(),"Ready",False)
assert "Last test" in output and "RAM" in output
print(output)
root.destroy()

