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
from stability96 import atomic_json
from folder_picker import choose
from extra_tools import Assay, PdfQueue, pdf
from team_tasks import TeamTasks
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
        self.wfile.write(body)

    def do_POST(self):
        origin = f"http://127.0.0.1:{self.server.server_port}"
        if self.headers.get("Origin") != origin or self.headers.get("Host") != origin[7:]:
            return self.send_json(403, {"error": "请求来源无效。"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 16384:
                raise ValueError("请求大小无效。")
            data = json.loads(self.rfile.read(length))
            actions = {
                "/api/tasks/settings":self.server.tasks.configure,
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
            "/api/tasks":self.server.tasks.listing,
            "/api/assay":self.server.assay.listing,
            "/api/assay/organize":self.server.assay.organizer.state,
            "/api/pdf":self.server.pdf.state,
            "/api/pdf/settings":self.server.pdf.settings,
            "/api/pdf/printers":lambda: {"printers":printers()},
            "/api/pdf/printer":lambda: {"printer":pdf.default_printer()},
        }
        if self.path in readers:
            try:
                return self.send_json(200, readers[self.path]())
            except Exception as error:
                return self.send_json(503, {"error":str(error)})
        pages = {"/tasks":"tasks.html", "/assay":"assay.html", "/pdf":"pdf.html"}
        if self.path in pages:
            page = (ROOT / pages[self.path]).read_bytes()
        elif self.path == "/":
            page = self.server.page
        else:
            self.send_error(404)
            return
        page = page.replace(b"</style>", b"</style><style>" + (ROOT / "ui.css").read_bytes() + b"</style>", 1)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)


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
    hub.tasks = TeamTasks(schedule)
    hub.assay = Assay()
    hub.pdf = SumatraQueue()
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
