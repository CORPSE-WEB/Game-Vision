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
demo=tk.Toplevel(root)
game=BeaconRun(demo)
root.update()
print("X11 windows",len(windows()))
@performance.measured("test")
def sample():
    time.sleep(.01)
sample()
output=app.metrics.sample(Timeline(),"Ready",False)
assert "Last test" in output and "RAM" in output
print(output)
root.destroy()

