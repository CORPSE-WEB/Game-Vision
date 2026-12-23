import threading
import unittest
from unittest.mock import patch
from gamesight import discussion, research, ui, autoplay


class Upgrade(unittest.TestCase):
    def test_hours(self):
        for n in (1,2,4):
            self.assertEqual(ui.play_seconds(f"{n} hour"+("s" if n>1 else "")),3600*n)

    def test_online(self):
        self.assertFalse(autoplay.BAD_VIEW.search("multiplayer players racing"))
        self.assertTrue(autoplay.BAD_VIEW.search("multiplayer lobby"))

    def test_keys(self):
        self.assertNotIn("keys",research.parse('{"controls":"jump","keys":["Alt"]}'))
        self.assertIn("keys",research.parse('{"controls":"space jump","keys":["","","","","space","","",""],"labels":["jump","","",""]}'))

    def test_route(self):
        with patch.object(discussion,"ask",side_effect=["strategy","ok"]) as ask:
            result=discussion.answer("Auto","how","last","game",threading.Event(),lambda x:None)
            self.assertIn("Strategy",result)
            self.assertIn("last",ask.call_args.args[1])

    def test_all(self):
        with patch.object(discussion,"ask",side_effect=["answer"]*len(discussion.ROLES)+["coder"]):
            result=discussion.answer("All agents","how","","",threading.Event(),lambda x:None)
            self.assertTrue(result.startswith("Selected · Coder"))
            self.assertEqual(result.count("answer"),len(discussion.ROLES))


    def test_rank(self):
        videos = [dict(title=t,id=i) for i,t in enumerate([
            "Apex TAS speedrun expert guide","Other game expert","Apex expert guide"])]
        self.assertEqual(research.candidate("Apex",videos,False),2)

    def test_filter(self):
        data=dict(keys=["Left","Right","Up","Down","a","b","c","z"],labels=["move left","dodge","attack","jump"])
        research.supported_keys(data,{"guide":"Use arrow keys. Z = jump"})
        self.assertEqual(data["keys"][4:],["","","","z"])

    def test_literal(self):
        data={}
        research.supported_keys(data,{"source":"Jump: Z. X = attack. Dash: C. Dash: D."})
        self.assertEqual(data["keys"][4:],["z","x","",""])
