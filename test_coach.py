import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from gamesight import coach,storage,discussion,voice

class Training(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(storage,"DATA",Path(tmp.name)))
        self.runinfo=SimpleNamespace(sent=4,reward_total=15,timeline=SimpleNamespace(detail="jump"))

    def session(self,profile="a",record=False):
        result=coach.Coach("game","goal",profile,record)
        self.addCleanup(result.db.close)
        return result

    def test_alternative_requires_repeated_evidence(self):
        c=self.session()
        allowed={"left|none","right|none"}
        for n in range(2):
            c.feedback("x","left|none","blocked","unclear","y")
            c.feedback("x","right|none","progress","unclear","y")
            self.assertEqual(c.alternative("x","left|none",allowed),"right|none" if n else None)
        self.assertIsNone(c.alternative("x","left|none",{"left|none"}))
        c.save(self.runinfo,"Complete")
        self.assertEqual(self.session().alternative("x","left|none",allowed),"right|none")
        self.assertEqual(self.session("b").learned("x"),[])

    def test_interruption(self):
        first=self.session()
        first.db.close()
        self.session()
        self.assertEqual(coach.history("game")[1][3],"Interrupted")

    def test_privacy(self):
        for enabled in (True,False):
            session=self.session(record=enabled)
            session.snapshot(self.runinfo,SimpleNamespace(jpg=b"sample"),"death")
            session.save(self.runinfo,"Complete")
            self.assertEqual(len(coach.replay(session.id)),int(enabled))
        self.assertEqual(coach.history("other"),[])

    def test_ambiguous(self):
        session=self.session()
        session.feedback("x","left|none","unclear","unclear","y")
        self.assertEqual(session.learned("x"),[])

    def test_no_voice_start(self):
        self.assertFalse({"play","start","train"}.intersection(voice.COMMANDS))

    def test_roles(self):
        self.assertTrue({"navigator","trainer","critic","performance","researcher"} <= set(discussion.OPTIONS))

    def test_sequel(self):
        from gamesight import research
        self.assertFalse(research.matches_title("Moon Trail","Moon Trail Eclipse PC Settings"))
        self.assertFalse(research.matches_title("Moon Trail","Moon Trail II controls"))
        self.assertTrue(research.matches_title("Moon Trail","Best Moon Trail Keyboard Guide"))

    def test_practice_demo(self):
        from gamesight import autoplay
        from gamesight.controls import Mapping
        from gamesight.frames import Timeline
        from verify_gameplay import SDLFixture
        import threading
        game=SDLFixture()
        game.request_help=False
        stop=threading.Event()
        log=[]
        run=autoplay.Run(game.target,Mapping.preset("WASD"),"play","Collect beacon",9,
                         False,log.append,stop,Timeline())
        run.reflex=run.practice=run.record=True
        def labels(*args):
            if game.game.count:
                stop.set()
            return autoplay.Decision("markers","still","none","step",player="blue",target="yellow")
        with patch.object(autoplay,"GameWindow",return_value=game),patch.object(
                autoplay,"warm",return_value=(None,"test")),patch.object(autoplay,"decide",labels):
            run.run(already_locked=True)
        self.assertTrue(game.game.count)
        self.assertFalse(game.held)
        rows=coach.history(game.target.slug)
        self.assertTrue(coach.replay(rows[0][0]))
        self.assertTrue(any(x.detail.startswith("Reflex") for x in run.timeline.snapshot()))
