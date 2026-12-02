import csv
from pathlib import Path
from .simulation import Simulation
from .equilibrium import braess_comparison


def write_csv(path, rows):
    rows = list(rows)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        return
    with path.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def export_simulation(sim, directory):
    directory = Path(directory)
    write_csv(directory/'statistics.csv', sim.history + [sim.summary()])
    write_csv(directory/'roads.csv', sim.edge_history)
    write_csv(directory/'trips.csv', sim.completed)


def run_experiments(directory='results', duration=600, demand=1500, seeds=(42, 43, 44)):
    rows = []
    for seed in seeds:
        for algorithm in ('dijkstra', 'astar'):
            for adaptive in (False, True):
                for event in ('none', 'accident', 'closure'):
                    sim = Simulation(algorithm, adaptive, demand, seed)
                    sim.run(duration/3)
                    if event != 'none':
                        sim.incident('EF', .5 if event == 'accident' else 0)
                    sim.run(duration-duration/3)
                    row = dict(seed=seed, algorithm=algorithm, adaptive=adaptive, event=event, **sim.summary())
                    rows.append(row)
                    export_simulation(sim, Path(directory)/f'{seed}_{algorithm}_{adaptive}_{event}')
    write_csv(Path(directory)/'comparison.csv', rows)
    before, after = braess_comparison(demand)
    write_csv(Path(directory)/'braess.csv', [dict(state=state, mean_time=r['mean_time'], cars=r['cars'],
              gap=r['gap'], converged=r['converged']) for state, r in [('before', before), ('after', after)]])
    return rows
