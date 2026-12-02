"""Самостоятельные реализации Дейкстры и A* с одной очередью приоритетов."""
from dataclasses import dataclass
from heapq import heappop, heappush
from math import inf, isfinite
from time import perf_counter_ns


@dataclass
class SearchResult:
    path: list[str]
    cost: float
    expanded: int
    elapsed_ns: int


def shortest_path(network, weights, start, goal, algorithm='astar'):
    if algorithm not in ('astar', 'dijkstra'):
        raise ValueError('Неизвестный алгоритм')
    if start not in network.nodes or goal not in network.nodes:
        raise ValueError('Неизвестный узел')
    if any(w < 0 for w in weights.values()):
        raise ValueError('Вес дороги не может быть отрицательным')
    began = perf_counter_ns()
    def h(n):
        return network.distance(n, goal) * network.heuristic_scale if algorithm == 'astar' else 0
    queue = [(h(start), 0.0, start)]
    distances, previous, closed = {start: 0.0}, {}, set()
    while queue:
        _, distance, node = heappop(queue)
        if node in closed or distance != distances[node]:
            continue
        closed.add(node)
        if node == goal:
            path = []
            while node != start:
                key = previous[node]
                path.append(key)
                node = network.roads[key].start
            return SearchResult(path[::-1], distance, len(closed), perf_counter_ns()-began)
        for key in network.outgoing[node]:
            cost = weights[key]
            if not isfinite(cost):
                continue
            end = network.roads[key].end
            candidate = distance + cost
            if candidate < distances.get(end, inf):
                distances[end], previous[end] = candidate, key
                heappush(queue, (candidate + h(end), candidate, end))
    return SearchResult([], inf, len(closed), perf_counter_ns()-began)
