import json
import re
import sys
import uuid
import webbrowser
from contextlib import contextmanager
from datetime import date
from http.server import BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_ROOT = ROOT.parent
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))
from people import PeopleStore
from local_http import local_server
from time_off import LeaveBook, Overlap, conflicts
from shared_storage import atomic_json, file_lock

KEYS = {"id", "staff", "pi", "date", "start", "end", "task"}
TIME = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
MAX_BODY = 1_000_000


def valid(shifts, people):
    if not isinstance(shifts, list):
        return False
    aliases = {role: people.alias_map(role) for role in ("Analyst", "PI")}
    ids, periods = set(), {}
    for item in shifts:
        if not isinstance(item, dict) or item.keys() != KEYS or any(not isinstance(v, str) for v in item.values()):
            return False
        if not re.fullmatch(r"[A-Za-z0-9-]{1,80}", item["id"]) or item["id"] in ids:
            return False
        ids.add(item["id"])
        if item["staff"].casefold() not in aliases["Analyst"] or item["pi"].casefold() not in aliases["PI"]:
            return False
        try:
            if date.fromisoformat(item["date"]).isoformat() != item["date"]:
                return False
        except ValueError:
            return False
        start, end = item["start"], item["end"]
        if not TIME.fullmatch(start) or not TIME.fullmatch(end) or start >= end or not item["task"].strip() or len(item["task"]) > 80:
            return False
        canonical_staff = aliases["Analyst"][item["staff"].casefold()]
        day = periods.setdefault((canonical_staff, item["date"]), [])
        if any(start < other_end and other_start < end for other_start, other_end in day):
            return False
        day.append((start, end))
    return True


class Store:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.data_path = self.directory / "schedule.json"
        self.lock_path = self.directory / "schedule.lock"
        self.people = PeopleStore(self)
        self.current_actor = lambda: ""
        self.leave = LeaveBook(self)

    @contextmanager
    def locked(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        with file_lock(self.lock_path):
            yield

    def personnel(self):
        return self.people.personnel()

    def read(self):
        try:
            state = json.loads(self.data_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"version": "initial", "shifts": []}
        roster = self.people.snapshot()
        if not isinstance(state, dict) or not isinstance(state.get("version"), str) or not valid(state.get("shifts"), roster):
            raise ValueError("Invalid shared schedule")
        # Resolve aliases at the API boundary so a People rename does not hide old shifts.
        state["shifts"] = [dict(row,
            staff=roster.canonical(row["staff"], "Analyst", True),
            pi=roster.canonical(row["pi"], "PI", True)) for row in state["shifts"]]
        return state

    def save(self, expected, shifts, confirmed=None, change=None):
        with self.locked():
            current = self.read()
            if current["version"] != expected:
                return None
            if change is not None:
                key, after = change.get('id'), change.get('after')
                if not key or 'after' not in change or (after is not None and
                        (not isinstance(after,dict) or after.get('id') != key)):
                    raise ValueError('Invalid change')
                shifts = [r for r in current['shifts'] if r['id'] != key]
                if after is not None:
                    shifts.append(after)
            roster = self.people.snapshot()
            if not valid(shifts, roster):
                raise ValueError("Invalid schedule")
            active = {"staff": {p["name"] for p in roster.active("Analyst")},
                      "pi": {p["name"] for p in roster.active("PI")}}
            previous = {row["id"]: row for row in current["shifts"]}
            leave = self.leave.read()
            normalized = []
            for source in shifts:
                row = dict(source)
                row["staff"] = roster.canonical(row["staff"], "Analyst", True)
                row["pi"] = roster.canonical(row["pi"], "PI", True)
                old = previous.get(row["id"], {})
                for role in ("staff", "pi"):
                    old_name = roster.canonical(old.get(role, ""), "Analyst" if role == "staff" else "PI")
                    if row[role] != old_name and row[role] not in active[role]:
                        raise ValueError("Personnel is inactive")
                if old != row and confirmed != leave["version"]:
                    for rest in leave["items"]:
                        if conflicts(rest, row):
                            raise Overlap(f'{rest["name"]} 在 {row["date"]} 有休息，与「{row["task"]}」重叠。', leave["version"])
                normalized.append(row)
            state = {"version": uuid.uuid4().hex, "shifts": normalized}
            atomic_json(self.data_path, state)
            return dict(state, personnel=self.personnel())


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
        self.send_data(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def local_request(self):
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

    def do_GET(self):
        if not self.local_request():
            return self.send_json(403, {"error": "host"})
        path = self.path.split("?", 1)[0]
        if path == "/":
            return self.send_data(200, self.server.page, "text/html; charset=utf-8")
        if path == "/api/schedule":
            try:
                # Schedule writers publish with atomic replacement, so display reads need no write lock.
                state = dict(self.server.store.read(), personnel=self.server.store.personnel())
                book = self.server.store.leave
                return self.send_json(200, dict(state, leave=book.visible(book.read())))
            except (OSError, ValueError) as error:
                self.log_error("Shared data unavailable: %s", error)
                return self.send_json(503, {"error": "share_unavailable"})
        return self.send_json(404, {"error": "not_found"})

    def do_PUT(self):
        origin = f"http://127.0.0.1:{self.server.server_port}"
        if not self.local_request() or self.headers.get("Origin") != origin:
            return self.send_json(403, {"error": "origin"})
        if self.path not in ("/api/schedule", "/api/leave"):
            return self.send_json(404, {"error": "not_found"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_BODY or self.headers.get_content_type() != "application/json":
                raise ValueError("Invalid request")
            data = json.loads(self.rfile.read(size))
            if self.path == "/api/leave" and isinstance(data, dict):
                return self.send_json(200, self.server.store.leave.change(data))
            if not isinstance(data, dict) or not isinstance(data.get("version"), str) or not (isinstance(data.get("shifts"), list) or isinstance(data.get("change"),dict)):
                raise ValueError("Invalid schedule")
            state = self.server.store.save(data["version"], data.get("shifts"), data.get("confirmed"), data.get("change"))
        except Overlap as error:
            return self.send_json(422, {"error": str(error), "version": error.version})
        except ValueError as error:
            if self.path == "/api/leave":
                return self.send_json(400, {"error": str(error)})
            return self.send_json(400, {"error": "invalid_schedule_or_personnel"})
        except OSError as error:
            self.log_error("Shared data unavailable: %s", error)
            return self.send_json(503, {"error": "share_unavailable"})
        return self.send_json(409 if state is None else 200, {"error": "version_conflict"} if state is None else state)


def make_server(data_dir):
    server = local_server(Handler)
    server.store = Store(data_dir)
    page = (ROOT / "index.html").read_text(encoding="utf-8")
    server.page = page.replace("</style>", "</style><style>" + (APP_ROOT / "ui.css").read_text(encoding="utf-8") + "</style>", 1).encode("utf-8")
    server.page = server.page.replace(b"</html>", b"<script>" + (ROOT.parent / "bridge.js").read_bytes() + b"</script></html>")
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
