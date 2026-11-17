import hashlib
import hmac
import json
import msvcrt
import os
import re
import tempfile
import time
import uuid
import webbrowser
from contextlib import contextmanager
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STAFF = ("Guibin Huang", "Chenyu Wei", "Dan Wang", "Jing Yu", "Bailu Li")
PIS = ("Yaru Xu", "Shenglei Yuan", "Xiaohui Wang", "Zhimei Gao", "Nannan Kong")
KEYS = {"id", "staff", "pi", "date", "start", "end", "task"}
TIME = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
MAX_BODY = 1_000_000


def valid(shifts, personnel):
    if not isinstance(shifts, list):
        return False
    known = {key: {entry["name"] for entry in people} for key, people in personnel.items()}
    ids = set()
    periods = {}
    for item in shifts:
        if not isinstance(item, dict) or item.keys() != KEYS:
            return False
        if any(not isinstance(value, str) for value in item.values()):
            return False
        if not re.fullmatch(r"[A-Za-z0-9-]{1,80}", item["id"]) or item["id"] in ids:
            return False
        ids.add(item["id"])
        if item["staff"] not in known["staff"] or item["pi"] not in known["pi"]:
            return False
        try:
            if date.fromisoformat(item["date"]).isoformat() != item["date"]:
                return False
        except ValueError:
            return False
        start, end = item["start"], item["end"]
        if not TIME.fullmatch(start) or not TIME.fullmatch(end) or start >= end:
            return False
        if not item["task"].strip() or len(item["task"]) > 80:
            return False
        day = periods.setdefault((item["staff"], item["date"]), [])
        if any(start < other_end and other_start < end for other_start, other_end in day):
            return False
        day.append((start, end))
    return True


class Store:
    def __init__(self, directory):
        self.directory = directory
        self.data_path = directory / "schedule.json"
        self.lock_path = directory / "schedule.lock"

    @contextmanager
    def locked(self):
        self.directory.mkdir(exist_ok=True)
        # A Windows byte-range lock is released when the handle closes, including on exit.
        with self.lock_path.open("a+b") as handle:
            deadline = time.monotonic() + 4
            while True:
                handle.seek(0)
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.05)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

    def personnel(self):
        path = self.directory.parent / "admin" / "personnel.json"
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {role: [{"name": name, "active": True} for name in names]
                    for role, names in (("staff", STAFF), ("pi", PIS))}

    def manage(self, data):
        password = data.get("password", "")
        if not isinstance(password, str) or len(password) > 128:
            raise PermissionError("Invalid password")
        config = ROOT / "admin-password.json"
        if not config.is_file():
            raise PermissionError("Set the admin password locally first.")
        checks = json.loads(config.read_text(encoding="utf-8"))
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(checks["salt"]), 600000)
        if not hmac.compare_digest(actual.hex(), checks["hash"]):
            raise PermissionError("Invalid password")
        role, name, active = data["role"], data["name"].strip(), data["active"]
        if role not in ("staff", "pi") or not name or len(name) > 80 or not isinstance(active, bool):
            raise ValueError("Invalid name or role")
        with self.locked():
            roster = self.personnel()
            entry = next((item for item in roster[role] if item["name"].casefold() == name.casefold()), None)
            if entry is None:
                if not active:
                    raise ValueError("Person not found")
                roster[role].append({"name": name, "active": True})
            else:
                entry["active"] = active
            folder = self.directory.parent / "admin"
            folder.mkdir(exist_ok=True)
            write_json(folder / "personnel.json", roster)
            return roster

    def read(self):
        try:
            with self.data_path.open(encoding="utf-8") as handle:
                state = json.load(handle)
        except FileNotFoundError:
            return {"version": "initial", "shifts": []}
        if (not isinstance(state, dict) or not isinstance(state.get("version"), str)
                or not valid(state.get("shifts"), self.personnel())):
            raise ValueError("Invalid shared schedule")
        return state

    def save(self, expected, shifts):
        with self.locked():
            current = self.read()
            if current["version"] != expected:
                return None
            roster = self.personnel()
            if not valid(shifts, roster):
                raise ValueError("Invalid schedule")
            active = {role: {p["name"] for p in people if p["active"]} for role, people in roster.items()}
            previous = {row["id"]: row for row in current["shifts"]}
            for row in shifts:
                old = previous.get(row["id"], {})
                if any(row[role] != old.get(role) and row[role] not in active[role] for role in active):
                    raise ValueError("Personnel is inactive")
            state = {"version": uuid.uuid4().hex, "shifts": shifts}
            write_json(self.data_path, state)
            return dict(state, personnel=roster)


