import csv
import json
import math
from pathlib import Path
import tempfile
from threading import Event
import unittest
from statistics import stdev

from transport.config import ModelConfig
from transport.network import Network
from transport.routing import shortest_path
from transport.simulation import Simulation, Vehicle
from transport.equilibrium import equilibrium
from transport.experiments import export_simulation, run_experiments, aggregate, finish_export
from transport.benchmark import benchmark_algorithms


class RevisionTests(unittest.TestCase):
    def vehicle(self, sim, route, node='A', edge=None, progress=0):
        v = Vehicle(1, 0, node, 'F', route[:], sim.weights.copy(), edge=edge, progress=progress)
        sim.vehicles.append(v)
        sim.generated = 1
        return v

    def test_exact_source_parameters_and_background(self):
        n = Network()
        expected = {'AB':(400,60,3,2700,24), 'BC':(170,60,3,2700,10.2),
            'AD':(405,60,2,1800,24.3), 'DE':(437,60,2,1800,26.2),
            'EF':(566,60,2,1400,34), 'CG':(599,60,2,1400,35.9),
            'GF':(240,60,2,1400,14.4), 'DH':(441,40,2,1400,39.7),
            'HB':(196,60,2,1400,11.8), 'GD':(600,40,1,600,54), 'EG':(617,60,1,600,37)}
        for k, r in n.roads.items():
            e = expected[k if k in expected else k[::-1]]
            self.assertEqual((r.length,r.speed,r.lanes,r.capacity,r.free_time), e)
        self.assertEqual(n.nodes, dict(A=(-164,810),B=(228,885),C=(395,915),D=(-75,415),E=(0,0),F=(557,93),G=(510,328),H=(265,693)))
        b = Network('braess')
        self.assertEqual({k:r.background for k,r in b.roads.items() if r.background}, {'DA':900,'FG':600})
        self.assertEqual(n.roads['AB'].background,1800)
        self.assertEqual(n.roads['AD'].background,1200)
        self.assertEqual(n.roads['EF'].background,900)

    def test_config_parameters_are_used(self):
        c = ModelConfig(alpha=.2,beta=2,cars_per_agent=2,flow_window=30)
        s = Simulation(demand=0,config=c)
        s.entries['EF'].append(0)
        s._update_weights()
        r = s.network.roads['EF']
        self.assertAlmostEqual(s.weights['EF'], 34*(1+.2*((900+240)/1400)**2))
        s.run(30)
        self.assertEqual(len(s.entries['EF']),0)
        self.assertEqual(r.alpha,.2)

    def test_mid_edge_reroute_keeps_position_and_connectivity(self):
        s = Simulation(demand=0)
        v = self.vehicle(s,['DE','EF'],edge='AD',progress=.4)
        s.incident('EF',0)
        self.assertEqual((v.edge,v.progress,v.node),('AD',.4,'A'))
        self.assertNotEqual(v.route,['DE','EF'])
        self.assertEqual(v.route[0][0],'D')
        self.assertNotIn('EF',v.route)
        self.assertEqual(s.reroutes,1)
        self.assertEqual(s.changes,1)
        searches = s.searches
        s._update_weights()
        self.assertEqual(searches,s.searches)
        s.step()
        self.assertGreater(v.progress,.4)

    def test_current_edge_closure_does_not_teleport(self):
        s=Simulation(demand=0)
        v=self.vehicle(s,['DE','EF'],edge='AD',progress=.8)
        s.incident('AD',0)
        s.run(1)
        self.assertEqual(v.edge,'AD')
        self.assertGreater(v.progress,.8)
        self.assertLess(v.progress,1)

    def test_periodic_replanning_during_motion(self):
        s=Simulation(demand=0)
        v=self.vehicle(s,['DE','EF'],edge='AD',progress=.1)
        s.network.roads['EF'].factor=.1
        s.run(4.9)
        self.assertEqual(s.reroutes,0)
        s.run(.1)
        self.assertGreater(s.reroutes,0)
        self.assertEqual(v.edge,'AD')

    def test_threshold_gain_and_change_interval(self):
        s=Simulation(demand=0,algorithm='dijkstra')
        s.weights={k:1000. for k in s.network.roads}
        for k in ('AD','DE','EF'): s.weights[k]=10
        for k in ('AB','BC','CG','GF'): s.weights[k]=7.2
        v=self.vehicle(s,['AD','DE','EF'])
        v.reference['AD']=10/1.199
        s._reroute(v)
        self.assertEqual(s.reroutes,0)
        v.reference['AD']=10/1.2
        s._reroute(v)
        self.assertEqual(s.reroutes,1)
        self.assertEqual(s.changes,0)  # выигрыш всего 4%
        s.time=5
        for k in ('AB','BC','CG','GF'): s.weights[k]=7
        s._reroute(v)
        self.assertEqual(s.changes,1)
        s.time=34.9
        s.weights['CG']=math.inf
        s._reroute(v)
        self.assertEqual(s.reroutes,2)
        s.time=35
        s._reroute(v)
        self.assertEqual(s.reroutes,3)

    def test_failure_and_waiting_counters(self):
        s=Simulation(demand=0,adaptive=False)
        v=self.vehicle(s,['AD','DE','EF'])
        s.incident('AD',0)
        s.run(2)
        self.assertEqual(v.edge,None)
        self.assertAlmostEqual(v.waiting_time,2)
        self.assertEqual(s.queues()['A'],1)
        self.assertEqual(s.queue_max['A'],1)
        self.assertEqual(s.summary()['blocked'],1)
        s.search('A','F',{k:math.inf for k in s.weights},reroute=True)
        self.assertEqual(s.failed_searches,1)
        self.assertEqual(s.reroutes,1)
        self.assertEqual(s.changes,0)

    def test_generation_stops_and_drains(self):
        s=Simulation(demand=0,scenario='free',goal='B',generation_duration=1,observation_duration=100)
        s.next_arrival=.2
        s.run_experiment()
        self.assertEqual(s.generated,1)
        self.assertEqual(len(s.completed),1)
        self.assertLess(s.time,30)
        self.assertTrue(s.finished)
        self.assertAlmostEqual(s.summary()['output_cars_per_hour'],36000/s.time)

    def test_permanent_closure_bounded_and_unfinished_nonzero(self):
        s=Simulation(demand=0,adaptive=False,generation_duration=1,observation_duration=100,max_duration=10)
        s.next_arrival=.2
        s.incident('AD',0)
        s.run_experiment()
        self.assertEqual(s.time,10)
        self.assertEqual(s.summary()['unfinished'],1)
        self.assertIsNone(s.summary()['mean_time'])
        self.assertEqual(s.unfinished_trips()[0]['blocked'],True)
        self.assertGreater(s.unfinished_trips()[0]['elapsed_s'],0)

    def test_restore_scheduled_and_no_entry_when_closed(self):
        s=Simulation(demand=0,adaptive=False,events=[dict(time=0,edge='AD',factor=0),dict(time=2,edge='AD',factor=1)])
        v=self.vehicle(s,['AD','DE','EF'])
        s.run(1.9)
        self.assertIsNone(v.edge)
        self.assertEqual(len(s.entries['AD']),0)
        s.run(.1)
        self.assertEqual(v.edge,'AD')
        self.assertEqual(len(s.entries['AD']),1)

    def test_fifo_order_capacity_and_no_bpr_double_count(self):
        s=Simulation(demand=0,queue_mode=True,adaptive=False)
        # Сервис AB: (2700-1800)/10 = 90 агентов/ч, интервал 40 с.
        first=self.vehicle(s,['AB','BC','CG','GF'])
        first.id=2; first.queued_edge='AB'; first.queue_since=0
        second=self.vehicle(s,['AB','BC','CG','GF'])
        second.id=1; second.queued_edge='AB'; second.queue_since=1
        s.step()
        self.assertEqual(first.edge,'AB')
        self.assertIsNone(second.edge)
        s.run(24)
        self.assertNotEqual(first.edge,'AB')  # движение по t0=24, BPR не добавляет задержку
        s.run(15.8)
        self.assertIsNone(second.edge)
        s.run(.2)
        self.assertEqual(second.edge,'AB')
        self.assertAlmostEqual(s.entries['AB'][-1]-s.entries['AB'][0],40,places=6)

    def test_free_weights_fixed(self):
        s=Simulation(scenario='free',demand=3000)
        weights=s.weights.copy()
        s.run(100)
        self.assertEqual(s.weights,weights)
        with self.assertRaises(ValueError): s.incident('EF',0)

    def test_final_equilibrium_gap_matches_returned_flow(self):
        n=Network('braess',True)
        r=equilibrium(n,max_iterations=1)
        total=sum(r['flows'][k]*r['weights'][k] for k in r['flows'])
        best=shortest_path(n,r['weights'],'F','A')
        self.assertAlmostEqual(r['gap'],(total-1500*best.cost)/total)
        self.assertEqual(r['gap'],r['history'][-1]['gap'])
        self.assertAlmostEqual(r['mean_time'],r['history'][-1]['mean_time'])

    def test_memory_separate_and_export_empty_overwrites(self):
        s=Simulation(demand=0)
        s.search('A','F',s.weights)
        calls,ns=s.searches,s.search_ns
        self.assertGreater(s.measure_memory(),0)
        self.assertEqual((s.searches,s.search_ns),(calls,ns))
        with tempfile.TemporaryDirectory() as tmp:
            export_simulation(s,tmp)
            Path(tmp,'trips.csv').write_text('stale data',encoding='utf-8')
            export_simulation(s,tmp)
            with Path(tmp,'trips.csv').open(encoding='utf-8-sig') as stream:
                self.assertEqual(list(csv.DictReader(stream)),[])
            for name in ('unfinished_trips.csv','routing.csv','queues.csv','config.json'):
                self.assertTrue(Path(tmp,name).exists())
            self.assertIsNone(s.summary()['trip_time_s_median'])
            self.assertEqual(json.loads(Path(tmp,'config.json').read_text(encoding='utf-8'))['model']['cars_per_agent'],10)

    def test_batch_same_arrivals_and_aggregation(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows=run_experiments(tmp,duration=2,observation=0,seeds=(42,43),scenarios=('free',),
                                 benchmark_repeats=1,plots=False)
            self.assertEqual(len(rows),8)
            for seed in (42,43):
                self.assertEqual(len({r['generated'] for r in rows if r['seed']==seed}),1)
            grouped=aggregate(rows)
            self.assertEqual(len(grouped),4)
            self.assertTrue(all(r['repetitions']==2 for r in grouped))
            self.assertAlmostEqual(grouped[0]['generated_std'],stdev([rows[0]['generated'],rows[4]['generated']]))

    def test_cancel_series_without_infinite_wait(self):
        cancel=Event();cancel.set()
        with tempfile.TemporaryDirectory() as tmp:
            rows=run_experiments(tmp,cancel=cancel,plots=False)
            self.assertEqual(rows,[])
            self.assertTrue(json.loads(Path(tmp,'config.json').read_text(encoding='utf-8'))['cancelled'])

    def test_benchmark_independent_paired_and_no_trace_during_timer(self):
        # Проверяем несколько снимков, полный набор проверяется пакетным интеграционным запуском.
        rows=benchmark_algorithms(repeats=2,warmup=1,seeds=(42,))
        self.assertEqual(len(rows),224*2*2)
        self.assertTrue(all(r['peak_bytes']>0 and r['elapsed_ns']>0 for r in rows))
        for i in range(0,len(rows),2):
            self.assertAlmostEqual(rows[i]['cost_s'],rows[i+1]['cost_s'])

    def test_export_manifest_removes_only_owned_files_within_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp,'output');root.mkdir()
            outside=Path(tmp,'outside.csv');outside.write_text('keep')
            (root/'owned.csv').write_text('stale')
            (root/'user.csv').write_text('keep')
            (root/'artifact_manifest.json').write_text(json.dumps(['owned.csv','../outside.csv']))
            finish_export(root,[])
            self.assertFalse((root/'owned.csv').exists())
            self.assertTrue((root/'user.csv').exists())
            self.assertTrue(outside.exists())

    def test_transient_vertex_is_not_a_waiting_queue(self):
        s=Simulation(demand=0,scenario='free',adaptive=False)
        v=self.vehicle(s,['DE','EF'],edge='AD',progress=.99999)
        s.step()
        self.assertIsNone(v.edge)
        self.assertEqual(s.summary()['waiting_agents'],0)
        s.step()
        self.assertEqual(v.edge,'DE')
        self.assertEqual(v.waiting_time,0)


if __name__=='__main__': unittest.main()
