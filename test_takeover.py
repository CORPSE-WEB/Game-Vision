import unittest
from types import SimpleNamespace
from gamesight import autoplay, controls


class Takeover(unittest.TestCase):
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
