"""Run the local API and website together: python3 run.py."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


def main() -> int:
    root = Path(__file__).resolve().parent
    python = root / ".venv/bin/python"
    vite = root / "web/node_modules/.bin/vite"
    if not python.exists() or not vite.exists():
        print("Install Python and frontend dependencies first; see README.md.")
        return 1
    frontend_env = os.environ.copy()
    frontend_env["VITE_API_BASE_URL"] = "http://127.0.0.1:8000"
    processes = []
    def interrupt(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupt)
    try:
        processes.append(subprocess.Popen([str(python), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000", "--reload", "--reload-include", ".env"], cwd=root, start_new_session=True))
        processes.append(subprocess.Popen(["npm", "run", "dev", "--", "--host", "localhost", "--strictPort"], cwd=root / "web", env=frontend_env, start_new_session=True))
        print("JanSahayak AI: http://localhost:5173 · Ctrl+C stops both servers", flush=True)
        while all(process.poll() is None for process in processes):
            time.sleep(.5)
        return next((p.returncode for p in processes if p.returncode is not None), 1)
    except KeyboardInterrupt:
        return 0
    finally:
        for process in processes:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        for process in processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)


if __name__ == "__main__":
    sys.exit(main())
