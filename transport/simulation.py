from collections import deque, Counter
from dataclasses import dataclass, field, asdict
from math import inf, isfinite
import random

from .config import DEFAULT_CONFIG
from .network import Network
from .routing import shortest_path
from .metrics import sample_stats, memory_peak


@dataclass
class Vehicle:
    id: int
    born: float
    node: str
    goal: str
    route: list[str]
    reference: dict
    edge: str | None = None
    progress: float = 0
    last_change: float = -inf
    last_check: float = -inf
    waiting_time: float = 0
    waiting: bool = False
    queued_edge: str | None = None
    queue_since: float = inf
    travelled: list[str] = field(default_factory=list)


class Simulation:
    """BPR по умолчанию; независимый экспериментальный FIFO без BPR.

    Меняется только хвост пути после текущего ребра, прогресс сохраняется.
    Интервал 30 с соблюдается и при ДТП: до истечения агент может ждать.
    """
    def __init__(self, algorithm='astar', adaptive=True, demand=1500, seed=42,
                 scenario='normal', reconstructed=False, start=None, goal=None,
                 config=DEFAULT_CONFIG, queue_mode=False, generation_duration=None,
                 observation_duration=600, max_duration=None, events=()):
        if not isfinite(demand) or demand < 0:
            raise ValueError('Поток должен быть конечным и неотрицательным')
        if algorithm not in ('astar', 'dijkstra'):
            raise ValueError('Неизвестный алгоритм')
        for value in (generation_duration, observation_duration, max_duration):
            if value is not None and (not isfinite(value) or value < 0):
                raise ValueError('Периоды должны быть конечными и неотрицательными')
        self.config = config
        self.network = Network(scenario, reconstructed, config)
        self.algorithm, self.adaptive, self.demand = algorithm, adaptive, demand
        self.seed, self.scenario, self.reconstructed = seed, scenario, reconstructed
        self.queue_mode = queue_mode
        self.generation_duration = generation_duration
        self.observation_duration = observation_duration
        self.max_duration = max_duration
        self.start = start or ('F' if scenario == 'braess' else 'A')
        self.goal = goal or ('A' if scenario == 'braess' else 'F')
        if self.start == self.goal or self.start not in self.network.nodes or self.goal not in self.network.nodes:
            raise ValueError('Выберите разные существующие узлы')
        self.events = sorted([dict(e) for e in events], key=lambda e: e['time'])
        for e in self.events:
            if e['edge'] not in self.network.roads or not isfinite(e['time']) or e['time'] < 0 or not 0 <= e['factor'] <= 1:
                raise ValueError('Некорректное событие')
        if scenario == 'free' and self.events:
            raise ValueError('Контрольный сценарий свободных дорог не содержит ДТП')
        self.event_index = 0
        self.incident_history = []
        self.rng = random.Random(seed)
        self.time = 0.
        self.next_arrival = self._arrival_interval()
        self.next_update = config.weight_period
        self.next_record = config.weight_period
        self.entries = {k: deque() for k in self.network.roads}
        self.next_entry = {k: 0. for k in self.network.roads}
        self.vehicles = []
        self.completed = []
        self.generated = self.reroutes = self.changes = self.searches = self.expanded = self.search_ns = 0
        self.initial_searches = self.failed_searches = self.max_active = 0
        self.routing_history, self.search_tasks = [], []
        self.search_peak_bytes = None
        self.history, self.edge_history, self.queue_history = [], [], []
        self.queue_max = {node: 0 for node in self.network.nodes}
        self.weights = self._current_weights()
        self.last_finite = {k: w if isfinite(w) else self.network.roads[k].free_time for k, w in self.weights.items()}
        self._process_events()
        self._record()

    @property
    def agent_flow_scale(self):
        return 3600*self.config.cars_per_agent/self.config.flow_window

    @property
    def finished(self):
        if self.time >= self.time_limit-1e-8:
            return True
        return self.generation_duration is not None and self.time >= self.generation_duration and not self.vehicles

    @property
    def time_limit(self):
        limit = inf if self.generation_duration is None else self.generation_duration+self.observation_duration
        return min(limit, self.max_duration if self.max_duration is not None else inf)

    def parameters(self):
        return dict(algorithm=self.algorithm, adaptive=self.adaptive, demand_cars_per_hour=self.demand,
                    seed=self.seed, scenario=self.scenario, reconstructed=self.reconstructed,
                    start=self.start, goal=self.goal, queue_mode=self.queue_mode,
                    generation_duration_s=self.generation_duration, observation_duration_s=self.observation_duration,
                    max_duration_s=self.max_duration, model=asdict(self.config), events=self.events,
                    applied_events=self.incident_history)

    def _arrival_interval(self):
        return self.rng.expovariate(self.demand/(3600*self.config.cars_per_agent)) if self.demand else inf

    def search(self, node, goal, weights, reroute=False, vehicle_id=None):
        result = shortest_path(self.network, weights, node, goal, self.algorithm)
        self.searches += 1
        self.expanded += result.expanded
        self.search_ns += result.elapsed_ns
        self.reroutes += int(reroute)
        self.initial_searches += int(not reroute)
        self.failed_searches += int(not isfinite(result.cost))
        self.search_peak_bytes = None
        self.search_tasks.append((dict(weights), node, goal))
        self.routing_history.append(dict(time=self.time, agent_id=vehicle_id, start=node, goal=goal,
            algorithm=self.algorithm, repeated=reroute, success=isfinite(result.cost), accepted=False,
            cost_s=result.cost, expanded_nodes=result.expanded, elapsed_ns=result.elapsed_ns,
            path=' '.join(result.path)))
        return result

    def measure_memory(self):
        if self.search_peak_bytes is None:
            # Отдельные повторы тех же задач не попадают в таймер и счётчики.
            unique = {(tuple(weights.items()), a, b) for weights, a, b in self.search_tasks}
            self.search_peak_bytes = max((memory_peak(self.network, dict(w), a, b, self.algorithm)
                                          for w, a, b in unique), default=0)
        return self.search_peak_bytes

    def incident(self, key, factor):
        if not isfinite(factor) or not 0 <= factor <= 1:
            raise ValueError('Коэффициент пропускной способности должен быть от 0 до 1')
        if self.scenario == 'free':
            raise ValueError('ДТП недоступно в контрольном сценарии свободных дорог')
        self.network.roads[key].factor = factor
        self.incident_history.append(dict(time=self.time, edge=key, factor=factor, source='manual'))
        self._update_weights()

    def _process_events(self):
        changed = False
        while self.event_index < len(self.events) and self.events[self.event_index]['time'] <= self.time+1e-9:
            event = self.events[self.event_index]
            self.network.roads[event['edge']].factor = event['factor']
            self.incident_history.append(dict(time=self.time, edge=event['edge'], factor=event['factor'], source='scheduled'))
            self.event_index += 1
            changed = True
        if changed:
            self._update_weights()

    def _headway(self, key):
        road = self.network.roads[key]
        capacity = road.capacity*road.factor-road.background
        return 3600*self.config.cars_per_agent/capacity if capacity > 0 else inf

    def _current_weights(self):
        if self.scenario == 'free':
            return {k: r.free_time for k, r in self.network.roads.items()}
        if self.queue_mode:
            queues = Counter(v.queued_edge for v in self.vehicles if v.edge is None)
            return {k: r.free_time + queues[k]*self._headway(k) if isfinite(self._headway(k)) else inf
                    for k, r in self.network.roads.items()}
        return self.network.weights({k: len(v)*self.agent_flow_scale for k, v in self.entries.items()})

    def _update_weights(self):
        for entries in self.entries.values():
            while entries and entries[0] <= self.time-self.config.flow_window+1e-9:
                entries.popleft()
        self.weights = self._current_weights()
        self.last_finite.update({k: w for k, w in self.weights.items() if isfinite(w)})
        for vehicle in self.vehicles:
            self._reroute(vehicle)

    def _reroute(self, vehicle):
        c = self.config
        if not self.adaptive or self.time-vehicle.last_change < c.minimum_change_interval-1e-9:
            return
        # ДТП и плановое обновление в один момент не дублируют поиск.
        if abs(self.time-vehicle.last_check) < 1e-9:
            return
        node = self.network.roads[vehicle.edge].end if vehicle.edge else vehicle.node
        if node == vehicle.goal:
            return
        route = vehicle.route
        blocked = any(not isfinite(self.weights[k]) for k in route)
        changed = not route or any(
            not isfinite(self.weights[k]) or not isfinite(vehicle.reference.get(k, inf)) or
            abs(self.weights[k]-vehicle.reference[k])/max(vehicle.reference[k], 1e-9) >= c.reroute_threshold-1e-12
            for k in route)
        if not (changed or blocked):
            return
        vehicle.last_check = self.time
        result = self.search(node, vehicle.goal, self.weights, True, vehicle.id)
        old_cost = sum(self.weights[k] for k in route) if route else inf
        if result.path and (blocked or result.cost <= (1-c.minimum_gain)*old_cost):
            if result.path != vehicle.route:
                self.changes += 1
                vehicle.last_change = self.time
                vehicle.queued_edge = None
                vehicle.queue_since = inf
                self.routing_history[-1]['accepted'] = True
            vehicle.route = result.path
            vehicle.reference = self.weights.copy()

    def _queue(self, vehicle):
        key = vehicle.route[0] if vehicle.route else None
        if vehicle.queued_edge != key:
            vehicle.queued_edge = key
            vehicle.queue_since = self.time

    def _enter(self, vehicle):
        if not vehicle.route:
            return
        key = vehicle.route[0]
        if not isfinite(self.weights[key]) or self.network.roads[key].factor == 0:
            return
        if self.queue_mode and self.scenario != 'free':
            headway = self._headway(key)
            if not isfinite(headway) or self.time+1e-9 < self.next_entry[key]:
                return
            self.next_entry[key] = self.time+headway
        if self.network.roads[key].start != vehicle.node:
            raise RuntimeError('Разрыв маршрута')
        vehicle.edge = vehicle.route.pop(0)
        vehicle.progress = 0
        vehicle.travelled.append(key)
        vehicle.queued_edge, vehicle.queue_since = None, inf
        self.entries[key].append(self.time)

    def queues(self):
        counts = Counter(v.node for v in self.vehicles if v.edge is None and v.waiting and v.node != v.goal)
        return {node: counts[node] for node in self.network.nodes}

    def blocked(self, vehicle):
        return vehicle.edge is None and vehicle.node != vehicle.goal and (
            not vehicle.route or not isfinite(self.weights[vehicle.route[0]]))

    def step(self, dt=None):
        dt = self.config.step if dt is None else dt
        if not 0 < dt <= self.config.step+1e-9:
            raise ValueError('Шаг превышает настроенный шаг моделирования')
        if self.finished:
            return
        dt = min(dt, self.time_limit-self.time)
        self.time = round(self.time+dt, 10)
        self._process_events()
        if self.time+1e-9 >= self.next_update:
            self._update_weights()
            self.next_update += self.config.weight_period
        generation_end = self.generation_duration if self.generation_duration is not None else inf
        while self.time+1e-9 >= self.next_arrival and self.next_arrival < generation_end:
            self.generated += 1
            weights = self.weights if self.adaptive else {k: r.free_time for k, r in self.network.roads.items()}
            result = self.search(self.start, self.goal, weights, vehicle_id=self.generated)
            self.routing_history[-1]['accepted'] = bool(result.path)
            vehicle = Vehicle(self.generated, self.time, self.start, self.goal, result.path, weights.copy())
            vehicle.last_check = self.time
            self.vehicles.append(vehicle)
            self.next_arrival += self._arrival_interval()
        self.max_active = max(self.max_active, len(self.vehicles))
        stationary = [v for v in self.vehicles if v.edge is None]
        for vehicle in stationary:
            self._queue(vehicle)
        # FIFO по моменту постановки на выбранное ребро, не по возрасту агента.
        for vehicle in sorted(stationary, key=lambda v: (v.queue_since, v.id)):
            self._enter(vehicle)
            vehicle.waiting = vehicle.edge is None
            if vehicle.edge is None:
                vehicle.waiting_time += dt
        for node, count in self.queues().items():
            self.queue_max[node] = max(self.queue_max[node], count)
        finished = []
        for vehicle in self.vehicles:
            if vehicle.edge:
                key = vehicle.edge
                travel_time = (self.network.roads[key].free_time if self.queue_mode or self.scenario == 'free' else
                               self.weights[key] if isfinite(self.weights[key]) else self.last_finite[key])
                vehicle.progress += dt/travel_time
                if vehicle.progress >= 1-1e-12:
                    vehicle.node = self.network.roads[key].end
                    vehicle.edge = None
                    vehicle.progress = 0
                    if vehicle.node == vehicle.goal:
                        finished.append(vehicle)
        for vehicle in finished:
            self.completed.append(dict(id=vehicle.id, departure=vehicle.born, arrival=self.time,
                travel_time=self.time-vehicle.born, waiting_time_s=vehicle.waiting_time,
                route=' '.join(vehicle.travelled)))
        if finished:
            ids = {v.id for v in finished}
            self.vehicles = [v for v in self.vehicles if v.id not in ids]
        if self.time+1e-9 >= self.next_record:
            self._record()
            self.next_record += self.config.weight_period

    def _record(self):
        self.history.append(self.summary())
        counts = self.queues()
        for node in self.network.nodes:
            self.queue_history.append(dict(time=self.time, node=node, waiting_agents=counts[node],
                waiting_cars=counts[node]*self.config.cars_per_agent, max_waiting_agents=self.queue_max[node]))
        for k, road in self.network.roads.items():
            flow = road.background+len(self.entries[k])*self.agent_flow_scale
            capacity = road.capacity*road.factor
            self.edge_history.append(dict(time=self.time, edge=k, flow=flow, capacity=capacity,
                travel_time=self.weights[k], flow_cars_per_hour=flow, capacity_cars_per_hour=capacity,
                travel_time_s=self.weights[k], load_ratio=flow/capacity if capacity else inf))

    def run(self, duration, cancel=None):
        if not isfinite(duration) or duration < 0:
            raise ValueError('Длительность должна быть конечной и неотрицательной')
        target = min(self.time+duration, self.time_limit)
        while self.time < target-1e-8 and not self.finished:
            if cancel is not None and cancel.is_set():
                break
            self.step(min(self.config.step, target-self.time))
        return self.summary()

    def run_experiment(self, cancel=None):
        if not isfinite(self.time_limit):
            raise ValueError('Задайте период генерации или максимальную длительность')
        return self.run(max(0, self.time_limit-self.time), cancel)

    def unfinished_trips(self):
        return [dict(id=v.id, departure=v.born, elapsed_s=self.time-v.born,
            waiting_time_s=v.waiting_time, node=v.node, edge=v.edge, progress=v.progress,
            blocked=self.blocked(v), remaining_route=' '.join(v.route), route=' '.join(v.travelled)) for v in self.vehicles]

    def summary(self):
        trips = [v['travel_time'] for v in self.completed]
        times = [r['elapsed_ns']/1e6 for r in self.routing_history]
        expanded = [r['expanded_nodes'] for r in self.routing_history]
        waiting = sum(v.waiting_time for v in self.vehicles)+sum(v['waiting_time_s'] for v in self.completed)
        queues = self.queues()
        elapsed_agent_time = sum(trips)+sum(self.time-v.born for v in self.vehicles)
        return dict(time=self.time, generated=self.generated, active=len(self.vehicles), completed=len(self.completed),
            unfinished=len(self.vehicles), blocked=sum(self.blocked(v) for v in self.vehicles),
            completion_fraction=len(trips)/self.generated if self.generated else 0,
            mean_time=sum(trips)/len(trips) if trips else None,
            **sample_stats(trips, 'trip_time_s'), active_cars=len(self.vehicles)*self.config.cars_per_agent,
            max_active_agents=self.max_active, mean_active_agents=elapsed_agent_time/self.time if self.time else 0,
            output_cars_per_hour=len(trips)*self.config.cars_per_agent*3600/self.time if self.time else 0,
            waiting_agents=sum(queues.values()), max_queue_agents=max(self.queue_max.values()),
            total_waiting_s=waiting, mean_waiting_s=waiting/self.generated if self.generated else 0,
            **{f'queue_{n}_agents': q for n, q in queues.items()},
            **{f'max_queue_{n}_agents': q for n, q in self.queue_max.items()},
            reroutes=self.reroutes, changes=self.changes, searches=self.searches, initial_searches=self.initial_searches,
            failed_searches=self.failed_searches, expanded=self.expanded, search_ms=self.search_ns/1e6,
            **sample_stats(times, 'search_ms'), expanded_mean=sum(expanded)/len(expanded) if expanded else None,
            expanded_max=max(expanded) if expanded else None, search_peak_bytes=self.search_peak_bytes,
            generation_duration_s=min(self.time, self.generation_duration) if self.generation_duration is not None else self.time,
            observation_duration_s=max(0, self.time-self.generation_duration) if self.generation_duration is not None else 0)
