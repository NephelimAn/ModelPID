"""Оконный интерфейс, воспроизводимые опыты, benchmark и графики."""
import argparse
import json
import math
from pathlib import Path
import signal
from threading import Eventп

from transport.experiments import (run_experiments, export_simulation, export_braess,
                                   export_benchmark, scenario_events, SCENARIOS, DEFAULT_DEMANDS)


def main():
    parser = argparse.ArgumentParser(description='Модель транспортной сети')
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--headless', action='store_true', help='Один агентный опыт без окна')
    action.add_argument('--experiments', action='store_true', help='Серия опытов')
    action.add_argument('--braess', action='store_true', help='Стационарное равновесие до/после')
    action.add_argument('--benchmark', action='store_true', help='Независимые парные измерения поиска')
    action.add_argument('--plots', action='store_true', help='Графики из существующих CSV в --output')
    parser.add_argument('--duration', type=float, default=600, help='Период генерации, с (совместимый параметр)')
    parser.add_argument('--generation-duration', type=float, help='Период генерации, с; переопределяет --duration')
    parser.add_argument('--observation-duration', type=float, default=600, help='Наблюдение после генерации, с')
    parser.add_argument('--max-duration', type=float, help='Жёсткий предел общей длительности, с')
    parser.add_argument('--demand', type=float, default=1500, help='Входной поток, авт./ч')
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--seeds', help='Явные зерна через запятую')
    parser.add_argument('--repetitions', type=int, default=3, help='Число зерен seed, seed+1, …')
    parser.add_argument('--algorithm', choices=['dijkstra', 'astar'], default='astar')
    parser.add_argument('--algorithms', nargs='+', choices=['dijkstra', 'astar'], default=['dijkstra', 'astar'])
    parser.add_argument('--static', action='store_true')
    parser.add_argument('--modes', nargs='+', choices=['static', 'adaptive'], default=['static', 'adaptive'])
    parser.add_argument('--scenario', choices=SCENARIOS, default='dynamic')
    parser.add_argument('--scenarios', nargs='+', choices=SCENARIOS, default=list(SCENARIOS))
    parser.add_argument('--extended', action='store_true', help='Исследовать интенсивности 300…3000 авт./ч')
    parser.add_argument('--demands', help='Интенсивности серии через запятую, авт./ч')
    parser.add_argument('--accident-time', type=float, help='Момент ДТП, с; по умолчанию треть генерации')
    parser.add_argument('--restore-time', type=float, help='Момент восстановления, с')
    parser.add_argument('--incident-edge', default='EF')
    parser.add_argument('--start', help='Начальный узел (Браесс: F)')
    parser.add_argument('--goal', help='Конечный узел (Браесс: A)')
    parser.add_argument('--queue-mode', action='store_true', help='Экспериментальный FIFO без BPR')
    parser.add_argument('--benchmark-repeats', type=int, default=30)
    parser.add_argument('--skip-plots', action='store_true')
    parser.add_argument('--output', default='results')
    args = parser.parse_args()
    generation = args.duration if args.generation_duration is None else args.generation_duration
    try:
        seeds = tuple(int(v.strip()) for v in args.seeds.split(',')) if args.seeds else tuple(range(args.seed, args.seed+args.repetitions))
        demands = tuple(float(v.strip()) for v in args.demands.split(',')) if args.demands else DEFAULT_DEMANDS if args.extended else (args.demand,)
        if not math.isfinite(generation) or generation <= 0 or not math.isfinite(args.demand) or args.demand < 0:
            raise ValueError('Нужны положительный период генерации и неотрицательный поток')
        if args.repetitions < 1 or args.benchmark_repeats < 1:
            raise ValueError('Число повторений должно быть положительным')
        cancel = Event()
        if not any((args.headless, args.experiments, args.braess, args.benchmark, args.plots)):
            from transport.gui import launch
            launch()
            return
        signal.signal(signal.SIGINT, lambda *_: cancel.set())
        directory = Path(args.output)
        if args.plots:
            from transport.plots import plot_results
            print(f'Plots: {len(plot_results(directory))}')
        elif args.braess:
            results = export_braess(directory, args.demand)
            if not args.skip_plots:
                from transport.plots import plot_results
                plot_results(directory)
            print(json.dumps([{k: r[k] for k in ('mean_time', 'cars', 'gap', 'converged')} for r in results], indent=2))
        elif args.benchmark:
            from transport.benchmark import benchmark_algorithms
            rows = benchmark_algorithms(args.benchmark_repeats, seeds=seeds, cancel=cancel)
            export_benchmark(directory, rows, dict(seeds=seeds, repeats=args.benchmark_repeats, warmup=5,
                                                  cancelled=cancel.is_set()))
            if not args.skip_plots and not cancel.is_set():
                from transport.plots import plot_results
                plot_results(directory)
            print(f'Measurements: {len(rows)}')
        elif args.experiments:
            rows = run_experiments(directory, generation, args.demand, seeds, algorithms=args.algorithms,
                modes=tuple(m == 'adaptive' for m in args.modes), scenarios=args.scenarios, demands=demands,
                observation=args.observation_duration, max_duration=args.max_duration, accident_time=args.accident_time,
                restore_time=args.restore_time, queue_mode=args.queue_mode, start=args.start, goal=args.goal,
                incident_edge=args.incident_edge, benchmark_repeats=args.benchmark_repeats,
                plots=not args.skip_plots, cancel=cancel)
            print(f"{'Cancelled' if cancel.is_set() else 'Completed'} experiments: {len(rows)}; {directory}")
        else:
            from transport.simulation import Simulation
            braess = args.scenario.startswith('braess')
            sim = Simulation(args.algorithm, not args.static, args.demand, args.seed,
                scenario='braess' if braess else 'free' if args.scenario == 'free' else 'normal',
                reconstructed=args.scenario == 'braess_after', start='F' if braess else args.start,
                goal='A' if braess else args.goal, queue_mode=args.queue_mode,
                generation_duration=generation, observation_duration=args.observation_duration,
                max_duration=args.max_duration, events=scenario_events(args.scenario,
                    generation/3 if args.accident_time is None else args.accident_time, args.restore_time, args.incident_edge))
            sim.run_experiment(cancel)
            export_simulation(sim, directory)
            if not args.skip_plots and not cancel.is_set():
                from transport.plots import plot_results
                plot_results(directory)
            print(json.dumps(sim.summary(), indent=2))
    except (ValueError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
