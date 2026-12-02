"""Воспроизводимые серии, агрегирование и экспорт вычисленных данных."""
import csv
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean, median, stdev
from .simulation import Simulation
from .equilibrium import braess_comparison
from .benchmark import benchmark_algorithms
from .metrics import sample_stats

SCENARIOS = ('free', 'dynamic', 'accident', 'closure', 'braess_before', 'braess_after')
DEFAULT_DEMANDS = tuple(range(300, 3001, 300))


def finish_export(directory, files, extend=False):
    """Удаляет устаревшие файлы только из собственного проверенного манифеста."""
    root = Path(directory).resolve()
    manifest = root/'artifact_manifest.json'
    previous = json.loads(manifest.read_text(encoding='utf-8')) if manifest.exists() else []
    owned = set(files) | (set(previous) if extend else set())
    for relative in set(previous)-owned:
        path = (root/relative).resolve()
        if root in path.parents and path.is_file():
            path.unlink()
            parent = path.parent
            while parent != root and not any(parent.iterdir()):
                parent.rmdir()
                parent = parent.parent
    write_json(manifest, sorted(owned))


def export_units(directory):
    write_csv(Path(directory)/'units.csv', [dict(column=k, unit=v) for k, v in {
        'time, departure, arrival, travel_time, mean_time': 'seconds',
        'generated, active, completed, unfinished, blocked, waiting_agents': 'agents',
        'flow, capacity, output_cars_per_hour': 'cars/hour',
        'active_cars, cars': 'cars', 'search_ms, search_ms_*': 'milliseconds',
        'elapsed_ns': 'nanoseconds', 'search_peak_bytes, peak_bytes': 'bytes',
        '*_s': 'seconds', '*_agents': 'agents', '*_cars_per_hour': 'cars/hour',
        'load_ratio, gap, completion_fraction': 'dimensionless',
        'expanded, expanded_nodes, expanded_mean, expanded_max': 'nodes',
        'searches, initial_searches, failed_searches, reroutes, changes': 'calls or accepted route changes',
    }.items()])


def export_benchmark(directory, rows, parameters=None):
    directory = Path(directory)
    write_csv(directory/'algorithm_benchmark.csv', rows)
    write_csv(directory/'algorithm_benchmark_summary.csv', benchmark_summary(rows))
    export_units(directory)
    write_json(directory/'config.json', dict(kind='algorithm_benchmark', **(parameters or {})))
    finish_export(directory, ['algorithm_benchmark.csv', 'algorithm_benchmark_summary.csv', 'config.json', 'units.csv'])


def benchmark_summary(rows):
    output = []
    for algorithm in ('dijkstra', 'astar'):
        samples = [r for r in rows if r['algorithm'] == algorithm]
        if not samples:
            continue
        times = [r['elapsed_ns'] for r in samples]
        expanded = [r['expanded_nodes'] for r in samples]
        output.append(dict(algorithm=algorithm, searches=len(samples), total_ns=sum(times),
            **sample_stats(times, 'elapsed_ns'), expanded_total=sum(expanded),
            expanded_mean=mean(expanded), expanded_max=max(expanded),
            peak_bytes=max(r['peak_bytes'] for r in samples)))
    return output


def write_csv(path, rows, fieldnames=None):
    rows = list(rows)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = fieldnames or list(dict.fromkeys(k for row in rows for k in row)) or ['no_data']
    # Открытие с w обязательно и при пустом наборе: старые поездки не сохраняются.
    with path.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def export_simulation(sim, directory):
    directory = Path(directory)
    sim.measure_memory()
    sim._record()  # Фиксируем конечный отсчёт, включая дороги и очереди между периодами.
    # Один конечный отсчёт на момент времени, также при повторном экспорте.
    def unique(rows, keys):
        return list({tuple(row[k] for k in keys): row for row in rows}.values())
    write_csv(directory/'statistics.csv', unique(sim.history, ['time']))
    write_csv(directory/'roads.csv', unique(sim.edge_history, ['time', 'edge']))
    write_csv(directory/'trips.csv', sim.completed,
              ['id', 'departure', 'arrival', 'travel_time', 'waiting_time_s', 'route'])
    write_csv(directory/'unfinished_trips.csv', sim.unfinished_trips(),
              ['id', 'departure', 'elapsed_s', 'waiting_time_s', 'node', 'edge', 'progress', 'blocked', 'remaining_route', 'route'])
    write_csv(directory/'routing.csv', sim.routing_history,
              ['time', 'agent_id', 'start', 'goal', 'algorithm', 'repeated', 'success', 'accepted', 'cost_s', 'expanded_nodes', 'elapsed_ns', 'path'])
    write_csv(directory/'queues.csv', unique(sim.queue_history, ['time', 'node']))
    write_json(directory/'config.json', dict(**sim.parameters(), units={
        'time': 's', 'travel_time': 's', 'mean_time': 's', 'active': 'agents', 'completed': 'agents',
        'generated': 'agents', 'flow': 'cars/hour', 'capacity': 'cars/hour',
        'elapsed_ns': 'ns', 'peak_bytes': 'bytes', 'queues': 'agents', 'load_ratio': 'dimensionless'}))
    export_units(directory)
    finish_export(directory, ['statistics.csv', 'roads.csv', 'trips.csv', 'unfinished_trips.csv',
                             'routing.csv', 'queues.csv', 'config.json', 'units.csv'])


