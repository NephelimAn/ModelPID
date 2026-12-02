import math
import unittest

from transport.network import Network
from transport.routing import shortest_path
from transport.simulation import Simulation
from transport.equilibrium import braess_comparison


class ModelTests(unittest.TestCase):
    def test_topology_and_bpr(self):
        n = Network()
        self.assertEqual(len(n.nodes), 8)
        self.assertEqual(len(n.roads), 18)
        r = n.roads['GD']
        self.assertEqual(r.cost(600), 54*1.15)
        r.factor = 0
        self.assertTrue(math.isinf(r.cost()))

    def test_astar_matches_dijkstra_all_pairs_and_closures(self):
        for scenario in ['normal', 'braess']:
            for reconstructed in [False, True]:
                n = Network(scenario, reconstructed)
                for closure in [None, 'EF', 'DA', 'GD']:
                    weights = n.weights({k: (i+1)*137 for i, k in enumerate(n.roads)})
                    if closure:
                        weights[closure] = math.inf
                    for a in n.nodes:
                        for b in n.nodes:
                            x = shortest_path(n, weights, a, b, 'dijkstra')
                            y = shortest_path(n, weights, a, b, 'astar')
                            self.assertAlmostEqual(x.cost, y.cost)
                            for k, r in n.roads.items():
                                self.assertLessEqual(n.distance(r.start, b)*n.heuristic_scale,
                                    weights[k] + n.distance(r.end, b)*n.heuristic_scale + 1e-9)

    def test_braess_reproduces_report(self):
        before, after = braess_comparison()
        self.assertTrue(before['converged'] and after['converged'])
        self.assertAlmostEqual(before['mean_time'], 87.2, delta=.1)
        self.assertAlmostEqual(after['mean_time'], 92.3, delta=.1)
        self.assertAlmostEqual(before['cars'], 45.74, delta=.1)
        self.assertAlmostEqual(after['cars'], 50.14, delta=.1)
        self.assertAlmostEqual(after['flows']['GD'], 1101, delta=2)
        for result in [before, after]:
            n = Network('braess')
            for node in n.nodes:
                outgoing = sum(result['flows'][k] for k, r in n.roads.items() if r.start == node)
                incoming = sum(result['flows'][k] for k, r in n.roads.items() if r.end == node)
                self.assertAlmostEqual(outgoing-incoming, 1500 if node == 'F' else -1500 if node == 'A' else 0, places=6)

    def test_determinism_and_vehicle_conservation(self):
        a = Simulation(seed=3)
        b = Simulation(seed=3, algorithm='dijkstra')
        a.run(300); b.run(300)
        self.assertEqual(a.generated, b.generated)
        self.assertEqual(a.generated, len(a.vehicles)+len(a.completed))
        self.assertGreater(len(a.completed), 0)
        self.assertTrue(all(v['travel_time'] > 0 for v in a.completed))

    def test_blocked_agents_wait_and_adaptive_agents_escape(self):
        static = Simulation(adaptive=False, demand=600)
        adaptive = Simulation(adaptive=True, demand=600)
        for sim in [static, adaptive]:
            sim.incident('AD', 0)
            sim.incident('AB', 0)
            sim.run(100)
            self.assertEqual(len(sim.completed), 0)
            self.assertTrue(all(not v.edge for v in sim.vehicles))
            sim.incident('AB', 1)
            sim.run(600)
            self.assertEqual(sim.generated, len(sim.completed)+len(sim.vehicles))
        self.assertGreater(len(adaptive.completed), 0)
        self.assertGreater(adaptive.reroutes, 0)

    def test_window_expires_and_zero_flow(self):
        sim = Simulation(demand=0)
        sim.entries['EF'].append(0)
        sim.run(65)
        self.assertEqual(len(sim.entries['EF']), 0)
        self.assertEqual(sim.generated, 0)


if __name__ == '__main__':
    unittest.main()
