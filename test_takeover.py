import unittest
import json
from unittest.mock import Mock, patch
from types import SimpleNamespace
from gamesight import autoplay, controls
from gamesight.backend import vision


class Takeover(unittest.TestCase):
    def retry(self, fps=False, **fields):
        ai = Mock()
        result = dict(view="playing", move="right", spectator_cue="none")
        result.update(dict(hud="visible", card="absent") if fps else dict(controllable_player="visible"))
        result.update(fields)
        ai.chat.return_value.message.content = json.dumps(result)
        with patch.object(vision, "fps_observation", return_value=b"hud"):
            return autoplay.decide(ai, b"frame", controls.Mapping.preset("WASD"),
                                   "Counter-Strike 2" if fps else "Explore", False,
                                   "none", None, context=None)

    def test_retry_uses_keyboard_only(self):
        for fps in (True, False):
            move = self.retry(fps)
            self.assertEqual((move.direction, move.button), ("right", "none"))

    def test_retry_blocks_invalid_or_inactive_views(self):
        for fields in [dict(view="menu"), dict(view="spectator"), dict(move="click"),
                       dict(controllable_player="missing"), dict(fps=True, card="present"),
                       dict(fps=True, hud="missing"), dict(fps=True, view="frozen"),
                       dict(spectator_cue="camera_controls")]:
            with self.subTest(fields=fields), self.assertRaises(autoplay.GameplayUncertain):
                self.retry(**fields)

    def test_stationary_live_view_can_move(self):
        layout = SimpleNamespace(moves=["up"], buttons=["none"])
        live = dict(view="first_person", weapon_in_hand=True, health_and_ammo=True,
                    round_timer=True, player_card=False, spectator_or_dead=False,
                    menu_or_overlay=False, round_ended_or_frozen=False,
                    direction="up", button="none", duration="step")
        self.assertEqual(autoplay.first_person_move(live, layout, False).direction, "up")
        for key, value in dict(view="spectator", player_card=True, menu_or_overlay=True,
                               round_ended_or_frozen=True, spectator_or_dead=None,
                               health_and_ammo=False, button="invalid").items():
            with self.subTest(key=key), self.assertRaises(autoplay.GameplayUncertain):
                autoplay.first_person_move({**live, key:value}, layout, False)

    def test_only_observe_focused_game(self):
        window = SimpleNamespace(held=set(), win=object(), focused=lambda:(False,))
        with self.assertRaises(controls.FocusAway):
            controls.GameWindow.demonstration(window)
        window.focused = lambda:(True,)
        window.codes = {"F8":8}
        window.d = SimpleNamespace(query_keymap=lambda:[0,1])
        with self.assertRaises(controls.Stop):
            controls.GameWindow.demonstration(window)