def export_braess(directory, demand=1500, standalone=True):
    directory = Path(directory)
    results = braess_comparison(demand)
    rows, iterations = [], []
    for state, result in zip(('before', 'after'), results):
        rows.append(dict(state=state, demand_cars_per_hour=demand, mean_time=result['mean_time'],
                         cars=result['cars'], gap=result['gap'], converged=result['converged']))
        from .network import Network
        network = Network('braess', state == 'after')
        write_csv(directory/f'braess_{state}_roads.csv', [dict(edge=k, flow=v,
            flow_cars_per_hour=v, background_cars_per_hour=network.roads[k].background,
            travel_time_s=result['weights'][k]) for k, v in result['flows'].items()])
        write_csv(directory/f'braess_{state}_iterations.csv', result['history'])
        iterations.extend(dict(state=state, **r) for r in result['history'])
    write_csv(directory/'braess.csv', rows)
    write_csv(directory/'braess_iterations.csv', iterations)
    paths = [('FE', 'ED', 'DA'), ('FG', 'GC', 'CB', 'BA'), ('FG', 'GD', 'DA')]
    write_csv(directory/'braess_routes.csv', [dict(state=state, route=' '.join(path),
              flow_cars_per_hour=result['flows'][path[0] if path[0] == 'FE' else path[1]],
              travel_time_s=sum(result['weights'][k] for k in path))
              for state, result in zip(('before', 'after'), results) for path in paths])
    if standalone:
        export_units(directory)
        write_json(directory/'config.json', dict(kind='stationary_braess', demand_cars_per_hour=demand,
                   start='F', goal='A', background_cars_per_hour={'DA': 900, 'FG': 600}))
        finish_export(directory, ['braess.csv', 'braess_before_roads.csv', 'braess_after_roads.csv',
            'braess_before_iterations.csv', 'braess_after_iterations.csv', 'braess_routes.csv',
            'braess_iterations.csv', 'config.json', 'units.csv'])
    return results


def aggregate(rows):
    groups = defaultdict(list)
    keys = ['scenario', 'demand_cars_per_hour', 'algorithm', 'adaptive', 'queue_mode']
    for row in rows:
        if row.get('cancelled'):
            continue
        groups[tuple(row[k] for k in keys)].append(row)
    output = []
    for group, samples in groups.items():
        result = dict(zip(keys, group), repetitions=len(samples))
        metrics = list(dict.fromkeys(k for sample in samples for k, v in sample.items()
            if isinstance(v, (int, float)) and not isinstance(v, bool) and k not in keys+['seed']))
        for metric in metrics:
            values = [s[metric] for s in samples if s.get(metric) is not None]
            for name, value in [('mean', mean(values) if values else None),
                                ('std', stdev(values) if len(values) > 1 else 0 if values else None),
                                ('median', median(values) if values else None),
                                ('min', min(values) if values else None), ('max', max(values) if values else None)]:
                result[f'{metric}_{name}'] = value
        output.append(result)
    return output


def scenario_events(scenario, accident_time, restore_time, edge='EF'):
    if scenario not in ('accident', 'closure'):
        return []
    events = [dict(time=accident_time, edge=edge, factor=.5 if scenario == 'accident' else 0)]
    if restore_time is not None:
        if restore_time <= accident_time:
            raise ValueError('Восстановление должно происходить после ДТП')
        events.append(dict(time=restore_time, edge=edge, factor=1))
    return events


