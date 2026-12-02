"""Централизованные параметры математической модели (секунды, авт./ч)."""
from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class ModelConfig:
    alpha: float = .15
    beta: float = 4
    cars_per_agent: int = 10
    flow_window: float = 60
    weight_period: float = 5
    reroute_threshold: float = .2
    minimum_gain: float = .05
    minimum_change_interval: float = 30
    step: float = .1

    def __post_init__(self):
        positive = (self.beta, self.cars_per_agent, self.flow_window, self.weight_period, self.step)
        if any(not isfinite(x) or x <= 0 for x in positive) or self.step > self.weight_period:
            raise ValueError('Некорректные периоды или масштаб агентов')
        if not isfinite(self.alpha) or self.alpha < 0 or not 0 <= self.minimum_gain < 1:
            raise ValueError('Некорректные параметры стоимости')
        if not isfinite(self.reroute_threshold) or self.reroute_threshold < 0 or not isfinite(self.minimum_change_interval) or self.minimum_change_interval < 0:
            raise ValueError('Некорректные параметры маршрутизации')


DEFAULT_CONFIG = ModelConfig()
