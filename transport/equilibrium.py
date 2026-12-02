"""Равновесие Уордропа методом Франка — Вулфа; фон задан извне."""
from .network import Network
from .routing import shortest_path
from math import isfinite


def equilibrium(network, demand=1500, start='F', goal='A', tolerance=1e-7, max_iterations=10000):
    if not isfinite(demand) or demand <= 0 or start == goal or max_iterations < 1 or not 0 < tolerance < 1:
        raise ValueError('Нужны положительный поток и разные узлы')
    initial = shortest_path(network, {k: r.free_time for k, r in network.roads.items()}, start, goal)
    if not initial.path:
        raise ValueError('Нет маршрута')
    flow = {k: demand if k in initial.path else 0.0 for k in network.roads}
    history = []
    for iteration in range(max_iterations):
        weights = network.weights(flow)
        best = shortest_path(network, weights, start, goal)
        total = sum(flow[k] * weights[k] for k in flow)
        gap = max(0, (total - demand * best.cost) / total)
        history.append(dict(iteration=iteration, gap=gap, mean_time=total/demand))
        if gap <= tolerance:
            break
        direction = {k: (demand if k in best.path else 0) - flow[k] for k in flow}
        def derivative(step):
            return sum(direction[k] * network.roads[k].cost(flow[k] + step * direction[k]) for k in flow)
        low, high = 0., 1.
        if derivative(1) <= 0:
            low = high = 1.
        else:
            for _ in range(60):
                middle = (low+high)/2
                if derivative(middle) < 0:
                    low = middle
                else:
                    high = middle
        step = (low+high)/2
        flow = {k: max(0., flow[k] + step * direction[k]) for k in flow}
    weights = network.weights(flow)
    best = shortest_path(network, weights, start, goal)
    total = sum(flow[k]*weights[k] for k in flow)
    gap = max(0, (total-demand*best.cost)/total)
    # При исчерпании лимита поток уже изменён последним шагом. История и
    # признак сходимости должны описывать именно возвращаемое состояние.
    if history[-1]['mean_time'] != total/demand:
        history.append(dict(iteration=len(history), gap=gap, mean_time=total/demand))
    return dict(mean_time=sum(flow[k]*weights[k] for k in flow)/demand,
                cars=sum((flow[k]+r.background)*weights[k]/3600 for k, r in network.roads.items()),
                flows=flow, weights=weights, gap=gap, converged=gap <= tolerance, history=history)


def braess_comparison(demand=1500):
    return [equilibrium(Network('braess', reconstructed=after), demand) for after in (False, True)]
