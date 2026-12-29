"""Serve the shared-folder stability dashboard on the current Windows PC."""
import hashlib
import heapq
import json
import os
import tempfile
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from local_http import local_server
from Samples.sample_cache import SampleCache
from Samples.stability96 import STAMP, SharedStore, atomic_json, category, deadline, replay

ROOT = Path(__file__).resolve().parent
CONFIG = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "SampleStability96" / "config.json"
MAX_UPLOAD = 30 * 1024 * 1024
SCAN_INTERVAL = 30          # seconds between background scans of the Excel folders


class Dashboard:
    def __init__(self, config=CONFIG):
        self.config = config
        # Excel files already handled, persisted locally so a restart does not re-download
        # and re-hash every workbook on the share. Key: shared folder | file path.
        self.seen_path = config.parent / "seen-files.json"
        try:
            self.seen = json.loads(self.seen_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.seen = {}
        self.scan_lock = threading.Lock()
        self.scan_notes = {}        # shared folder -> notes from the last scan
        self.last_scan = {}         # shared folder -> time.monotonic() of the last scan
        self.replay_lock = threading.Lock()
        self.caches = {}

    def save_seen(self):
        try:
            atomic_json(self.seen_path, self.seen)
        except OSError:
            pass                    # cache only; next start simply rescans

    def scan(self, store, actor):
        """Import new or changed Excel files. Runs at most once at a time."""
        if not self.scan_lock.acquire(blocking=False):
            return
        try:
            shared = str(store.root)
            notes, changed = [], False
            for directory in (store.root, store.root / "待导入"):
                if not directory.is_dir():
                    continue
                with os.scandir(directory) as entries:
                    candidates = sorted(entries,key=lambda item:item.name.casefold())
                for entry in candidates:
                    path = Path(entry.path)
                    if path.name.startswith("~$") or path.suffix.lower() not in (".xlsx", ".xlsm") or not entry.is_file():
                        continue
                    key = shared + "|" + str(path)
                    try:
                        stat = entry.stat()
                        signature = [stat.st_size, stat.st_mtime_ns]
                        if time.time() - stat.st_mtime < 3:
                            continue
                        known = self.seen.get(key)
                        if known and known[:2] == signature:
                            if len(known) > 2:          # same unchanged file failed before
                                notes.append(f"{path.name}：{known[2]}")
                            continue
                        if store.import_file(path, actor):
                            self.cache(store).invalidate()
                        self.seen[key] = signature
                        changed = True
                    except ValueError as exc:           # content problem: remember, don't re-read
                        self.seen[key] = signature + [str(exc)]
                        changed = True
                        notes.append(f"{path.name}：{exc}")
                    except OSError as exc:              # transient: retry next scan
                        notes.append(f"{path.name}：{exc}")
            if changed:
                self.save_seen()
            self.scan_notes[shared] = notes
            self.last_scan[shared] = time.monotonic()
        finally:
            self.scan_lock.release()

    def scan_in_background(self, store, actor):
        threading.Thread(target=self._safe_scan, args=(store, actor), daemon=True).start()

    def _safe_scan(self, store, actor):
        try:
            self.scan(store, actor)
        except Exception as exc:
            self.scan_notes[str(store.root)] = [f"扫描失败：{exc}"]
            self.last_scan[str(store.root)] = time.monotonic()

    def settings(self):
        try:
            return json.loads(self.config.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}

    def configure(self, data):
        actor = data["actor"].strip()
        shared = Path(data["shared"].strip())
        if not actor or not shared.is_absolute() or not shared.is_dir():
            raise ValueError("请填写姓名或工号，并输入可访问的共享文件夹完整路径。")
        self.config.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(self.config, dict(actor=actor, shared=str(shared)))

    def connected(self):
        settings = self.settings()
        if not settings.get("shared"):
            raise ValueError("请在共享设置中连接样本目录。")
        if not settings.get("actor"):
            raise ValueError("请在共享设置中保存姓名。")
        return SharedStore(settings["shared"]), settings["actor"]

    def cache(self, store):
        key = os.path.normcase(str(store.root))
        with self.replay_lock:
            if key not in self.caches:
                self.caches[key] = SampleCache(self.config.parent, store)
            return self.caches[key]

    def current_samples(self, force=False):
        store, actor = self.connected()
        shared = str(store.root)
        samples, reports, status = self.cache(store).get(force)
        if status['online'] and time.monotonic()-self.last_scan.get(shared,-SCAN_INTERVAL)>=SCAN_INTERVAL:
            self.scan_in_background(store, actor)
        status['scanning'] = self.scan_lock.locked()
        return samples, list(self.scan_notes.get(shared, [])) + reports, status

    def upcoming(self, limit=4):
        samples, _, status = self.current_samples()
        if not status['ready']:
            return None, [], dict(sync=status)
        now = datetime.now()
        count = 0

        projects = set()
        pending = unidentified = 0

        def candidates():
            nonlocal count, pending, unidentified
            for sample, due in samples:
                if category(sample, now, due=due) != 'active':
                    continue
                pending += 1
                project = (sample.get('project') or '').strip().casefold()
                if project:
                    projects.add(project)
                else:
                    unidentified += 1
                seconds = (due - now).total_seconds()
                if 0 < seconds <= 86400:
                    count += 1
                    yield seconds, sample, due

        nearest = heapq.nsmallest(limit, candidates(), key=lambda item: item[0])
        rows = [dict(project=sample.get('project'), due=due.strftime(STAMP))
                for _, sample, due in nearest]
        return count, rows, dict(samples=pending, projects=len(projects), unidentified=unidentified, sync=status)

    def samples(self, force=False):
        samples, reports, status = self.current_samples(force)
        now = datetime.now()
        rows = []
        for sample, due in samples:
            rows.append(dict(sample, state=category(sample, now, due=due),
                             due=due.strftime(STAMP) if due else "",
                             seconds=int((due - now).total_seconds()) if due else None))
        return dict(rows=rows, reports=reports, **status)

    def upload(self, name, body):
        store, actor = self.connected()
        name = Path(name).name
        source = Path(name)
        if source.suffix.lower() not in (".xlsx", ".xlsm"):
            raise ValueError("请选择 .xlsx 或 .xlsm 文件。")
        if not store.root.is_dir():
            raise OSError("共享文件夹不可访问。")
        directory = store.root / "待导入"
        directory.mkdir(exist_ok=True)
        digest = hashlib.sha256(body).hexdigest()[:12]
        target = directory / f"{source.stem}-{digest}{source.suffix.lower()}"
        fd, temp = tempfile.mkstemp(dir=directory, suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(body)
            if not target.exists():
                os.replace(temp, target)
        finally:
            Path(temp).unlink(missing_ok=True)
        result = store.import_file(target, actor)
        self.cache(store).invalidate()
        return result

    def action(self, data):
        store, actor = self.connected()
        kind = data["kind"]
        if kind not in ("complete", "undo", "edit"):
            raise ValueError("不支持的操作。")
        value = None
        if kind == "edit":
            project, stamp = data["project"].strip(), data["collected"].strip()
            parsed = datetime.fromisoformat(stamp)
            if not project or ":" not in stamp or parsed.tzinfo is not None:
                raise ValueError("请填写项目号及完整的当地采样时间。")
            value = dict(project=project, collected=parsed.strftime(STAMP))
        store.action(kind, data["bas"], actor, data["expected"], value)
        self.cache(store).invalidate()


class Handler(BaseHTTPRequestHandler):
    def response(self, code, data, content_type="application/json; charset=utf-8"):
        body = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def dispatch(self, write=False):
        host = f"127.0.0.1:{self.server.server_port}"
        if self.headers.get("Host") != host or (write and self.headers.get("Origin") != f"http://{host}"):
            return self.response(403, {"error": "请求来源无效。"})
        app = self.server.dashboard
        try:
            if not write:
                if self.path == "/":
                    return self.response(200, self.server.page, "text/html; charset=utf-8")
                if self.path == "/api/settings":
                    return self.response(200, app.settings())
                if self.path in ("/api/samples","/api/samples?refresh=1"):
                    return self.response(200, app.samples(self.path.endswith("=1")))
            else:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= MAX_UPLOAD:
                    raise ValueError("请求为空或文件超过 30 MB。")
                body = self.rfile.read(size)
                if self.path == "/api/upload":
                    from urllib.parse import unquote
                    result = app.upload(unquote(self.headers.get("X-Filename", "")), body)
                    return self.response(200, {"imported": result[0] if result else 0})
                data = json.loads(body)
                if self.path == "/api/browse":
                    from folder_picker import choose
                    return self.response(200, {"path": choose(str(data.get("initial", "")))})
                if self.path == "/api/settings":
                    app.configure(data)
                    return self.response(200, {"ok": True})
                if self.path == "/api/action":
                    app.action(data)
                    return self.response(200, {"ok": True})
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            return self.response(400, {"error": str(exc)})
        except OSError as exc:
            return self.response(503, {"error": str(exc)})
        except Exception as exc:
            return self.response(500, {"error": str(exc)})
        return self.response(404, {"error": "页面不存在。"})

    def do_GET(self):
        self.dispatch()

    def do_POST(self):
        self.dispatch(write=True)


def make_server(config=CONFIG):
    server = local_server(Handler)
    server.dashboard = Dashboard(config)
    server.page = (ROOT / "web.html").read_text(encoding="utf-8").replace("</style>", "</style><style>" + (ROOT.parent / "ui.css").read_text(encoding="utf-8") + "</style>", 1).encode("utf-8")
    server.page = server.page.replace(b"</html>", b"<script>" + (ROOT.parent / "bridge.js").read_bytes() + b"</script></html>")
    return server


if __name__ == "__main__":
    with make_server() as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"Sample Stability 96h: {url}", flush=True)
        print("Keep this window open while using the dashboard.", flush=True)
        webbrowser.open(url)
        server.serve_forever()
