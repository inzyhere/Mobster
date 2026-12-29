"""Loopback-only Gunicorn health concurrency smoke with a synthetic slow request.

Run manually with the service's Gunicorn dependency installed; never calls
the production API, database, or any upstream provider.
"""
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

FIXTURE = """import time
def app(environ, start_response):
    if environ['PATH_INFO'] == '/slow':
        time.sleep(7)
    start_response('200 OK', [('Content-Type','text/plain')])
    return [b'ok']
"""


def probe(directory, worker, threads):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    command = [sys.executable, "-m", "gunicorn", "--workers", "1",
               "--worker-class", worker, "--threads", str(threads),
               "--bind", f"127.0.0.1:{port}", "fixture:app"]
    process = subprocess.Popen(command, cwd=directory, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(base + "/health", timeout=1).close()
                break
            except OSError:
                time.sleep(.1)
        else:
            raise RuntimeError("local fixture unavailable")

        def slow():
            try:
                urllib.request.urlopen(base + "/slow", timeout=10).close()
            except OSError:
                pass

        worker_thread = threading.Thread(target=slow)
        worker_thread.start()
        time.sleep(.4)
        started = time.monotonic()
        try:
            with urllib.request.urlopen(base + "/health", timeout=2) as response:
                healthy = response.status == 200
        except OSError:
            healthy = False
        elapsed = time.monotonic() - started
        worker_thread.join(timeout=10)
        return healthy, elapsed
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        Path(directory, "fixture.py").write_text(FIXTURE)
        sync, threaded = probe(directory, "sync", 1), probe(directory, "gthread", 4)
        print("sync", sync, "gthread", threaded)
        assert not sync[0], "sync should block a simultaneous health check"
        assert threaded[0] and threaded[1] < 2, "threading should keep health available"