def run_experiments(directory='results', duration=600, demand=1500, seeds=(42, 43, 44), *,
                    algorithms=('dijkstra', 'astar'), modes=(False, True), scenarios=SCENARIOS,
                    demands=None, observation=600, max_duration=None, accident_time=None,
                    restore_time=None, queue_mode=False, start=None, goal=None, incident_edge='EF',
                    benchmark_repeats=10, plots=True, cancel=None, progress=None):
    directory = Path(directory)
    scenarios = tuple(scenarios)
    if any(s not in SCENARIOS for s in scenarios):
        raise ValueError('Неизвестный сценарий серии')
    demands = tuple(demands if demands is not None else (demand,))
    seeds, algorithms, modes, scenarios = tuple(seeds), tuple(algorithms), tuple(modes), tuple(scenarios)
    if not all((seeds, algorithms, modes, scenarios, demands)):
        raise ValueError('Наборы параметров не должны быть пустыми')
    import math
    if not math.isfinite(duration) or duration <= 0 or not math.isfinite(observation) or observation < 0:
        raise ValueError('Некорректная длительность')
    if any(not math.isfinite(d) or d <= 0 for d in demands):
        raise ValueError('Для серии нужны положительные потоки')
    accident_time = duration/3 if accident_time is None else accident_time
    tasks = [(seed, algorithm, adaptive, scenario, intensity) for seed in seeds for algorithm in algorithms
             for adaptive in modes for scenario in scenarios for intensity in demands]
    # Манифест содержит только созданные программой файлы. Чужие файлы не удаляются.
    owned = []
    rows = []
    for index, (seed, algorithm, adaptive, scenario, intensity) in enumerate(tasks):
        if cancel is not None and cancel.is_set():
            break
        is_braess = scenario.startswith('braess')
        sim = Simulation(algorithm, adaptive, intensity, seed,
            scenario='braess' if is_braess else 'free' if scenario == 'free' else 'normal',
            reconstructed=scenario == 'braess_after', queue_mode=queue_mode,
            start='F' if is_braess else start, goal='A' if is_braess else goal,
            generation_duration=duration, observation_duration=observation, max_duration=max_duration,
            events=scenario_events(scenario, accident_time, restore_time, incident_edge))
        sim.run_experiment(cancel)
        cancelled = cancel is not None and cancel.is_set() and not sim.finished
        name = f'{index:04d}_{seed}_{algorithm}_{adaptive}_{scenario}_{intensity:g}'
        run_directory = directory/name
        export_simulation(sim, run_directory)
        owned.extend(str(p.relative_to(directory)) for p in run_directory.iterdir() if p.is_file())
        row = dict(seed=seed, algorithm=algorithm, adaptive=adaptive, scenario=scenario,
                   demand_cars_per_hour=intensity, queue_mode=queue_mode, run_directory=name,
                   cancelled=cancelled, **sim.summary())
        rows.append(row)
        if progress:
            progress(index+1, len(tasks))
        if cancelled:
            break
    write_csv(directory/'comparison.csv', rows)
    write_csv(directory/'aggregated_comparison.csv', aggregate(rows))
    metadata = dict(algorithms=algorithms, modes=modes, scenarios=scenarios,
        demands_cars_per_hour=demands, seeds=seeds, generation_duration_s=duration,
        observation_duration_s=observation, max_duration_s=max_duration, accident_time_s=accident_time,
        restore_time_s=restore_time, incident_edge=incident_edge, start=start, goal=goal,
        queue_mode=queue_mode, benchmark_repeats=benchmark_repeats, benchmark_warmup=5,
        cancelled=bool(cancel is not None and cancel.is_set()))
    write_json(directory/'config.json', metadata)
    # Контрольный стационарный опыт отделён от агентной серии; интенсивность берём из настроек.
    if cancel is None or not cancel.is_set():
        export_braess(directory, demand, standalone=False)
        benchmark = benchmark_algorithms(benchmark_repeats, seeds=seeds[:1], cancel=cancel)
    else:
        benchmark = []
        for file in ('braess.csv', 'braess_before_roads.csv', 'braess_after_roads.csv',
                     'braess_before_iterations.csv', 'braess_after_iterations.csv',
                     'braess_iterations.csv', 'braess_routes.csv'):
            write_csv(directory/file, [])
    write_csv(directory/'algorithm_benchmark.csv', benchmark)
    write_csv(directory/'algorithm_benchmark_summary.csv', benchmark_summary(benchmark))
    export_units(directory)
    owned.extend(['comparison.csv', 'aggregated_comparison.csv', 'config.json', 'units.csv',
        'algorithm_benchmark.csv', 'algorithm_benchmark_summary.csv', 'braess.csv', 'braess_before_roads.csv', 'braess_after_roads.csv',
        'braess_before_iterations.csv', 'braess_after_iterations.csv', 'braess_iterations.csv', 'braess_routes.csv'])
    finish_export(directory, owned)
    if plots and (cancel is None or not cancel.is_set()):
        from .plots import plot_results
        plot_results(directory)
    metadata['cancelled'] = bool(cancel is not None and cancel.is_set())
    metadata['completed_runs'] = sum(not r['cancelled'] for r in rows)
    metadata['requested_runs'] = len(tasks)
    write_json(directory/'config.json', metadata)
    return rows