def write_json(path, state):
    fd, name = tempfile.mkstemp(prefix=path.stem + "-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


class Handler(BaseHTTPRequestHandler):
    def send_data(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, data):
        self.send_data(status, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")

    def local_request(self):
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

    def do_GET(self):
        if not self.local_request():
            self.send_json(403, {"error": "host"})
            return
        path = self.path.split("?", 1)[0]
        if path == "/":
            self.send_data(200, self.server.page, "text/html; charset=utf-8")
        elif path == "/api/schedule":
            try:
                with self.server.store.locked():
                    state = dict(self.server.store.read(), personnel=self.server.store.personnel())
            except (OSError, ValueError) as error:
                self.log_error("Shared data unavailable: %s", error)
                self.send_json(503, {"error": "share_unavailable"})
                return
            self.send_json(200, state)
        else:
            self.send_json(404, {"error": "not_found"})

    def do_PUT(self):
        origin = f"http://127.0.0.1:{self.server.server_port}"
        if not self.local_request() or self.headers.get("Origin") != origin:
            self.send_json(403, {"error": "origin"})
            return
        if self.path not in ("/api/schedule", "/api/personnel"):
            self.send_json(404, {"error": "not_found"})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_BODY or self.headers.get_content_type() != "application/json":
                raise ValueError("Invalid request")
            data = json.loads(self.rfile.read(size))
            if self.path == "/api/personnel":
                try:
                    roster = self.server.store.manage(data)
                except PermissionError:
                    self.send_json(403, {"error": "密码错误或没有名单目录的写权限。"})
                except (ValueError, KeyError, TypeError, AttributeError):
                    self.send_json(400, {"error": "请选择类别并填写有效姓名。"})
                except OSError:
                    self.send_json(503, {"error": "名单无法写入，请检查共享盘权限。"})
                else:
                    self.send_json(200, {"personnel": roster})
                return
            if (not isinstance(data, dict) or not isinstance(data.get("version"), str)
                    or not isinstance(data.get("shifts"), list)):
                raise ValueError("Invalid schedule")
        except (ValueError, UnicodeError):
            self.send_json(400, {"error": "invalid_schedule"})
            return
        try:
            state = self.server.store.save(data["version"], data["shifts"])
        except ValueError:
            self.send_json(400, {"error": "invalid_schedule_or_personnel"})
            return
        except (OSError, ValueError) as error:
            self.log_error("Shared data unavailable: %s", error)
            self.send_json(503, {"error": "share_unavailable"})
            return
        if state is None:
            self.send_json(409, {"error": "version_conflict"})
        else:
            self.send_json(200, state)


def make_server(data_dir):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.store = Store(data_dir)
    server.page = (ROOT / "index.html").read_text(encoding="utf-8").replace("</style>", "</style><style>" + (ROOT.parent / "ui.css").read_text(encoding="utf-8") + "</style>", 1).encode("utf-8")
    return server


if __name__ == "__main__":
    with make_server(ROOT / "data") as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"Lab Schedule: {url}", flush=True)
        print(f"Shared data: {server.store.directory}", flush=True)
        print("Keep this window open. Press Ctrl+C to stop.", flush=True)
        webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
