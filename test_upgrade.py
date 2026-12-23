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

    def test_steam_keys(self):
        cfg='"a" "+left"\n"d" "+right"\n"w" "+forward"\n"s" "+back"\n"SPACE" "+jump"\n"e" "+use"\n"b" "buymenu"\n"x" "+jump; other"'
        layout=research.valve_layout(cfg)
        self.assertEqual(layout.keys,("a","d","w","s","space","e","",""))
        self.assertEqual(layout.labels[:2],("jump","interact"))
        self.assertNotIn("e",research.valve_layout(cfg+'\n"e" "unbind"').bound)

    def test_plan(self):
        from unittest.mock import Mock
        from gamesight.controls import Mapping
        target=Mock(browser=True)
        target.settings.is_file.return_value=False
        guide=dict(goal="Reach the exit",control_version=2)
        research.supported_keys(guide,{"source":"Move with WASD. Jump: Z"})
        layout,goal,origin=research.plan(target,"Example",guide)
        self.assertEqual(goal,"Reach the exit")
        self.assertEqual(layout.keys[:5],("a","d","w","s","z"))
        self.assertEqual(origin,"Guide defaults")
        target.settings.is_file.return_value=True
        target.load.return_value=Mapping.preset("Arrows")
        self.assertEqual(research.plan(target,"Example",guide)[0],target.load.return_value)
        self.assertEqual(research.plan(target,"Example",guide,False)[0],layout)
        target.save.assert_not_called()

    def test_objective_rejects_video_description(self):
        self.assertTrue(research.needs_lookup({"goal":"Showcase gameplay","control_version":2}))
        self.assertFalse(research.needs_lookup({"goal":"Find the exit","control_version":2}))

    def test_no_cross_game_reuse(self):
        from unittest.mock import Mock
        target=Mock(browser=True)
        target.settings.is_file.return_value=False
        _,goal,source=research.plan(target,"Other",{})
        self.assertIn("visible",goal)
        self.assertIn("Unverified",source)
