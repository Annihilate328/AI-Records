"""Local V1.4 measurements on deterministic synthetic Markdown. No real profile."""
import argparse
import json
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, sleep

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE), str(BASE/"skills/save-discussion/scripts")]
from desk.shelf import Shelf


def timed(operation):
    start = perf_counter()
    result = operation()
    return result, round(1000 * (perf_counter() - start), 2)


def generate(root, start, n):
    for i in range(start, n):
        folder = root / f"笔记{i // 500:03d}"
        if i % 500 == 0:
            folder.mkdir(exist_ok=True)
        title = f"学习日志 {i:05d}"
        text = (f"---\ntitle: {title}\ntags: [阅读, 方法{i % 40}]\n---\n"
                f"## 当前结论\n\n第{i}次实验，先限时阅读，合上书后回忆三个要点。\n\n"
                f"## 操作步骤\n\n1. 读完主题 {i % 250:03d} 的一小节。\n2. 记录第{i % 7}项假设的已知条件。\n\n"
                f"## 待验证\n\n- 隔周复盘第{i:05d}次实验。\n")
        (folder/f"{title}.md").write_bytes(text.encode())


def measure(root, cache, n):
    from contextlib import closing
    cold, build = timed(lambda: Shelf(root, cache_dir=cache))
    assert cold.cache_enabled and not cold.errors and len(cold.docs)==n
    cold.close()
    times = []
    for _ in range(3):
        warm, elapsed = timed(lambda: Shelf(root, cache_dir=cache))
        assert warm.cache_hits == n and len(warm.docs) == n
        times.append(elapsed)
        warm.close()
    results = {}
    with closing(Shelf(root, cache_dir=cache)) as shelf:
        for term, expected in (("学习日志 00012", 1), ("回忆三个要点", n), ("复盘", n)):
            samples = []
            for _ in range(5):
                rows, ms = timed(lambda: shelf.search(term))
                assert len(rows)==expected, (term, len(rows))
                samples.append(ms)
            results[term] = median(samples)
        path = shelf.search("日志 00012")[0].path
        updates = []
        for i in range(3):
            with path.open("a", encoding="utf8") as f:
                f.write(f"\n新增验证项 {i}\n")
            change, elapsed = timed(lambda: shelf.refresh(automatic=True))
            assert change == (1, 0) and len(shelf.search("新增验证项")) == 1
            updates.append(elapsed)
        output = dict(files=n, index_build_ms=build, cache_open_ms=times, cache_open_median_ms=median(times),
                      search_median_ms=results, single_refresh_ms=updates,
                      single_refresh_median_ms=median(updates), fts=shelf.fts)
    return output


def measure_window(root, cache, n, app):
    from PySide6.QtCore import Qt
    from desk.window import Preferences, Window
    start = perf_counter()
    window = Window(root, Preferences(cache), startup=True)
    try:
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.show()
        app.processEvents()
        opened = round(1000*(perf_counter()-start), 2)
        assert window.on_home and window.shelf.cache_hits == n
        path = root/"笔记000"/"学习日志 00012.md"
        label = f"桌面变更核对{n}x{int(perf_counter()*1000000)}"
        with path.open("a", encoding="utf8") as f:
            f.write(f"\n{label}\n")
        start = perf_counter()
        while perf_counter()-start < 15:
            app.processEvents()
            if window.shelf.matching([label]):
                return dict(home_open_ms=opened, auto_refresh_ms=round(1000*(perf_counter()-start), 2))
            sleep(.02)
        raise AssertionError("automatic refresh timeout")
    finally:
        window.close()
        app.processEvents()


def token_comparison(path):
    import tiktoken
    encoder = tiktoken.get_encoding("o200k_base")
    calls = json.loads(path.read_text("utf8"))
    result = {"encoding":encoder.name, "tiktoken":tiktoken.__version__}
    for mode in ("full", "patch"):
        rows = calls[mode]
        cost = {key:sum(len(encoder.encode_ordinary(c[key])) for c in rows) for key in ("request", "response")}
        result[mode] = dict(**cost, total=sum(cost.values()), calls=len(rows))
    result["reduction_pct"] = round(100*(1-result["patch"]["total"]/result["full"]["total"]),2)
    return result


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--tokens", type=Path, help="Compare the synthetic MCP capture from test_archive14.py")
    opts = parser.parse_args()
    if opts.tokens:
        print(json.dumps(token_comparison(opts.tokens), ensure_ascii=False))
    else:
        from PySide6.QtWidgets import QApplication
        app = QApplication(["benchmark14"])
        app.setStyle("Fusion")
        with TemporaryDirectory(prefix="ai14-") as temp:
            base = Path(temp)
            root = base/"notes"
            root.mkdir()
            count = 0
            for n in (1000, 10000):
                generate(root,count,n)
                row = measure(root, base/"settings", n)
                ui = [measure_window(root, base/"settings", n, app) for _ in range(3)]
                for key in ui[0]:
                    row[key] = [run[key] for run in ui]
                    row[key.replace("_ms", "_median_ms")] = median(row[key])
                print(json.dumps(row, ensure_ascii=False), flush=True)
                count = n
