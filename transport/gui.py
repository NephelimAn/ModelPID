import math
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from .simulation import Simulation
from .equilibrium import braess_comparison
from .experiments import export_simulation, run_experiments


class Application:
    def __init__(self, root):
        self.root = root
        root.title('Транспортная сеть • Дейкстра и A*')
        root.geometry('1250x850')
        root.minsize(1000, 720)
        self.running = False
        self.messages = queue.Queue()
        self.worker_busy = False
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
        panel = ttk.Frame(root, padding=16)
        panel.pack(side='left', fill='y')
        ttk.Label(panel, text='Транспортная сеть', style='Title.TLabel').pack(anchor='w', pady=(0, 16))
        self.setting_widgets = []
        def combo(label, variable, values):
            ttk.Label(panel, text=label).pack(anchor='w', pady=(6, 2))
            widget = ttk.Combobox(panel, textvariable=variable, values=values, state='readonly', width=25)
            widget.pack(fill='x')
            self.setting_widgets.append(widget)
            return widget
        combo('Алгоритм', self.algorithm, ['Дейкстра', 'A*'])
        combo('Сценарий фона', self.scenario, ['Обычный', 'Браесс'])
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
        ttk.Separator(panel).pack(fill='x', pady=12)
        ttk.Label(panel, text='ДТП / перекрытие', font=('Segoe UI', 11, 'bold')).pack(anchor='w')
        ttk.Combobox(panel, textvariable=self.edge, values=list(Simulation().network.roads), state='readonly').pack(fill='x', pady=5)
        ttk.Label(panel, text='Доля оставшейся ёмкости (0…1)').pack(anchor='w')
        ttk.Entry(panel, textvariable=self.factor).pack(fill='x', pady=4)
        ttk.Button(panel, text='Применить к дороге', command=self.apply_incident).pack(fill='x')
        ttk.Button(panel, text='Восстановить дорогу', command=lambda: self.apply_incident(1)).pack(fill='x', pady=3)
        ttk.Separator(panel).pack(fill='x', pady=12)
        ttk.Button(panel, text='Экспорт CSV', command=self.export).pack(fill='x')
        ttk.Button(panel, text='Равновесие Браесса', command=self.braess).pack(fill='x', pady=3)
        ttk.Button(panel, text='Серия экспериментов', command=self.experiments).pack(fill='x')
        content = ttk.Frame(root, padding=(0, 16, 16, 8))
        content.pack(side='left', fill='both', expand=True)
        self.metrics = ttk.Label(content, font=('Segoe UI', 11), justify='left')
        self.metrics.pack(fill='x', pady=(0, 10))
        self.canvas = tk.Canvas(content, background='#101e30', highlightthickness=0)
        self.canvas.pack(fill='both', expand=True)
        self.chart = tk.Canvas(content, background='#f6f8fc', height=170, highlightthickness=0)
        self.chart.pack(fill='x', pady=(10, 0))
        ttk.Label(content, textvariable=self.status, wraplength=800).pack(fill='x', pady=5)
        self.sim = Simulation()
        self.canvas.bind('<Configure>', lambda event: self.draw())
        self.chart.bind('<Configure>', lambda event: self.draw_chart())
        self.draw()
        root.after(40, self.tick)

    def reset(self):
        try:
            demand = float(self.demand.get())
            if not math.isfinite(demand) or not 0 <= demand <= 100000:
                raise ValueError('Интенсивность должна быть от 0 до 100000 авт./ч')
            sim = Simulation('astar' if self.algorithm.get() == 'A*' else 'dijkstra',
                             self.adaptive.get(), demand, scenario='braess' if self.scenario.get() == 'Браесс' else 'normal',
                             reconstructed=self.reconstructed.get(), start=self.origin.get(), goal=self.destination.get())
        except ValueError as exc:
            messagebox.showerror('Параметры', str(exc))
            return
        self.sim = sim
        self.running = False
        self.play.configure(text='▶ Старт')
        self.status.set('Настройки применены. Для сценария отчёта Браесса выберите F → A.')
        self.draw()

    def toggle(self):
        self.running = not self.running
        self.play.configure(text='Ⅱ Пауза' if self.running else '▶ Старт')

    def single_step(self):
        self.sim.run(1)
        self.draw()

    def apply_incident(self, factor=None):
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
        try:
            callback, result, error = self.messages.get_nowait()
            self.worker_busy = False
            if error:
                messagebox.showerror('Расчёт', error)
            else:
                callback(result)
        except queue.Empty:
            pass
        self.root.after(40, self.tick)

    def background(self, job, callback):
        if self.worker_busy:
            self.status.set('Дождитесь завершения текущего расчёта.')
            return
        self.worker_busy = True
        def work():
            try:
                self.messages.put((callback, job(), None))
            except Exception as exc:
                self.messages.put((callback, None, str(exc)))
        threading.Thread(target=work, daemon=True).start()

    def braess(self):
        self.status.set('Вычисляется равновесие Франка — Вулфа…')
        def show(results):
            before, after = results
            window = tk.Toplevel(self.root)
            window.title('Парадокс Браесса • 1500 авт./ч, F → A')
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
            self.status.set('Расчёт равновесия завершён.')
        self.background(braess_comparison, show)

    def experiments(self):
        directory = filedialog.askdirectory(title='Папка для серии экспериментов')
        if directory:
            self.status.set('Серия: 36 запусков по 600 с, 3 случайных зерна…')
            self.background(lambda: run_experiments(directory), lambda rows: self.status.set(f'Готово: {len(rows)} экспериментов. Результаты: {directory}'))

    def export(self):
        directory = filedialog.askdirectory(title='Экспорт результатов')
        if directory:
            export_simulation(self.sim, directory)
            self.status.set(f'Сохранены statistics.csv, roads.csv и завершённые поездки: {directory}')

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
        self.metrics.configure(text=f"Время: {s['time']:.1f} с   •   В сети: {s['active']} агентов   •   Завершено: {s['completed']}\n"
                              f"Средняя поездка: {s['mean_time']:.1f} с   •   Пересчёты: {s['reroutes']}   •   Смены пути: {s['changes']}\n"
                              f"Поиски: {s['searches']}   •   Обработано вершин: {s['expanded']}   •   Время поиска: {s['search_ms']:.3f} мс")
        c.create_text(16, 18, anchor='w', fill='#dce6f4', text='Зелёный: Q/C < 0,7    Жёлтый: < 1    Красный: ≥ 1    Пунктир: перекрыто    ● агент')
        for k, road in self.sim.network.roads.items():
            x, y, u, v = self.road_points(k)
            flow = road.background + len(self.sim.entries[k])*600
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
        self.draw_chart()

    def draw_chart(self):
        c = self.chart
        c.delete('all')
        width = max(c.winfo_width(), 500)
        c.create_text(14, 14, anchor='w', text='Среднее время завершённых поездок, с', fill='#29405a')
        history = self.sim.history + [self.sim.summary()]
        maximum = max(1, max(row['mean_time'] for row in history))
        c.create_line(48, 32, 48, 142, width-15, 142, fill='#9aabc0')
        c.create_text(42, 38, anchor='e', text=f'{maximum:.0f}')
        c.create_text(width-15, 155, anchor='e', text=f"{self.sim.time:.0f} с")
        points = []
        for row in history:
            points.extend([48+(width-70)*row['time']/max(1, self.sim.time), 142-100*row['mean_time']/maximum])
        if len(points) >= 4:
            c.create_line(*points, fill='#3276d2', width=2)


def launch():
    root = tk.Tk()
    Application(root)
    root.mainloop()
