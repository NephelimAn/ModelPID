"""Таймер без tracemalloc; память измеряется отдельным повтором поиска."""
from statistics import median
import tracemalloc
from threading import Lock
from .routing import shortest_path

MEMORY_LOCK = Lock()


def sample_stats(values, prefix):
    return {f'{prefix}_{name}': value for name, value in (
        ('mean', sum(values)/len(values) if values else None),
        ('median', median(values) if values else None),
        ('min', min(values) if values else None), ('max', max(values) if values else None))}


def memory_peak(network, weights, start, goal, algorithm):
    with MEMORY_LOCK:
        if tracemalloc.is_tracing():
            raise RuntimeError('Для замера памяти остановите внешнюю трассировку tracemalloc')
        tracemalloc.start()
        try:
            shortest_path(network, weights, start, goal, algorithm)
            return tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
