"""Графики для отчёта из CSV: PNG 300 dpi и векторный SVG, без GUI."""
import csv
import math
from collections import defaultdict
from pathlib import Path
from statistics import mean, median
from threading import Lock

PLOT_LOCK = Lock()
ALGORITHMS = {'astar': 'A*', 'dijkstra': 'Дейкстра'}
STATES = {'free': 'Свободные дороги', 'dynamic': 'Без ДТП', 'accident': 'ДТП', 'closure': 'Перекрытие',
          'braess_before': 'Браесс: до', 'braess_after': 'Браесс: после'}


def read_csv(path):
    path = Path(path)
    if not path.exists():
        return []
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def number(row, key):
    try:
        value = float(row[key])
        return value if math.isfinite(value) else math.nan
    except (ValueError, KeyError, TypeError):
        return math.nan


def average(values):
    values = [v for v in values if math.isfinite(v)]
    return mean(values) if values else math.nan


def plot_results(directory):
    # Figure/Agg не меняет текущий backend Tkinter и работает в потоке расчёта.
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    directory = Path(directory)
    output = directory/'plots'
    output.mkdir(parents=True, exist_ok=True)
    saved = []
    with PLOT_LOCK:
        def chart(name, title, xlabel, ylabel, draw):
            fig = Figure(figsize=(8, 4.8), facecolor='white', layout='constrained')
            FigureCanvasAgg(fig)
            ax = fig.subplots()
            draw(ax)
            ax.set(title=title, xlabel=xlabel, ylabel=ylabel)
            ax.spines[['top', 'right']].set_visible(False)
            ax.tick_params(labelsize=9)
            ax.grid(axis='y', alpha=.2)
            handles, labels = ax.get_legend_handles_labels()
            if handles:
                ax.legend(fontsize=8)
            if not ax.has_data():
                ax.text(.5, .5, 'Нет данных для этого графика', transform=ax.transAxes, ha='center')
            for suffix in ('png', 'svg'):
                path = output/f'{name}.{suffix}'
                fig.savefig(path, dpi=300, facecolor='white')
                saved.append(path)
            fig.clear()

        bench = read_csv(directory/'algorithm_benchmark.csv')
        def benchmark_bars(ax, key, reducer, scale=1):
            for algorithm in ('dijkstra', 'astar'):
                values = [number(r, key)*scale for r in bench if r.get('algorithm') == algorithm]
                if values:
                    ax.bar(ALGORITHMS[algorithm], reducer(values), width=.5, label=ALGORITHMS[algorithm])
        chart('01_search_mean', 'Среднее время поиска на одинаковом наборе задач', 'Алгоритм', 'Время, мкс',
              lambda ax: benchmark_bars(ax, 'elapsed_ns', mean, .001))
        chart('02_search_median', 'Медианное время поиска на одинаковом наборе задач', 'Алгоритм', 'Время, мкс',
              lambda ax: benchmark_bars(ax, 'elapsed_ns', median, .001))
        chart('03_expanded', 'Обработанные вершины за один поиск', 'Алгоритм', 'Вершины, шт.',
              lambda ax: benchmark_bars(ax, 'expanded_nodes', mean))
        chart('04_memory', 'Пиковая выделенная память поиска (отдельный замер)', 'Алгоритм', 'Память, байт',
              lambda ax: benchmark_bars(ax, 'peak_bytes', max))

        comparison = [r for r in read_csv(directory/'comparison.csv') if r.get('cancelled') != 'True']
        intensities = sorted({number(r, 'demand_cars_per_hour') for r in comparison})
        representative = min(intensities, key=lambda x: abs(x-1500)) if intensities else 1500
        selected = [r for r in comparison if number(r, 'demand_cars_per_hour') == representative]
        # Временные ряды для одной интенсивности, усреднены по повторам.
        def series_data(file, scenario=None, edge=None):
            data = []
            if not comparison:
                return [(None, read_csv(directory/file))]
            for run in selected:
                if scenario and run['scenario'] != scenario:
                    continue
                if run['algorithm'] != 'astar':
                    continue
                rows = read_csv(directory/run['run_directory']/file)
                if edge:
                    rows = [r for r in rows if r.get('edge') == edge]
                data.append((run, rows))
            return data

        def time_lines(ax, file, key, scenario=None, edge=None):
            groups = defaultdict(list)
            for run, rows in series_data(file, scenario, edge):
                label = ('Текущий опыт' if run is None else
                         f"{STATES[run['scenario']]} / {'адаптивная' if run['adaptive']=='True' else 'статическая'}")
                if rows:
                    groups[label].append(sorted(rows, key=lambda row: number(row, 'time')))
            for label, runs in groups.items():
                # После опустошения сети опыт заканчивается раньше других.
                # Сохраняем его конечное состояние, не исключаем из знаменателя.
                x = sorted({number(row, 'time') for rows in runs for row in rows})
                values = defaultdict(list)
                for rows in runs:
                    index = 0
                    for t in x:
                        while index+1 < len(rows) and number(rows[index+1], 'time') <= t:
                            index += 1
                        values[t].append(number(rows[index], key))
                ax.plot(x, [average(values[t]) for t in x], label=label)

        chart('05_trip_time', 'Среднее время завершённых поездок во времени', 'Модельное время, с', 'Время поездки, с',
              lambda ax: time_lines(ax, 'statistics.csv', 'mean_time', 'dynamic'))
        chart('06_cars', 'Представляемые агентами автомобили в сети', 'Модельное время, с', 'Автомобили, авт.',
              lambda ax: time_lines(ax, 'statistics.csv', 'active_cars', 'dynamic'))
        for name, title, key, unit in [
            ('07_edge_weight', 'Время проезда E → F при ДТП', 'travel_time_s', 'Время, с'),
            ('08_edge_flow', 'Интенсивность на E → F при ДТП', 'flow_cars_per_hour', 'Поток, авт./ч'),
            ('09_edge_load', 'Загрузка E → F при ДТП', 'load_ratio', 'Отношение Q/C, безразм.')]:
            chart(name, title, 'Модельное время, с', unit,
                  lambda ax, key=key: time_lines(ax, 'roads.csv', key, 'accident', 'EF'))

        def mode_bars(ax, key):
            for adaptive in ('False', 'True'):
                rows = [r for r in selected if r['adaptive']==adaptive and r['algorithm']=='astar'
                        and r['scenario'] in ('dynamic', 'accident', 'closure')]
                scenarios = [s for s in ('dynamic', 'accident', 'closure') if any(r['scenario']==s for r in rows)]
                if scenarios:
                    offset = -.18 if adaptive == 'False' else .18
                    ax.bar([i+offset for i in range(len(scenarios))],
                           [average([number(r, key) for r in rows if r['scenario']==s]) for s in scenarios],
                           width=.35, label='Статическая' if adaptive=='False' else 'Адаптивная')
                    ax.set_xticks(range(len(scenarios)), [STATES[s] for s in scenarios])
        for name, title, key, unit in [
            ('10_modes', 'Время поездки: сравнение режимов (A*)', 'mean_time', 'Среднее время, с'),
            ('11_reroutes', 'Повторные поиски маршрута (A*)', 'reroutes', 'Поиски, шт.'),
            ('12_changes', 'Принятые изменения маршрута (A*)', 'changes', 'Изменения, шт.'),
            ('16_completion', 'Доля завершённых поездок (A*)', 'completion_fraction', 'Доля, от 0 до 1')]:
            chart(name, f'{title}; q = {representative:g} авт./ч', 'Сценарий', unit,
                  lambda ax, key=key: mode_bars(ax, key))

        def queues(ax):
            rows = read_csv(directory/'queues.csv')
            for run in selected:
                rows += read_csv(directory/run['run_directory']/'queues.csv')
            if rows:
                nodes = sorted({r['node'] for r in rows})
                ax.bar(nodes, [max(number(r, 'max_waiting_agents') for r in rows if r['node']==n) for n in nodes])
        chart('13_queues', 'Максимальная очередь на перекрёстках', 'Узел', 'Ожидающие агенты, шт.', queues)

        def intensity_lines(ax, key):
            groups = defaultdict(lambda: defaultdict(list))
            for row in comparison:
                if row['scenario'] != 'dynamic':
                    continue
                label = f"{ALGORITHMS[row['algorithm']]} / {'адаптивная' if row['adaptive']=='True' else 'статическая'}"
                groups[label][number(row, 'demand_cars_per_hour')].append(number(row, key))
            for label, points in groups.items():
                x = sorted(points)
                ax.plot(x, [average(points[t]) for t in x], marker='o', label=label)
        chart('14_demand_time', 'Время поездки при различном входном потоке', 'Входной поток, авт./ч', 'Среднее время, с',
              lambda ax: intensity_lines(ax, 'mean_time'))
        chart('15_demand_output', 'Фактический выходной поток за весь опыт', 'Входной поток генерации, авт./ч', 'Выходной поток, авт./ч',
              lambda ax: intensity_lines(ax, 'output_cars_per_hour'))

        braess = read_csv(directory/'braess.csv')
        def braess_bars(ax, key):
            rows = [r for r in braess if r.get('state') in ('before', 'after')]
            if rows:
                ax.bar(['До' if r['state']=='before' else 'После' for r in rows], [number(r, key) for r in rows], width=.5)
        chart('17_braess_time', 'Равновесие Браесса: время поездки', 'Реконструкция G → D', 'Время, с', lambda ax: braess_bars(ax, 'mean_time'))
        chart('18_braess_cars', 'Равновесие Браесса: автомобили в сети', 'Реконструкция G → D', 'Среднее число автомобилей, авт.', lambda ax: braess_bars(ax, 'cars'))
        def braess_routes(ax):
            rows = read_csv(directory/'braess_routes.csv')
            routes = list(dict.fromkeys(r['route'] for r in rows))
            for state in ('before', 'after'):
                values = [r for r in rows if r['state']==state]
                if values:
                    ax.bar([i+(-.18 if state=='before' else .18) for i in range(len(routes))],
                           [number(next(r for r in values if r['route']==path), 'flow_cars_per_hour') for path in routes],
                           width=.35, label='До' if state=='before' else 'После')
                    ax.set_xticks(range(len(routes)), ['→'.join([p.split()[0][0]]+[k[1] for k in p.split()]) for p in routes])
        chart('19_braess_routes', 'Равновесные потоки по маршрутам F → A', 'Маршрут', 'Поток, авт./ч', braess_routes)
        def convergence(ax):
            rows = read_csv(directory/'braess_iterations.csv')
            for state in ('before', 'after'):
                values = [r for r in rows if r['state']==state]
                if values:
                    ax.semilogy([number(r, 'iteration') for r in values], [max(1e-16, number(r, 'gap')) for r in values],
                                label='До' if state=='before' else 'После')
        chart('20_convergence', 'Сходимость метода Франка — Вулфа', 'Итерация, шт.', 'Относительный разрыв, безразм.', convergence)
    from .experiments import finish_export
    finish_export(directory, [str(p.relative_to(directory)) for p in saved], extend=True)
    return saved
