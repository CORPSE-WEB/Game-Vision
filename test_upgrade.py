import threading
import unittest
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from gamesight import discussion, research, ui, autoplay


class Upgrade(unittest.TestCase):
    def test_claude_opt_in(self):
        with patch.object(discussion,"claude_answer",return_value="ok") as cloud:
            response=discussion.answer("Claude","where","recent","controls",threading.Event(),print)
            self.assertIn("ok",response)
            self.assertIn("recent",cloud.call_args.args[0])
            self.assertNotIn("Claude",discussion.ROLES)

    def test_installed_controls_and_movement_transfer(self):
        from gamesight import storage
        with tempfile.TemporaryDirectory() as folder, patch.object(storage,"DATA",Path(folder)):
            path = Path(folder)/"profile.json"
            bindings = dict(Left=["A"],Right=["D"],Up=["W"],Down=["S"],Jump=["Space"],
                            Grapple=["E"],QuickHeal=["H"],QuickMount=["R"])
            path.write_text(json.dumps({"Selected Profile":"Custom","Custom":{"Mouse And Keyboard":bindings}}))
            layout=research.profile_layout(path)
            self.assertEqual(layout.buttons["grapple"],("e",))
            target=SimpleNamespace(slug="test")
            original=research.Mapping.preset("WASD").memory(target)
            original.add([0]*160,"right|jump")
            original.add([0]*160,"still|interact")
            original.save()
            copied=layout.memory(target)
            self.assertEqual(copied.count,1)
            self.assertEqual(copied.moves[copied.y[0]],"right|jump")

    def test_research_updates_play_without_rebinding(self):
        state=SimpleNamespace(language_enabled=True,research_request=("Example",""),live=True,demo_controller=False,
            first_person=False,cancel_search=threading.Event(),tell=lambda msg:None)
        with patch.object(research,"study",return_value=dict(goal="Collect gems",skills=["Jump gaps"],frames=9)) as study:
            autoplay.Run.start_study(state)
            result=state.live_study.get(timeout=2)
            state.live_study.put(result)
            autoplay.Run.poll_study(state)
            self.assertTrue(study.call_args.kwargs["live"])
            self.assertIn("Collect gems",state.prompt_goal)
            self.assertIn("Jump gaps",state.guide_notes)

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
