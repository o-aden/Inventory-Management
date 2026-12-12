"""Shared Windows launcher for the existing Flask commands."""

import os
import socket
import sqlite3
import subprocess
import sys
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from importlib import import_module
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
PORT = 5000
URL = f"http://{HOST}:{PORT}"
FLASK = [sys.executable, "-m", "flask", "--app", "inventory", "--no-debug"]


class LauncherError(Exception):
    pass


def require_free_port():
    with socket.socket() as probe:
        probe.settimeout(0.5)
        if probe.connect_ex((HOST, PORT)) == 0:
            raise LauncherError(f"Port {PORT} is in use. Stop the running app or free the port and try again.")


def dependencies_ready(requirements):
    # The project's requirements file uses one exact version pin per line.
    try:
        for line in requirements.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                package, _, pinned = line.partition("==")
                if not pinned or version(package) != pinned:
                    return False

        import_module("flask")
        import_module("pytest")
    except (ImportError, PackageNotFoundError):
        return False
    return True


def install_dependencies():
    requirements = ROOT / "requirements.txt"
    if dependencies_ready(requirements):
        return
    print("Installing project dependencies. Internet access may be required.")
    result = subprocess.run([sys.executable, "-m", "pip", "install", "-r", str(requirements)], cwd=ROOT)
    if result.returncode or not dependencies_ready(requirements):
        raise LauncherError("Dependency setup failed. Check the pip output, your connection, and the .venv folder.")


def run_flask(arguments, environment):
    result = subprocess.run([*FLASK, *arguments], cwd=ROOT, env=environment)
    if result.returncode:
        raise LauncherError("The database command failed. See Flask's message above.")


def open_browser_when_ready():
    try:
        with closing(HTTPConnection(HOST, PORT, timeout=10)) as connection:
            connection.request("GET", "/")
            if connection.getresponse().status != 200:
                raise LauncherError("The dashboard did not load successfully. Check the server output above.")
    except (OSError, HTTPException) as exc:
        raise LauncherError("The dashboard did not respond. Check the server output above.") from exc

    try:
        os.startfile(URL)
    except OSError:
        print(f"Could not open your default browser. Open {URL} manually.")


def launch_server(environment):
    require_free_port()
    command = [*FLASK, "run", "--host", HOST, "--port", str(PORT), "--no-reload", "--no-debugger"]
    with subprocess.Popen(command, cwd=ROOT, env=environment, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, errors="replace") as server:
        started = False
        try:
            for line in server.stdout:
                print(line, end="")
                # This message is emitted by our child only after it has bound the port.
                if not started and f"Running on {URL}" in line:
                    open_browser_when_ready()
                    started = True
            if server.wait() or not started:
                raise LauncherError(f"Startup failed. Check the output above and make sure port {PORT} is free.")
        except (KeyboardInterrupt, LauncherError):
            if server.poll() is None:
                server.terminate()
            raise


def main(mode):
    require_free_port()
    demo = mode != "inventory"
    database = ROOT / "instance" / ("demo.sqlite" if demo else "inventory.sqlite")
    environment = {name: value for name, value in os.environ.items() if not name.startswith("FLASK_")}
    environment.update(INVENTORY_DB=str(database), FLASK_SKIP_DOTENV="1")

    if mode == "reset":
        if not database.is_file():
            raise LauncherError("No demo database exists. Choose option 1 in Start.bat to create it first.")
        print(f"Resetting will replace all existing demonstration data in {database.relative_to(ROOT)}.")
        print("Stop the application before resetting. Normal inventory data is kept.")
        if input("Replace the demonstration data? [y/N] ").strip().lower() != "y":
            print("Reset cancelled.")
            return

    install_dependencies()
    if mode == "reset":
        require_free_port()
        run_flask(["seed-demo", "--reset"], environment)
        return

    if not database.exists():
        run_flask(["seed-demo" if demo else "init-db"], environment)

    from inventory.db import DEMO_DATABASE_ID, MAIN_DATABASE_ID, database_id, open_database

    try:
        with open_database(database, existing=True) as connection:
            if database_id(connection) != (DEMO_DATABASE_ID if demo else MAIN_DATABASE_ID):
                raise LauncherError(f"The selected file is not a valid {'demo' if demo else 'inventory'} database: {database}")
    except sqlite3.Error as exc:
        raise LauncherError(f"Could not read {database}: {exc}") from exc

    print(f"Starting {'demo' if demo else 'inventory'} at {URL}. Press Ctrl+C to stop.")
    launch_server(environment)


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except (EOFError, KeyboardInterrupt):
        print("\nStopped.")
    except (LauncherError, OSError) as exc:
        print(f"Error: {exc}")
        sys.exit(1)
