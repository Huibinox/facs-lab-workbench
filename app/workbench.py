"""Run the sample tracker and schedule in one local desktop window."""
import json
import os
import runpy
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "Samples"))
import shutil
from stability96_web import make_server as make_samples
from shared_storage import atomic_json
from folder_picker import choose
from extra_tools import Assay, PdfQueue, pdf
from team_tasks import TeamTasks
from inventory import Inventory
from workload import Workload
from people import PeopleStore
from workbench_settings import WorkbenchSettings
from home_dashboard import dashboard
from data_root import apply_root
import extra_tools
from stability96_web import CONFIG as SAMPLE_CONFIG
from sumatra_print import SumatraQueue, printers

SETTINGS = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FACS Lab Workbench" / "settings.json"


def schedule_root():
    try:
        return Path(json.loads(SETTINGS.read_text(encoding="utf-8"))["schedule"])
    except FileNotFoundError:
        return ROOT / "Schedule"


class Hub(BaseHTTPRequestHandler):
    def send_json(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass

    def do_POST(self):
        origin = f"http://127.0.0.1:{self.server.server_port}"
        if self.headers.get("Origin") != origin or self.headers.get("Host") != origin[7:]:
            return self.send_json(403, {"error": "请求来源无效。"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            limit = 4 * 1024 * 1024 if self.path == "/api/table-export" else 16384
            if not 0 < length <= limit:
                raise ValueError("请求大小无效。")
            data = json.loads(self.rfile.read(length))
            if self.path == "/api/table-export":
                from table_export import workbook_bytes
                body = workbook_bytes(data)
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                return self.wfile.write(body)
            actions = {
                "/api/workbench/settings":self.server.settings.save,
                "/api/theme":self.server.settings.save_theme,
                "/api/tasks/settings":self.server.tasks.configure,
                "/api/notices":self.server.tasks.notices,
                "/api/tasks/action":self.server.tasks.action,
                "/api/assay/organize/scan":self.server.assay.organizer.scan,
                "/api/assay/organize/edit":self.server.assay.organizer.edit,
                "/api/assay/organize/build":self.server.assay.organizer.build,
                "/api/assay/settings":self.server.assay.settings_save,
                "/api/assay/action":self.server.assay.action,
                "/api/pdf/settings":self.server.pdf.save_settings,
                "/api/pdf/scan":self.server.pdf.scan,
                "/api/pdf/start":self.server.pdf.start,
                "/api/pdf/continue":self.server.pdf.proceed,
                "/api/inventory/action":self.server.inventory.action,
                "/api/inventory/history":lambda d: self.server.inventory.history(d["id"]),
                "/api/workload/action":self.server.workload.action,
                "/api/workload/history":self.server.workload.history,
                "/api/people/action":lambda d: self.server.people.action(d, self.server.tasks.settings().get("actor", "")),
            }
            if self.path in actions:
                return self.send_json(200, actions[self.path](data))
            if self.path == "/api/pdf/stop":
                self.server.pdf.stop.set()
                return self.send_json(200, {"ok":True})
            if self.path == "/api/pdf/browse":
                return self.send_json(200, {"path":choose(mode="exe")})
            if self.path == "/api/browse":
                return self.send_json(200, {"path": choose(str(data.get("initial", "")))})
            if self.path == "/api/settings":
                path = Path(data["schedule"].strip())
                if not path.is_absolute() or not path.is_dir():
                    raise ValueError("请选择可访问的共享文件夹。")
                SETTINGS.parent.mkdir(parents=True, exist_ok=True)
                atomic_json(SETTINGS, {"schedule": str(path)})
                return self.send_json(200, {"schedule": str(path)})
        except (ValueError, OSError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as error:
            return self.send_json(400, {"error": str(error)})
        except Exception as error:
            return self.send_json(409, {"error":str(error)})
        return self.send_json(404, {"error": "请求不存在。"})
    def do_GET(self):
        if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
            self.send_error(403)
            return
        if self.path == "/api/settings":
            return self.send_json(200, {"schedule": str(schedule_root())})
        readers = {
            "/api/notices":self.server.tasks.notices,
            "/api/home":lambda: dashboard(self.server),
            "/api/workbench/settings":self.server.settings.listing,
            "/api/theme":self.server.settings.theme,
            "/api/tasks":self.server.tasks.listing,
            "/api/assay":self.server.assay.listing,
            "/api/assay/organize":self.server.assay.organizer.state,
            "/api/pdf":self.server.pdf.state,
            "/api/pdf/settings":self.server.pdf.settings,
            "/api/pdf/printers":lambda: {"printers":printers()},
            "/api/pdf/printer":lambda: {"printer":pdf.default_printer()},
            "/api/inventory":self.server.inventory.listing,
            "/api/workload":self.server.workload.listing,
            "/api/people":lambda: self.server.people.listing(self.server.tasks.settings().get("actor", "")),
        }
        if self.path in readers:
            try:
                return self.send_json(200, readers[self.path]())
            except Exception as error:
                return self.send_json(503, {"error":str(error)})
        if self.path == "/ui.js":
            page = asset("ui.js")
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)
            return
        pages = {"/home":"home.html", "/tasks":"tasks.html", "/assay":"assay.html", "/pdf":"pdf.html",
                 "/inventory":"inventory.html", "/inventory/dashboard":"inventory_dashboard.html",
                 "/workload":"workload.html", "/people":"people.html", "/settings":"settings.html"}
        if self.path in pages:
            page = asset(pages[self.path])
        elif self.path == "/":
            page = self.server.page
        else:
            self.send_error(404)
            return
        page = page.replace(b"{{THEME}}", self.server.settings.theme()["theme"].encode("ascii"))
        page = page.replace(b"</style>", b"</style><style>" + asset("ui.css") + b"</style>", 1)
        page = page.replace(b"</html>", b"<script>" + asset("bridge.js") + b"</script></html>")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)


_ASSETS = {}


def asset(name):
    """Page files are read from the app folder once per run instead of on every request."""
    if name not in _ASSETS:
        _ASSETS[name] = (ROOT / name).read_bytes()
    return _ASSETS[name]


def find_chrome():
    executable = shutil.which("chrome")
    if executable:
        return Path(executable)
    for key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        directory = os.environ.get(key)
        if directory:
            executable = Path(directory) / "Google" / "Chrome" / "Application" / "chrome.exe"
            if executable.is_file():
                return executable
    return None


def window_geometry():
    from ctypes import byref, windll
    from ctypes.wintypes import RECT

    area = RECT()
    if not windll.user32.SystemParametersInfoW(0x0030, 0, byref(area), 0):
        return ["--window-size=1440,1000"]
    scale = min(1, (area.right - area.left) / 1440, (area.bottom - area.top) / 1000)
    width, height = round(1440 * scale), round(1000 * scale)
    x = (area.left + area.right - width) // 2
    y = (area.top + area.bottom - height) // 2
    return [f"--window-size={width},{height}", f"--window-position={x},{y}"]


def run_window(chrome, hub, samples, schedule):
    template = (ROOT / "hub.html").read_text(encoding="utf-8")
    hub.page = template.replace("{{SAMPLES}}", str(samples.server_port)).replace(
        "{{SCHEDULE}}", str(schedule.server_port)).encode()
    hub.schedule_store = schedule.store
    hub.sample_dashboard = samples.dashboard
    hub.tasks = TeamTasks(schedule)
    schedule.store.current_actor = lambda: hub.tasks.settings().get("actor", "")
    hub.people = PeopleStore(schedule.store)
    hub.inventory = Inventory(hub.tasks)
    hub.workload = Workload(hub.tasks)
    hub.assay = Assay()
    hub.pdf = SumatraQueue()
    hub.settings = WorkbenchSettings(hub, samples, schedule, SETTINGS)
    services = (hub, samples, schedule)
    threads = [threading.Thread(target=service.serve_forever, daemon=True) for service in services]
    for thread in threads:
        thread.start()
    try:
        with tempfile.TemporaryDirectory(prefix="facs-lab-window-", ignore_cleanup_errors=True) as profile:
            return subprocess.run([
                str(chrome), f"--app=http://127.0.0.1:{hub.server_port}/",
                *window_geometry(),
                f"--user-data-dir={profile}", "--no-first-run",
                "--no-default-browser-check", "--disable-background-mode",
            ], check=False).returncode
    finally:
        hub.pdf.stop.set()
        for service in services:
            service.shutdown()
        for thread in threads:
            thread.join()


def main():
    tasks_config = SETTINGS.parent / "tasks.json"
    apply_root(SETTINGS, SAMPLE_CONFIG, tasks_config, extra_tools.CONFIG)
    chrome = find_chrome()
    if chrome is None:
        print("Google Chrome is required to open FACS Lab Workbench.")
        return 1
    make_schedule = runpy.run_path(str(ROOT / "Schedule" / "schedule.py"))["make_server"]
    with ThreadingHTTPServer(("127.0.0.1", 0), Hub) as hub, make_samples() as samples:
        with make_schedule(schedule_root() / "data") as schedule:
            return run_window(chrome, hub, samples, schedule)


if __name__ == "__main__":
    raise SystemExit(main())
