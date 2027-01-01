"""Per-profile tabular learning, checkpointed sessions and sampled local replays."""
import json
import sqlite3
import time
from contextlib import closing
from . import storage

def connect(*, transfer=False):
    storage.DATA.mkdir(parents=True,exist_ok=True,mode=0o700)
    db=sqlite3.connect(storage.DATA/"sessions.sqlite",check_same_thread=not transfer,timeout=1)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS sessions(id INTEGER PRIMARY KEY, game TEXT, goal TEXT,
        started REAL, status TEXT, actions INTEGER DEFAULT 0, progress INTEGER DEFAULT 0,
        blocked INTEGER DEFAULT 0, reward REAL DEFAULT 0, notes TEXT DEFAULT '');
    CREATE TABLE IF NOT EXISTS session_meta(session INTEGER PRIMARY KEY,duration REAL,checkpoint TEXT,confidence REAL,survival REAL);
    CREATE TABLE IF NOT EXISTS skills(profile TEXT, scene TEXT, action TEXT, value REAL,
        visits INTEGER, PRIMARY KEY(profile,scene,action));
    CREATE TABLE IF NOT EXISTS clips(id INTEGER PRIMARY KEY, session INTEGER,
        step INTEGER, event TEXT, detail TEXT, jpg BLOB);
    CREATE TABLE IF NOT EXISTS actions(session INTEGER, step INTEGER, frame REAL,
        sent REAL, action TEXT, duration TEXT, origin TEXT, x INTEGER, y INTEGER,
        outcome TEXT DEFAULT 'unclear', event TEXT DEFAULT 'unclear', reward INTEGER DEFAULT 0,
        PRIMARY KEY(session,step));
    CREATE TABLE IF NOT EXISTS action_trace(session INTEGER, step INTEGER, frame_id INTEGER,
        intended TEXT, inputs TEXT, frame_age REAL, ended REAL, after_id INTEGER,
        evidence TEXT, PRIMARY KEY(session,step));
    CREATE TABLE IF NOT EXISTS session_events(
        session INTEGER,frame_id INTEGER,observed REAL,event TEXT,reward INTEGER,
        PRIMARY KEY(session,frame_id,event));
    CREATE TABLE IF NOT EXISTS transitions(
        session INTEGER,step INTEGER,observed REAL,before_state TEXT,after_state TEXT,
        reward INTEGER,event TEXT,evidence TEXT,PRIMARY KEY(session,step));
    CREATE INDEX IF NOT EXISTS recent_games ON sessions(game, id DESC);
    CREATE INDEX IF NOT EXISTS session_clips ON clips(session, id);
    """)
    return db

class Coach:
    def __init__(self,slug,goal,profile,record=False):
        self.record=record
        self.started=time.monotonic()
        self.db=connect(transfer=True)
        self.db.execute("UPDATE sessions SET status='Interrupted' WHERE status='Running'")
        self.id=self.db.execute("INSERT INTO sessions(game,goal,started,status) VALUES(?,?,?,'Running')",
                                (slug,goal[:300],time.time())).lastrowid
        self.db.commit()
        self.profile=profile
        self.bad=self.good=self.next_frame=self.next_save=0
        self.next_commit=0
        self.failures={}
        self.hits={}

    def executed(self,step,frame,sent,label,decision,origin):
        self.db.execute("""INSERT INTO actions(session,step,frame,sent,action,duration,origin,x,y)
            VALUES(?,?,?,?,?,?,?,?,?)""",(self.id,step,frame,sent,label,decision.duration,origin,
            decision.x if decision.button=="click" else None,
            decision.y if decision.button=="click" else None))
        if step%500==0:
            self.db.execute("DELETE FROM actions WHERE rowid <= (SELECT rowid FROM actions ORDER BY rowid DESC LIMIT 1 OFFSET 100000)")

    def trace(self,step,frame_id,intended,keys,button,age):
        self.db.execute("INSERT INTO action_trace(session,step,frame_id,intended,inputs,frame_age) VALUES (?,?,?,?,?,?)",
            (self.id,step,frame_id,intended,"+".join(keys)+" / "+button,age))
        if step%500==0:
            self.db.execute("DELETE FROM action_trace WHERE rowid <= (SELECT rowid FROM action_trace ORDER BY rowid DESC LIMIT 1 OFFSET 100000)")

    def ended(self,step,t):
        self.db.execute("UPDATE action_trace SET ended=? WHERE session=? AND step=? AND ended IS NULL",(t,self.id,step))

    def observed(self,step,index,evidence):
        self.db.execute("UPDATE action_trace SET after_id=?,evidence=? WHERE session=? AND step=?",(index,evidence,self.id,step))

    def result(self,step,outcome,event,reward):
        self.db.execute("UPDATE actions SET outcome=?,event=?,reward=? WHERE session=? AND step=?",
            (outcome,event,reward,self.id,step))

    def transition(self,a,view,event,reward,evidence):
        def observation(v):
            return json.dumps(dict(id=v.frame.index,t=v.frame.start,scene=v.scene,
                health=v.health,player=v.player,enemy=v.enemy,resource=v.resource,
                obstacle=v.wall,signals=sorted(v.signals),incoming=bool(v.incoming),
                confidence=float(v.confidence)),separators=(",",":"),allow_nan=False)
        saved=self.db.execute("INSERT OR IGNORE INTO transitions VALUES(?,?,?,?,?,?,?,?)",
            (self.id,a.step,view.frame.start,observation(a.view),observation(view),reward,event,evidence))
        if a.step%512==0:
            self.db.execute("DELETE FROM transitions WHERE rowid <= (SELECT rowid FROM transitions ORDER BY rowid DESC LIMIT 1 OFFSET 100000)")
        return bool(saved.rowcount)

    def session_event(self,view,event,reward):
        result=self.db.execute("INSERT OR IGNORE INTO session_events VALUES(?,?,?,?,?)",
            (self.id,view.frame.index,view.frame.start,event,reward))
        if self.db.in_transaction and time.monotonic()>=self.next_commit:
            self.db.commit()
            self.next_commit=time.monotonic()+.5
        return bool(result.rowcount)

    def learned(self,scene):
        return self.db.execute("SELECT action,round(value,2),visits FROM skills WHERE profile=? AND scene=? ORDER BY value DESC",
                               (self.profile,scene)).fetchall()

    def feedback(self,scene,action,outcome,event,next_scene):
        bad=event in ("blocked","death","damage") or outcome=="blocked"
        good=not bad and (outcome=="progress" or event in ("collect","progress","kill","craft","dodge"))
        if not (bad or good):
            return
        self.bad+=int(bad)
        self.good+=int(good)
        counts=self.failures if bad else self.hits
        counts[action]=counts.get(action,0)+1
        future=max([0.0]+[r[1] for r in self.learned(next_scene)]) if not bad else 0
        target=(-1 if bad else 1)+.55*future
        self.db.execute("""INSERT INTO skills VALUES(?,?,?,?,1)
          ON CONFLICT(profile,scene,action) DO UPDATE SET
          value=.65*value+.35*excluded.value, visits=visits+1""",
          (self.profile,scene,action,target))

    def alternative(self,scene,action,allowed):
        rows=self.learned(scene)
        if not any(a==action and q<-.45 and n>=2 for a,q,n in rows):
            return None
        return next((a for a,q,n in rows if n>=2 and q>.45 and a in allowed
                     and a.endswith("|none") and a!="still|none"),None)

    def snapshot(self,run,frame,event,step=None):
        now=time.monotonic()
        if self.record and (now>=self.next_frame or event in ("damage","death","blocked")):
            self.next_frame=now+2
            self.db.execute("INSERT INTO clips(session,step,event,detail,jpg) VALUES(?,?,?,?,?)",
                            (self.id,run.sent if step is None else step,event,getattr(frame,"detail",run.timeline.detail),frame.jpg))
            self.db.execute("DELETE FROM clips WHERE id <= (SELECT id FROM clips ORDER BY id DESC LIMIT 1 OFFSET 1800)")
        if self.db.in_transaction and now>=self.next_commit:
            self.next_commit=now+.5
            self.db.commit()
        if now>=self.next_save:
            self.next_save=now+5
            self.save(run,"Running")

    def save(self,run,status):
        top=lambda counts: max(counts,key=counts.get) if counts else "unknown"
        notes=f"Most progress: {top(self.hits)}. Most setbacks: {top(self.failures)}."
        if not run.sent and hasattr(run, "last_pause"):
            notes = (f"{run.confirmed} confirmed views, {run.retry_checks} short checks. "
                     f"Last pause · {run.last_pause or 'No decision completed'}")
        self.db.execute("UPDATE sessions SET status=?,actions=?,progress=?,blocked=?,reward=?,notes=? WHERE id=?",
                        (status,run.sent,self.good,self.bad,run.reward_total,notes,self.id))
        deaths=self.db.execute("SELECT min(observed) FROM (SELECT observed FROM transitions WHERE session=? AND event='death' UNION ALL SELECT observed FROM session_events WHERE session=? AND event='death')",(self.id,self.id)).fetchone()[0]
        trial=getattr(run,"trial",None)
        timing=getattr(run,"timing",None)
        self.db.execute("INSERT OR REPLACE INTO session_meta VALUES(?,?,?,?,?)",(self.id,
            time.monotonic()-self.started,getattr(trial,"version",""),getattr(timing,"confidence",None),
            deaths-self.started if deaths and deaths>=self.started else None))
        self.db.commit()
        if status!="Running":
            from .backend.metrics import report
            report(run)
            self.db.close()

def history(slug):
    with closing(connect()) as db:
        return db.execute("SELECT id,started,goal,status,actions,progress,blocked,reward,notes FROM sessions WHERE game=? ORDER BY id DESC LIMIT 40",(slug,)).fetchall()

def replay(session):
    with closing(connect()) as db:
        return db.execute("SELECT step,event,detail,jpg FROM clips WHERE session=? ORDER BY id",(session,)).fetchall()
