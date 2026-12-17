import math
import unittest

import numpy as np

from services.evacuation_routing import Goal, forecast, plan_route, shortest_distances
from services.evacuation_sim import INTENSITY_PRESETS


class RoutingTest(unittest.TestCase):
    def setUp(self):
        self.mask = np.ones((3, 5), dtype=bool)
        self.deadline = np.full(self.mask.shape, np.inf)
        self.goals = {(4, 1): [Goal("door")]}
        self.factor = np.ones(self.mask.shape)

    def route(self, speed=1., reaction=0., now=0.):
        dist = shortest_distances(self.mask, self.goals, 1.)
        return plan_route((0, 1), self.goals, dist, self.deadline,
                          self.factor / speed, 1., speed, now, reaction)

    def test_no_exit(self):
        self.goals.clear()
        self.assertIsNone(self.route())

    def test_closed_partition(self):
        self.mask[:, 2] = False
        self.assertIsNone(self.route())

    def test_no_diagonal_corner_cut(self):
        self.mask[1, 1] = self.mask[0, 0] = self.mask[2, 0] = False
        self.assertIsNone(self.route())

    def test_door_closes_on_arrival(self):
        self.deadline[1, 4] = 4.
        self.assertIsNone(self.route())

    def test_speed_changes_route(self):
        self.deadline[1, 2] = 2.
        self.assertNotIn((2, 1), self.route().cells)
        self.assertIn((2, 1), self.route(speed=2.).cells)

    def test_reaction_consumes_margin(self):
        self.deadline[1, 4] = 5.
        self.assertIsNone(self.route(reaction=1.))

    def test_replanning_does_not_repeat_reaction(self):
        self.assertEqual(self.route(now=3., reaction=2.).finish, 7.)

    def test_queue_changes_exit(self):
        self.goals[0, 0] = [Goal("busy", available_at=6.)]
        self.assertEqual(self.route().target, "door")
        self.assertEqual(self.route(now=7.).target, "busy")

    def test_queue_exceeds_deadline(self):
        self.deadline[1, 4] = 5.
        self.goals[4, 1] = [Goal("busy", available_at=5.)]
        self.assertIsNone(self.route())

    def test_window_delay_is_physical_but_preference_is_not(self):
        self.goals[4, 1] = [Goal("window", delay=2.5, preference=15.)]
        self.deadline[1, 4] = 7.
        self.assertEqual(self.route().finish, 6.5)
        self.deadline[1, 4] = 6.
        self.assertIsNone(self.route())

    def test_smoke_slowdown(self):
        self.factor[1, 2] = 3.
        self.assertNotIn((2, 1), self.route().cells)

    def test_no_hazardous_fallback(self):
        self.deadline[:, 2] = 1.
        self.assertIsNone(self.route())

    def test_forecast(self):
        cut, door = forecast(np.array([0., 4., np.inf]), INTENSITY_PRESETS["中等"], 120.)
        self.assertEqual(cut[0], 0.)
        self.assertLessEqual(door[1], cut[1])
        self.assertTrue(math.isfinite(cut[1]))
        self.assertTrue(math.isinf(cut[2]))

    def test_random_maps_against_independent_all_pairs(self):
        rng = np.random.default_rng(42)
        for _ in range(100):
            mask = rng.random((6, 8)) > .25
            mask[5, 7] = True
            goals = {(7, 5): [Goal("exit")]}
            costs = np.full((48, 48), np.inf)
            for i in range(48):
                z, x = divmod(i, 8)
                for j in range(48):
                    b, a = divmod(j, 8)
                    if max(abs(x-a), abs(z-b)) <= 1 and mask[z, x] and mask[b, a] and mask[b, x] and mask[z, a]:
                        costs[i, j] = math.hypot(x-a, z-b)
            for k in range(48):
                costs = np.minimum(costs, costs[:, k, None] + costs[k, :])
            dist = shortest_distances(mask, goals, 1.)
            np.testing.assert_allclose(dist.ravel(), costs[:, 47])
            for i in range(48):
                z, x = divmod(i, 8)
                route = plan_route((x, z), goals, dist, np.full_like(dist, np.inf),
                                   np.ones_like(dist), 1., 1., 0.)
                self.assertAlmostEqual(route.finish if route else math.inf, costs[i, 47])
