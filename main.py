"""Запуск: python main.py; справка: python main.py --help."""
import argparse
import json
import math


def main():
    parser = argparse.ArgumentParser(description='Модель транспортной сети')
    parser.add_argument('--headless', action='store_true', help='Моделирование без окна')
    parser.add_argument('--experiments', action='store_true', help='Серия сравнения алгоритмов и режимов')
    parser.add_argument('--braess', action='store_true', help='Равновесие до и после реконструкции')
    parser.add_argument('--duration', type=float, default=600)
    parser.add_argument('--demand', type=float, default=1500)
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--algorithm', choices=['dijkstra', 'astar'], default='astar')
    parser.add_argument('--static', action='store_true')
    parser.add_argument('--output', default='results')
    args = parser.parse_args()
    if not math.isfinite(args.duration) or args.duration <= 0 or not math.isfinite(args.demand) or not 0 <= args.demand <= 100000:
        parser.error('Нужны положительная длительность и поток от 0 до 100000')
    if args.braess:
        if args.demand == 0:
            parser.error('Для равновесия нужен положительный поток')
        from transport.equilibrium import braess_comparison
        from transport.experiments import write_csv
        from pathlib import Path
        results = braess_comparison(args.demand)
        rows = [dict(state=state, mean_time=r['mean_time'], cars=r['cars'], gap=r['gap'], converged=r['converged'])
                for state, r in zip(['before', 'after'], results)]
        write_csv(Path(args.output)/'braess.csv', rows)
        for state, result in zip(['before', 'after'], results):
            write_csv(Path(args.output)/f'braess_{state}_roads.csv',
                      [dict(edge=k, flow=v, travel_time=result['weights'][k]) for k, v in result['flows'].items()])
            write_csv(Path(args.output)/f'braess_{state}_iterations.csv', result['history'])
        print(json.dumps(rows, indent=2))
    elif args.experiments:
        from transport.experiments import run_experiments
        print(json.dumps(run_experiments(args.output, args.duration, args.demand), indent=2))
    elif args.headless:
        from transport.simulation import Simulation
        from transport.experiments import export_simulation
        sim = Simulation(args.algorithm, not args.static, args.demand, args.seed)
        print(json.dumps(sim.run(args.duration), indent=2))
        export_simulation(sim, args.output)
    else:
        from transport.gui import launch
        launch()


if __name__ == '__main__':
    main()
