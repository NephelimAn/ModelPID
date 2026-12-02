from collections import deque
from dataclasses import dataclass
from math import inf, isfinite
import random

from .network import Network
from .routing import shortest_path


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


class Simulation:
    """Один агент = 10 автомобилей. Входной поток — в реальных авт./ч.

    Веса BPR обновляются каждые 5 с по въездам за предшествующие 60 с.
    Перекрытие запрещает новые въезды; уже въехавший агент завершает участок
    по последнему конечному весу. Изменение маршрута происходит у перекрёстка.
    """
    def __init__(self, algorithm='astar', adaptive=True, demand=1500, seed=42,
                 scenario='normal', reconstructed=False, start=None, goal=None):
        if not isfinite(demand) or demand < 0:
            raise ValueError('Поток не может быть отрицательным')
        self.network = Network(scenario, reconstructed)
        self.algorithm, self.adaptive, self.demand = algorithm, adaptive, demand
        self.start = start or ('F' if scenario == 'braess' else 'A')
        self.goal = goal or ('A' if scenario == 'braess' else 'F')
        if self.start == self.goal or self.start not in self.network.nodes or self.goal not in self.network.nodes:
            raise ValueError('Выберите разные существующие узлы')
        self.rng = random.Random(seed)
        self.time = 0.
        self.next_arrival = self._arrival_interval()
        self.next_update = 5.
        self.entries = {k: deque() for k in self.network.roads}
        self.weights = self.network.weights()
        self.last_finite = self.weights.copy()
        self.vehicles = []
        self.completed = []
        self.generated = self.reroutes = self.changes = self.searches = self.expanded = self.search_ns = 0
        self.history = []
        self.edge_history = []
        self._record()

    def _arrival_interval(self):
        return self.rng.expovariate(self.demand / 36000) if self.demand else inf

    def search(self, node, goal, weights, reroute=False):
        result = shortest_path(self.network, weights, node, goal, self.algorithm)
        self.searches += 1
        self.expanded += result.expanded
        self.search_ns += result.elapsed_ns
        self.reroutes += int(reroute)
        return result

    def incident(self, key, factor):
        if not 0 <= factor <= 1:
            raise ValueError('Коэффициент пропускной способности должен быть от 0 до 1')
        self.network.roads[key].factor = factor
        self._update_weights()

    def _update_weights(self):
        for entries in self.entries.values():
            while entries and entries[0] <= self.time - 60:
                entries.popleft()
        self.weights = self.network.weights({k: len(v)*600 for k, v in self.entries.items()})
        self.last_finite.update({k: w for k, w in self.weights.items() if isfinite(w)})

    def _reroute(self, vehicle):
        if not self.adaptive or self.time - vehicle.last_change < 30:
            return
        if self.time - vehicle.last_check < 5 - 1e-9:
            return
        route = vehicle.route
        blocked = any(not isfinite(self.weights[k]) for k in route)
        changed = not route or any(
            not isfinite(self.weights[k]) or
            abs(self.weights[k] - vehicle.reference.get(k, self.weights[k])) /
            max(vehicle.reference.get(k, self.weights[k]), 1e-9) >= .2 for k in route)
        if not (changed or blocked):
            return
        vehicle.last_check = self.time
        result = self.search(vehicle.node, vehicle.goal, self.weights, True)
        old_cost = sum(self.weights[k] for k in route) if route else inf
        if result.path and (blocked or result.cost <= .95 * old_cost):
            if result.path != vehicle.route:
                self.changes += 1
                vehicle.last_change = self.time
            vehicle.route = result.path
            vehicle.reference = self.weights.copy()

    def _enter(self, vehicle):
        self._reroute(vehicle)
        if not vehicle.route:
            return
        key = vehicle.route[0]
        if not isfinite(self.weights[key]):
            return
        vehicle.edge = vehicle.route.pop(0)
        vehicle.progress = 0
        self.entries[key].append(self.time)

    def step(self, dt=.1):
        if not 0 < dt <= .1 + 1e-9:
            raise ValueError('Шаг должен быть в диапазоне (0; 0,1] с')
        self.time = round(self.time + dt, 10)
        if self.time + 1e-9 >= self.next_update:
            self._update_weights()
            self.next_update += 5
        while self.time >= self.next_arrival:
            self.generated += 1
            weights = self.weights if self.adaptive else {k: r.free_time for k, r in self.network.roads.items()}
            result = self.search(self.start, self.goal, weights)
            self.vehicles.append(Vehicle(self.generated, self.time, self.start, self.goal,
                                         result.path, weights.copy()))
            self.next_arrival += self._arrival_interval()
        finished = []
        for vehicle in self.vehicles:
            if vehicle.edge is None:
                if vehicle.node == vehicle.goal:
                    finished.append(vehicle)
                    continue
                self._enter(vehicle)
            if vehicle.edge:
                key = vehicle.edge
                # Замедление на участке действует и на уже движущихся агентов.
                travel_time = self.weights[key] if isfinite(self.weights[key]) else self.last_finite[key]
                vehicle.progress += dt / travel_time
                if vehicle.progress >= 1:
                    vehicle.node = self.network.roads[key].end
                    vehicle.edge = None
                    vehicle.progress = 0
                    if vehicle.node == vehicle.goal:
                        finished.append(vehicle)
        for vehicle in finished:
            self.completed.append(dict(id=vehicle.id, departure=vehicle.born,
                                       arrival=self.time, travel_time=self.time-vehicle.born))
        if finished:
            ids = {v.id for v in finished}
            self.vehicles = [v for v in self.vehicles if v.id not in ids]
        if self.time + 1e-9 >= len(self.history)*5:
            self._record()

    def _record(self):
        self.history.append(self.summary())
        for k, road in self.network.roads.items():
            flow = road.background + len(self.entries[k])*600
            self.edge_history.append(dict(time=self.time, edge=k, flow=flow,
                                         capacity=road.capacity*road.factor, travel_time=self.weights[k]))

    def run(self, duration):
        if not isfinite(duration) or duration < 0:
            raise ValueError('Длительность должна быть конечной и неотрицательной')
        target = self.time + duration
        while self.time < target - 1e-8:
            self.step(min(.1, target-self.time))
        return self.summary()

    def summary(self):
        return dict(time=self.time, generated=self.generated, active=len(self.vehicles),
                    completed=len(self.completed),
                    mean_time=(sum(v['travel_time'] for v in self.completed)/len(self.completed) if self.completed else 0),
                    reroutes=self.reroutes, changes=self.changes, searches=self.searches,
                    expanded=self.expanded, search_ms=self.search_ns/1e6)
