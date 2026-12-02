import math
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from .simulation import Simulation
from .equilibrium import braess_comparison
from .experiments import export_simulation, run_experiments
from .experiments import scenario_events, export_braess, export_benchmark, DEFAULT_DEMANDS
from .benchmark import benchmark_algorithms


class Application:
    def __init__(self, root):
        self.root = root
        root.title('Транспортная сеть • Дейкстра и A*')
        root.geometry('1320x900')
        root.minsize(1000, 720)
        self.running = False
        self.messages = queue.Queue()
        self.worker_busy = False
        self.cancel = threading.Event()
        self.duration = tk.StringVar(value='1200')
        self.generation = tk.StringVar(value='600')
        self.observation = tk.StringVar(value='600')
        self.accident_time = tk.StringVar(value='200')
        self.restore_time = tk.StringVar(value='')
        self.seed = tk.StringVar(value='42')
        self.repetitions = tk.StringVar(value='3')
        self.intensities = tk.StringVar(value=','.join(map(str, DEFAULT_DEMANDS)))
        self.series_mode = tk.StringVar(value='Стандартная серия')
        self.series_algorithms = tk.StringVar(value='Оба алгоритма')
        self.series_routes = tk.StringVar(value='Оба режима')
        self.queue_mode = tk.BooleanVar(value=False)
        self.chart_kind = tk.StringVar(value='Среднее время поездки, с')
        self.progress = tk.DoubleVar(value=0)
        self.result_directory = None
        self.algorithm = tk.StringVar(value='A*')
        self.adaptive = tk.BooleanVar(value=True)
        self.demand = tk.StringVar(value='1500')
        self.origin = tk.StringVar(value='A')
        self.destination = tk.StringVar(value='F')
        self.scenario = tk.StringVar(value='Обычный')
        self.reconstructed = tk.BooleanVar(value=False)
        self.speed = tk.DoubleVar(value=10)
        self.edge = tk.StringVar(value='EF')
        self.factor = tk.StringVar(value='0.5')
        self.status = tk.StringVar(value='Готово. Один агент представляет 10 автомобилей.')
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('TButton', padding=6)
        style.configure('Title.TLabel', font=('Segoe UI', 16, 'bold'))
        sidebar = ttk.Frame(root, padding=10)
        sidebar.pack(side='left', fill='y')
        notebook = ttk.Notebook(sidebar)
        notebook.pack(fill='both', expand=True)
        panel = ttk.Frame(notebook, padding=10)
        experiment_panel = ttk.Frame(notebook, padding=10)
        result_panel = ttk.Frame(notebook, padding=10)
        notebook.add(panel, text='Модель')
        notebook.add(experiment_panel, text='Опыт')
        notebook.add(result_panel, text='Результаты')
        ttk.Label(panel, text='Транспортная сеть', style='Title.TLabel').pack(anchor='w', pady=(0, 16))
        self.setting_widgets = []
        def combo(label, variable, values):
            ttk.Label(panel, text=label).pack(anchor='w', pady=(6, 2))
            widget = ttk.Combobox(panel, textvariable=variable, values=values, state='readonly', width=25)
            widget.pack(fill='x')
            self.setting_widgets.append(widget)
            return widget
        combo('Алгоритм', self.algorithm, ['Дейкстра', 'A*'])
        scenario_combo = combo('Сценарий', self.scenario, ['Обычный', 'Свободные дороги', 'ДТП', 'Перекрытие', 'Браесс'])
        scenario_combo.bind('<<ComboboxSelected>>', self.scenario_changed)
        combo('Откуда', self.origin, list('ABCDEFGH'))
        combo('Куда', self.destination, list('ABCDEFGH'))
        ttk.Label(panel, text='Интенсивность, авт./ч').pack(anchor='w', pady=(10, 2))
        entry = ttk.Entry(panel, textvariable=self.demand)
        entry.pack(fill='x')
        self.setting_widgets.append(entry)
        for label, variable in [('Адаптивная маршрутизация', self.adaptive), ('Реконструкция G → D', self.reconstructed)]:
            widget = ttk.Checkbutton(panel, text=label, variable=variable)
            widget.pack(anchor='w', pady=6)
            self.setting_widgets.append(widget)
        ttk.Button(panel, text='Применить и сбросить', command=self.reset).pack(fill='x', pady=(8, 3))
        row = ttk.Frame(panel)
        row.pack(fill='x')
        self.play = ttk.Button(row, text='▶ Старт', command=self.toggle)
        self.play.pack(side='left', expand=True, fill='x')
        ttk.Button(row, text='Шаг 1 с', command=self.single_step).pack(side='left', expand=True, fill='x')
        ttk.Label(panel, text='Скорость воспроизведения, ×').pack(anchor='w', pady=(12, 0))
        ttk.Scale(panel, from_=1, to=100, variable=self.speed).pack(fill='x')
        ttk.Checkbutton(panel, text='Экспериментальный FIFO (без BPR)', variable=self.queue_mode).pack(anchor='w', pady=8)
        panel = experiment_panel
        for label, variable in [('Генерация агентов, с', self.generation), ('Наблюдение после генерации, с', self.observation),
                                ('Максимальное время опыта, с', self.duration), ('Момент ДТП, с', self.accident_time),
                                ('Восстановление, с (пусто — нет)', self.restore_time), ('Случайное зерно', self.seed),
                                ('Число повторений серии', self.repetitions)]:
            ttk.Label(panel, text=label).pack(anchor='w', pady=(5, 0))
            ttk.Entry(panel, textvariable=variable).pack(fill='x')
        ttk.Separator(panel).pack(fill='x', pady=12)
        ttk.Label(panel, text='ДТП / перекрытие', font=('Segoe UI', 11, 'bold')).pack(anchor='w')
        ttk.Combobox(panel, textvariable=self.edge, values=list(Simulation().network.roads), state='readonly').pack(fill='x', pady=5)
        ttk.Label(panel, text='Доля оставшейся ёмкости (0…1)').pack(anchor='w')
        ttk.Entry(panel, textvariable=self.factor).pack(fill='x', pady=4)
        ttk.Button(panel, text='Применить к дороге', command=self.apply_incident).pack(fill='x')
        ttk.Button(panel, text='Восстановить дорогу', command=lambda: self.apply_incident(1)).pack(fill='x', pady=3)
        panel = result_panel
        combo('Набор опытов', self.series_mode, ['Выбранный сценарий', 'Стандартная серия', 'Исследование интенсивности'])
        combo('Алгоритмы серии', self.series_algorithms, ['Оба алгоритма', 'Выбранный алгоритм'])
        combo('Маршрутизация серии', self.series_routes, ['Оба режима', 'Выбранный режим'])
        ttk.Label(panel, text='Интенсивности серии, авт./ч (через запятую)').pack(anchor='w', pady=(10, 0))
        ttk.Entry(panel, textvariable=self.intensities).pack(fill='x')
        ttk.Label(panel, text='Зерна повторений: seed, seed+1, …').pack(anchor='w', pady=5)
        ttk.Separator(panel).pack(fill='x', pady=12)
        ttk.Button(panel, text='Экспорт CSV', command=self.export).pack(fill='x')
        ttk.Button(panel, text='Равновесие Браесса', command=self.braess).pack(fill='x', pady=3)
        ttk.Button(panel, text='Серия экспериментов', command=self.experiments).pack(fill='x')
        ttk.Button(panel, text='Контрольные тесты алгоритмов', command=self.benchmark).pack(fill='x', pady=3)
        ttk.Button(panel, text='Построить PNG и SVG', command=self.plot).pack(fill='x', pady=3)
        ttk.Button(panel, text='Остановить расчёт', command=self.cancel.set).pack(fill='x', pady=3)
        ttk.Progressbar(panel, variable=self.progress, maximum=100).pack(fill='x', pady=8)
        content = ttk.Frame(root, padding=(0, 16, 16, 8))
        content.pack(side='left', fill='both', expand=True)
        self.metrics = ttk.Label(content, font=('Segoe UI', 11), justify='left')
        self.metrics.pack(fill='x', pady=(0, 10))
        self.canvas = tk.Canvas(content, background='#101e30', highlightthickness=0)
        self.canvas.pack(fill='both', expand=True)
        self.chart = tk.Canvas(content, background='#f6f8fc', height=170, highlightthickness=0)
        ttk.Combobox(content, textvariable=self.chart_kind, state='readonly', values=[
            'Среднее время поездки, с', 'Автомобили в сети, авт.', 'Ожидающие агенты, шт.',
            'Выходной поток, авт./ч', 'Доля завершённых поездок']).pack(fill='x', pady=(5, 0))
        self.chart_kind.trace_add('write', lambda *_: self.draw_chart())
        self.chart.pack(fill='x', pady=(10, 0))
        ttk.Label(content, textvariable=self.status, wraplength=800).pack(fill='x', pady=5)
        self.sim = Simulation(generation_duration=600, observation_duration=600, max_duration=1200)
        self.canvas.bind('<Configure>', lambda event: self.draw())
        self.chart.bind('<Configure>', lambda event: self.draw_chart())
        self.draw()
        root.after(40, self.tick)

    def reset(self):
        if self.worker_busy:
            return
        try:
            demand = float(self.demand.get())
            if not math.isfinite(demand) or not 0 <= demand <= 100000:
                raise ValueError('Интенсивность должна быть от 0 до 100000 авт./ч')
            options = self.options()
            scenario = self.scenario_code()
            if scenario.startswith('braess'):
                self.origin.set('F'); self.destination.set('A')
            sim = Simulation('astar' if self.algorithm.get() == 'A*' else 'dijkstra',
                             self.adaptive.get(), demand, scenario='braess' if scenario.startswith('braess') else 'free' if scenario=='free' else 'normal',
                             reconstructed=self.reconstructed.get(), start=self.origin.get(), goal=self.destination.get(),
                             seed=options['seed'], generation_duration=options['generation'], observation_duration=options['observation'],
                             max_duration=options['duration'], queue_mode=self.queue_mode.get(),
                             events=scenario_events(scenario, options['accident'], options['restore'], self.edge.get()))
        except ValueError as exc:
            messagebox.showerror('Параметры', str(exc))
            return
        self.sim = sim
        self.running = False
        self.play.configure(text='▶ Старт')
        self.status.set('Настройки применены. Один агент = 10 автомобилей. Среднее учитывает завершённые поездки.')
        self.draw()

    def toggle(self):
        if self.worker_busy:
            return
        self.running = not self.running
        self.play.configure(text='Ⅱ Пауза' if self.running else '▶ Старт')

    def single_step(self):
        if self.worker_busy:
            return
        self.sim.run(1)
        self.draw()

    def apply_incident(self, factor=None):
        if self.worker_busy:
            return
        try:
            factor = float(self.factor.get()) if factor is None else factor
            if not math.isfinite(factor):
                raise ValueError('Введите число от 0 до 1')
            self.sim.incident(self.edge.get(), factor)
            self.status.set(f'{self.edge.get()}: доступно {factor:.0%} пропускной способности.')
            self.draw()
        except ValueError as exc:
            messagebox.showerror('ДТП', str(exc))

    def tick(self):
        if self.running:
            self.sim.run(round(self.speed.get()) * .04)
            self.draw()
            if self.sim.finished:
                self.running = False
                self.play.configure(text='▶ Старт')
                self.status.set('Наблюдение завершено. Экспорт сохранит завершённые и незавершённые поездки.')
        while not self.messages.empty():
            callback, result, error = self.messages.get_nowait()
            if callback == 'progress':
                self.progress.set(100*result[0]/max(1, result[1]))
                self.status.set(f'Готово опытов / задач: {result[0]} из {result[1]}')
                continue
            self.worker_busy = False
            if error:
                messagebox.showerror('Расчёт', error)
            else:
                callback(result)
        self.root.after(40, self.tick)

    def background(self, job, callback):
        if self.worker_busy:
            self.status.set('Дождитесь завершения текущего расчёта.')
            return
        self.worker_busy = True
        self.running = False
        self.play.configure(text='▶ Старт')
        self.cancel.clear()
        self.progress.set(0)
        def work():
            try:
                self.messages.put((callback, job(), None))
            except Exception as exc:
                self.messages.put((callback, None, str(exc)))
        threading.Thread(target=work, daemon=True).start()

    def braess(self):
        try:
            demand = float(self.demand.get())
            if not math.isfinite(demand) or demand <= 0:
                raise ValueError('Нужен положительный поток')
        except ValueError as exc:
            messagebox.showerror('Браесс', str(exc))
            return
        self.status.set('Вычисляется равновесие Франка — Вулфа…')
        def show(results):
            before, after = results
            window = tk.Toplevel(self.root)
            window.title(f'Парадокс Браесса • {demand:g} авт./ч, F → A')
            text = tk.Text(window, width=88, height=25, font=('Consolas', 11), padx=16, pady=16)
            text.pack(fill='both', expand=True)
            text.insert('end', 'Равновесие Уордропа, метод Франка — Вулфа\nФон: D→A 900, F→G 600 авт./ч\n\n')
            for name, result in zip(('До реконструкции', 'После реконструкции'), results):
                text.insert('end', f"{name}: {result['mean_time']:.3f} с; в сети {result['cars']:.3f} авт.\nРазрыв: {result['gap']:.2e}; сходимость: {result['converged']}\n")
                for path in [('FE', 'ED', 'DA'), ('FG', 'GC', 'CB', 'BA'), ('FG', 'GD', 'DA')]:
                    key = {'FE':'FE', 'GC':'GC', 'GD':'GD'}[path[1] if path[0]=='FG' else 'FE']
                    text.insert('end', f"  {'→'.join([path[0][0]] + [k[1] for k in path])}: {sum(result['weights'][k] for k in path):.3f} с; {result['flows'][key]:.1f} авт./ч\n")
                text.insert('end', '\n')
            text.insert('end', f"Рост времени: {(after['mean_time']/before['mean_time']-1)*100:.2f}%\nРост числа автомобилей: {(after['cars']/before['cars']-1)*100:.2f}%\n\nЭто стационарное равновесие, отдельное от агентной симуляции.")
            text.configure(state='disabled')
            def save():
                directory = filedialog.askdirectory(title='Сохранить равновесие Браесса')
                if directory:
                    self.result_directory = directory
                    self.background(lambda: export_braess(directory, demand),
                        lambda _: self.status.set(f'Равновесие, дороги, маршруты и итерации сохранены: {directory}'))
            ttk.Button(window, text='Сохранить CSV', command=save).pack(fill='x')
            self.status.set('Расчёт равновесия завершён.')
        self.background(lambda: braess_comparison(demand), show)

    def scenario_code(self):
        return {'Обычный': 'dynamic', 'Свободные дороги': 'free', 'ДТП': 'accident',
                'Перекрытие': 'closure', 'Браесс': 'braess_after' if self.reconstructed.get() else 'braess_before'}[self.scenario.get()]

    def scenario_changed(self, event=None):
        if self.scenario.get() == 'Браесс':
            self.origin.set('F')
            self.destination.set('A')

    def options(self):
        values = {k: float(v.get()) for k, v in [('generation', self.generation), ('observation', self.observation),
                  ('duration', self.duration), ('accident', self.accident_time)]}
        values['restore'] = float(self.restore_time.get()) if self.restore_time.get().strip() else None
        values['seed'] = int(self.seed.get())
        values['repetitions'] = int(self.repetitions.get())
        if any(not math.isfinite(v) or v < 0 for k, v in values.items() if k not in ('seed', 'restore')):
            raise ValueError('Периоды должны быть конечными и неотрицательными')
        if values['duration'] <= 0 or values['generation'] <= 0 or values['repetitions'] < 1:
            raise ValueError('Длительность, генерация и число повторений должны быть положительными')
        if values['restore'] is not None and (not math.isfinite(values['restore']) or values['restore'] <= values['accident']):
            raise ValueError('Восстановление должно происходить после ДТП')
        return values

    def report_progress(self, current, total):
        self.messages.put(('progress', (current, total), None))

    def experiments(self):
        try:
            options = self.options()
            demand = float(self.demand.get())
            if not math.isfinite(demand) or demand <= 0:
                raise ValueError('Для серии нужен положительный поток')
            mode = self.series_mode.get()
            demands = tuple(float(v.strip()) for v in self.intensities.get().split(',')) if mode == 'Исследование интенсивности' else (demand,)
            if any(not math.isfinite(v) or v <= 0 for v in demands):
                raise ValueError('Некорректные интенсивности')
            scenarios = (self.scenario_code(),) if mode == 'Выбранный сценарий' else ('free', 'dynamic', 'accident', 'closure', 'braess_before', 'braess_after')
            algorithms = ('dijkstra', 'astar') if self.series_algorithms.get() == 'Оба алгоритма' else ('astar' if self.algorithm.get()=='A*' else 'dijkstra',)
            modes = (False, True) if self.series_routes.get() == 'Оба режима' else (self.adaptive.get(),)
            origin, destination, edge, queue_mode = self.origin.get(), self.destination.get(), self.edge.get(), self.queue_mode.get()
        except ValueError as exc:
            messagebox.showerror('Серия', str(exc))
            return
        directory = filedialog.askdirectory(title='Папка для серии экспериментов')
        if directory:
            self.result_directory = directory
            self.status.set('Выполняются опыты, затем benchmark и графики…')
            self.background(lambda: run_experiments(directory, options['generation'], demand,
                seeds=range(options['seed'], options['seed']+options['repetitions']), algorithms=algorithms,
                modes=modes, scenarios=scenarios, demands=demands, observation=options['observation'],
                max_duration=options['duration'], accident_time=options['accident'], restore_time=options['restore'],
                queue_mode=queue_mode, start=origin, goal=destination, incident_edge=edge,
                cancel=self.cancel, progress=self.report_progress),
                lambda rows: self.status.set(f"{'Остановлено' if self.cancel.is_set() else 'Готово'}: {len(rows)} опытов. {directory}"))

    def benchmark(self):
        try:
            seed = int(self.seed.get())
        except ValueError:
            messagebox.showerror('Зерно', 'Нужно целое случайное зерно')
            return
        directory = filedialog.askdirectory(title='Результаты контрольных тестов')
        if not directory:
            return
        self.result_directory = directory
        def job():
            rows = benchmark_algorithms(seeds=(seed,), cancel=self.cancel, progress=self.report_progress)
            export_benchmark(directory, rows, dict(seeds=[seed], repeats=30, warmup=5, cancelled=self.cancel.is_set()))
            return rows
        self.background(job, lambda rows: self.status.set(f'Проверены одинаковые задачи поиска: {len(rows)} измерений. {directory}'))

    def plot(self):
        directory = filedialog.askdirectory(title='Папка с CSV для построения графиков', initialdir=self.result_directory)
        if directory:
            from .plots import plot_results
            self.background(lambda: plot_results(directory), lambda files: self.status.set(f'Сохранено графиков PNG/SVG: {len(files)}. {directory}/plots'))

    def export(self):
        directory = filedialog.askdirectory(title='Экспорт результатов')
        if directory:
            self.result_directory = directory
            sim = self.sim
            self.background(lambda: export_simulation(sim, directory), lambda _: self.status.set(f'Сохранены статистика, поездки, поиски, очереди и конфигурация: {directory}'))

    def position(self, node):
        width, height = max(self.canvas.winfo_width(), 500), max(self.canvas.winfo_height(), 350)
        scale = min((width-130)/721, (height-90)/915)
        x, y = self.sim.network.nodes[node]
        return (width-721*scale)/2+(x+164)*scale, (height-915*scale)/2+(915-y)*scale

    def road_points(self, key):
        x, y = self.position(key[0]); u, v = self.position(key[1])
        length = math.hypot(u-x, v-y)
        ox, oy = -(v-y)/length*5, (u-x)/length*5
        return x+ox, y+oy, u+ox, v+oy

    def draw(self):
        c = self.canvas
        c.delete('all')
        s = self.sim.summary()
        fmt = lambda value, digits=1: '—' if value is None else f'{value:.{digits}f}'
        self.metrics.configure(text=f"Время: {s['time']:.1f} с • В сети: {s['active']} агентов ({s['active_cars']} авт.) • Завершено: {s['completed']}\n"
                              f"Средняя поездка: {fmt(s['mean_time'])} с • Доля завершённых: {s['completion_fraction']:.1%} • Выход: {s['output_cars_per_hour']:.0f} авт./ч\n"
                              f"Пересчёты: {s['reroutes']} • Смены пути: {s['changes']} • Неудачные поиски: {s['failed_searches']} • Ожидают: {s['waiting_agents']} агентов\n"
                              f"На поиск: {fmt(s['search_ms_mean'], 4)} мс; {fmt(s['expanded_mean'])} вершин • Поисков: {s['searches']}")
        c.create_text(16, 18, anchor='w', fill='#dce6f4', text='Зелёный: Q/C < 0,7    Жёлтый: < 1    Красный: ≥ 1    Пунктир: перекрыто    ● агент')
        for k, road in self.sim.network.roads.items():
            x, y, u, v = self.road_points(k)
            flow = road.background + len(self.sim.entries[k])*self.sim.agent_flow_scale
            ratio = flow/(road.capacity*road.factor) if road.factor else math.inf
            color = '#42c99a' if ratio < .7 else '#f7be55' if ratio < 1 else '#f07073'
            c.create_line(x, y, u, v, fill=color, width=3, arrow='last', dash=(5, 4) if not road.factor else ())
            # One label for each physical street; direction is visible via arrows.
            if k[::-1] not in self.sim.network.roads or k < k[::-1]:
                c.create_text((x+u)/2, (y+v)/2-12, text=f'{k}  {self.sim.weights[k]:.1f} с', fill='#d1dae8', font=('Segoe UI', 9))
        for vehicle in self.sim.vehicles:
            if vehicle.edge:
                x, y, u, v = self.road_points(vehicle.edge)
                x += (u-x)*vehicle.progress; y += (v-y)*vehicle.progress
            else:
                x, y = self.position(vehicle.node)
            c.create_oval(x-3, y-3, x+3, y+3, fill='#fff4c0', outline='')
        for node in self.sim.network.nodes:
            x, y = self.position(node)
            c.create_oval(x-15, y-15, x+15, y+15, fill='#233a54', outline='#99b8d7', width=2)
            c.create_text(x, y, text=node, fill='white', font=('Segoe UI', 12, 'bold'))
            waiting = self.sim.queues()[node]
            if waiting:
                c.create_text(x+20, y+20, text=f'Очередь: {waiting} аг.', anchor='w', fill='#f7be55')
        self.draw_chart()

    def draw_chart(self):
        c = self.chart
        c.delete('all')
        width = max(c.winfo_width(), 500)
        key = {'Среднее время поездки, с': 'mean_time', 'Автомобили в сети, авт.': 'active_cars',
               'Ожидающие агенты, шт.': 'waiting_agents', 'Выходной поток, авт./ч': 'output_cars_per_hour',
               'Доля завершённых поездок': 'completion_fraction'}[self.chart_kind.get()]
        c.create_text(14, 14, anchor='w', text=self.chart_kind.get(), fill='#29405a')
        history = self.sim.history + [self.sim.summary()]
        maximum = max(1, max((row[key] or 0) for row in history))
        c.create_line(48, 32, 48, 142, width-15, 142, fill='#9aabc0')
        c.create_text(42, 38, anchor='e', text=f'{maximum:.0f}')
        c.create_text(width-15, 155, anchor='e', text=f"{self.sim.time:.0f} с")
        points = []
        for row in history:
            if row[key] is not None:
                points.extend([48+(width-70)*row['time']/max(1, self.sim.time), 142-100*row[key]/maximum])
        if len(points) >= 4:
            c.create_line(*points, fill='#3276d2', width=2)


def launch():
    root = tk.Tk()
    Application(root)
    root.mainloop()
