"""Measure a call the same way in every lab: run it many times, report the median and the 95th percentile."""
import statistics
import time


def measure(fn, repeat: int = 50, warm_up: int = 3) -> dict:
    """Milliseconds for fn(), measured on this machine: network to the instance included."""
    for _ in range(warm_up):
        fn()
    times = []
    for _ in range(repeat):
        start = time.perf_counter()
        fn()
        times.append((time.perf_counter() - start) * 1000)
    times.sort()
    return {"n": repeat, "median": statistics.median(times), "p95": times[min(repeat - 1, int(repeat * 0.95))],
            "min": times[0], "max": times[-1]}


def line(label: str, m: dict, extra: str = "") -> str:
    return f"{label:<46} median {m['median']:7.1f} ms   p95 {m['p95']:7.1f} ms   ({m['n']} runs){extra}"


def compare(calls: dict, repeat: int = 100, warm_up: int = 3) -> dict:
    """Measure several calls in turn (a, b, c, a, b, c, ...), so a slow minute on the network hits all of them alike."""
    for fn in calls.values():
        for _ in range(warm_up):
            fn()
    times = {label: [] for label in calls}
    for _ in range(repeat):
        for label, fn in calls.items():
            start = time.perf_counter()
            fn()
            times[label].append((time.perf_counter() - start) * 1000)
    out = {}
    for label, t in times.items():
        t.sort()
        out[label] = {"n": repeat, "median": statistics.median(t), "p95": t[min(repeat - 1, int(repeat * 0.95))], "min": t[0], "max": t[-1]}
    return out
