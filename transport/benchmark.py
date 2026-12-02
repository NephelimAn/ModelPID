"""Независимый парный benchmark на одинаковых снимках графа и весов."""
from math import isclose, inf
from .network import Network
from .routing import shortest_path
from .metrics import memory_peak


def benchmark_algorithms(repeats=30, warmup=5, seeds=(42,), cancel=None, progress=None):
    if repeats < 1 or warmup < 0:
        raise ValueError('Нужно хотя бы одно измерение и неотрицательный прогрев')
    # seed изменяет детерминированную нагрузку, граф и OD одинаковы для алгоритмов.
    import random
    tasks = []
    for seed in seeds:
        rng = random.Random(seed)
        for state in ('free', 'normal', 'closure', 'braess'):
            network = Network('free' if state == 'free' else 'braess' if state == 'braess' else 'normal')
            weights = ({k: r.free_time for k, r in network.roads.items()} if state == 'free' else
                       network.weights({k: rng.uniform(0, 2500) for k in network.roads}))
            if state == 'closure':
                weights['EF'] = inf
            for start in network.nodes:
                for goal in network.nodes:
                    if start != goal:
                        tasks.append((seed, state, network, weights, start, goal))
    rows = []
    for task_id, (seed, state, network, weights, start, goal) in enumerate(tasks):
        if cancel is not None and cancel.is_set():
            break
        for _ in range(warmup):
            for algorithm in ('dijkstra', 'astar'):
                shortest_path(network, weights, start, goal, algorithm)
        task_rows = []
        for repeat in range(repeats):
            # Чередование первого алгоритма уменьшает систематический эффект порядка.
            algorithms = ('dijkstra', 'astar') if repeat % 2 == 0 else ('astar', 'dijkstra')
            results = {}
            for algorithm in algorithms:
                result = shortest_path(network, weights, start, goal, algorithm)
                results[algorithm] = result
                task_rows.append(dict(task_id=task_id, seed=seed, state=state, start=start, goal=goal,
                    algorithm=algorithm, repeat=repeat, elapsed_ns=result.elapsed_ns,
                    expanded_nodes=result.expanded, cost_s=result.cost))
            if not isclose(results['dijkstra'].cost, results['astar'].cost, rel_tol=1e-10):
                raise AssertionError('Алгоритмы вернули разные стоимости пути')
        # Завершили все таймеры задачи перед включением tracemalloc.
        peaks = {a: memory_peak(network, weights, start, goal, a) for a in ('dijkstra', 'astar')}
        for row in task_rows:
            row['peak_bytes'] = peaks[row['algorithm']]
        rows.extend(task_rows)
        if progress:
            progress(task_id+1, len(tasks))
    return rows
