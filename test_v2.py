import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
import numpy as np
from gamesight.autoplay import Run, Decision


class Feedback(unittest.TestCase):
    def check_event(self, outcome, event, expected, result):
        r = Mock(last_move="right|click", last_scene="a", track=None, sent=1,
                 demo_controller=False, unresponsive=0, practice=False, reward_total=0)
        r.rewards.record.return_value = 1
        r.outcomes.changes = 0
        r.stuck.check.return_value = False
        frame = NS(gray=np.zeros((8,8),np.uint8))
        later = NS(gray=frame.gray+10)
        move = Decision("", "still", "none", "tap", outcome=outcome,reward_event=event)
        with patch("gamesight.autoplay.tracking.response",return_value=None):
            for _ in range(2):
                Run._record_progress(r,move,frame,later,"b",None,None)
        r.outcomes.record.assert_called_once_with("a","right|click",result)
        r.rewards.record.assert_called_once()
        self.assertEqual(r.rewards.record.call_args.args[-1],expected)
        r.coach.feedback.assert_called_once_with("a","right|click",result,expected,"b")

    def test_damage(self):
        self.check_event("progress","damage","damage","blocked")

    def test_block(self):
        self.check_event("blocked","collect","blocked","blocked")

    def test_duplicate(self):
        self.check_event("progress","collect","collect","progress")
