"""Local push-to-talk commands. Speech never starts gameplay."""
import json
import subprocess
import tempfile
import threading

COMMANDS=("stop","show performance","show history","show guide","show chat","read goal","read answer")

def decode(audio):
    with tempfile.NamedTemporaryFile(mode="w",suffix=".jsgf") as grammar:
        grammar.write("#JSGF V1.0; grammar game; public <command> = "+" | ".join(COMMANDS)+";")
        grammar.flush()
        data=subprocess.run(["pocketsphinx","-jsgf",grammar.name,"single","-"],
            input=audio,capture_output=True,timeout=10,check=True)
        word=json.loads(data.stdout).get("t","")
        return word if word in COMMANDS else ""

def listen():
    data=subprocess.run(["arecord","-q","-d","3","-t","raw","-f","S16_LE","-r","16000","-c","1"],
                        capture_output=True,timeout=6,check=True)
    return decode(data.stdout)

def speak(text):
    def play():
        subprocess.run(["espeak-ng","--stdin"],input=text[:850].encode())
    if text:
        threading.Thread(target=play,daemon=True).start()

def microphone(app):
    from .autoplay import task,pop
    from .studio import studio
    if getattr(app,"listening",False):
        return
    app.listening=True
    app.tell("Listening for 3 seconds · "+", ".join(COMMANDS))
    pending=task(listen)
    def poll():
        if pending.empty():
            app.root.after(100,poll)
            return
        app.listening=False
        try:
            word=pop(pending)
        except Exception as exc:
            app.tell("Microphone unavailable · "+str(exc))
            return
        app.tell("Voice · "+(word or "No command recognized"))
        if word=="stop":
            app.stop_run()
            app.jobs.cancel_all()
        elif word=="show performance":
            app.performance()
        elif word=="show history":
            studio(app)
        elif word=="read goal":
            speak(app.objective.get())
        elif word=="read answer":
            speak(app.last_answers.get(app.chat_key(),""))
        elif word=="show guide":
            app.show("Game Library","Guide")
        elif word=="show chat":
            app.show("AI Team","Chat")
    poll()
