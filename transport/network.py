from dataclasses import dataclass
from math import hypot, inf
from .config import DEFAULT_CONFIG


@dataclass
class Road:
    start: str
    end: str
    street: str
    length: float
    speed: float
    lanes: int
    capacity: float
    free_time: float
    background: float = 0
    factor: float = 1
    alpha: float = DEFAULT_CONFIG.alpha
    beta: float = DEFAULT_CONFIG.beta

    @property
    def key(self):
        return self.start + self.end

    def cost(self, flow=0):
        if self.factor <= 0:
            return inf
        return self.free_time * (1 + self.alpha * ((self.background + flow) / (self.capacity * self.factor)) ** self.beta)


class Network:
    def __init__(self, scenario='normal', reconstructed=False, config=DEFAULT_CONFIG):
        if scenario not in ('normal', 'braess', 'free'):
            raise ValueError('Неизвестный сценарий фона')
        self.nodes = dict(A=(-164, 810), B=(228, 885), C=(395, 915),
                          D=(-75, 415), E=(0, 0), F=(557, 93),
                          G=(510, 328), H=(265, 693))
        self.roads = {}
        specs = [
            ('AB', 'Кантемировская ул.', 400, 60, 3, 2700, 24.0, True),
            ('BC', 'Кантемировская ул.', 170, 60, 3, 2700, 10.2, True),
            ('AD', 'Лесной пр.', 405, 60, 2, 1800, 24.3, True),
            ('DE', 'Лесной пр.', 437, 60, 2, 1800, 26.2, True),
            ('EF', 'Литовская ул.', 566, 60, 2, 1400, 34.0, True),
            ('CG', 'ул. Грибалёвой', 599, 60, 2, 1400, 35.9, True),
            ('GF', 'ул. Грибалёвой', 240, 60, 2, 1400, 14.4, True),
            ('DH', 'ул. Александра Матросова', 441, 40, 2, 1400, 39.7, False),
            ('HB', 'ул. Харченко', 196, 60, 2, 1400, 11.8, False),
            ('GD', 'Диагональная ул.', 600, 40, 1, 600, 54.0, False),
            ('EG', 'Новолитовская ул.', 617, 60, 1, 600, 37.0, False),
        ]
        for key, street, length, speed, lanes, capacity, time, reverse in specs:
            for k in ([key, key[::-1]] if reverse else [key]):
                self.roads[k] = Road(*k, street, length, speed, lanes, capacity, time,
                                     alpha=config.alpha, beta=config.beta)
        if scenario == 'braess':
            self.roads['DA'].background = 900
            self.roads['FG'].background = 600
        elif scenario != 'free':
            for road in self.roads.values():
                road.background = (1800 if road.key in ('AB', 'BA', 'BC', 'CB') else
                                   1200 if road.key in ('AD', 'DA', 'DE', 'ED') else
                                   900 if road.key in ('EF', 'FE', 'CG', 'GC', 'GF', 'FG') else 0)
        if reconstructed:
            self.roads['GD'].capacity = 1400
            self.roads['GD'].free_time = 36
            self.roads['GD'].speed = 60
            self.roads['GD'].lanes = 2
        self.outgoing = {n: [r.key for r in self.roads.values() if r.start == n] for n in self.nodes}
        # Rounded tabular t0 values can be a little below Euclidean distance / vmax.
        # This scale guarantees a consistent, admissible heuristic on this dataset.
        self.heuristic_scale = min(r.free_time / self.distance(r.start, r.end) for r in self.roads.values())

    def distance(self, a, b):
        x, y = self.nodes[a]
        u, v = self.nodes[b]
        return hypot(x-u, y-v)

    def weights(self, flows=None):
        flows = flows or {}
        return {k: r.cost(flows.get(k, 0)) for k, r in self.roads.items()}
