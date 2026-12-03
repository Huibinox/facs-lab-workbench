"""Local services for the Assay and PDF workbench pages."""
import copy
import zipfile
from concurrent.futures import Future, ThreadPoolExecutor
import importlib.util
import os
import sys
import threading
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from folder_picker import choose

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "Assay"))
from assay_metadata import saved_word_pages
CONFIG = Path(os.environ.get("LOCALAPPDATA", str(ROOT))) / "AssayFileLibrary" / "settings.json"
from storage import Library, atomic_json, PATTERN
from naming import validate_name
from assay_organizer import Organizer, word_metadata

spec = importlib.util.spec_from_file_location("workbench_pdf", ROOT / "PDF" / "pdf_batch_print.py")
pdf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pdf)


def directory(value):
    path = Path(value.strip())
    if not path.is_absolute() or not path.is_dir():
        raise ValueError("请选择可访问的文件夹。")
    return path


class Assay:
    def __init__(self):
        self.organizer = Organizer()
        self.metadata_cache = {}
        self.metadata_lock = threading.Lock()
        self.listing_lock = threading.Lock()
        self.listing_request = None

    def settings(self):
        import json
        try:
            return json.loads(CONFIG.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}

    def library(self):
        return Library(directory(self.settings().get("library", "")))

    def settings_save(self, data):
        path = directory(data["library"])
        Library(path)
        CONFIG.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(CONFIG, {"library":str(path)})
        return {"ok":True}

    def listing(self):
        settings = self.settings()
        key = settings.get("library", "")
        # Overlapping refreshes of the same library share one in-flight scan.
        with self.listing_lock:
            request = self.listing_request
            leader = request is None or request[0] != key or request[1].done()
            if leader:
                request = (key, Future())
                self.listing_request = request
        if leader:
            try:
                request[1].set_result(self.scan_listing(settings))
            except Exception as error:
                request[1].set_exception(error)
        return copy.deepcopy(request[1].result())

    def scan_listing(self, settings):
        path = settings.get("library", "")
        if not path:
            return {"library": "", "projects": []}
        library = Library(directory(path))
        with ThreadPoolExecutor(max_workers=4, thread_name_prefix="assay-read") as workers:
            projects = library.list_projects(cached=True, executor=workers)
            sources = list(dict.fromkeys(record["source"]
                           for project in projects for record in project["records"]))
            metadata = dict(zip(sources, workers.map(
                lambda source: self.inspect_source(library, source), sources)))
        for project in projects:
            for record in project["records"]:
                details = metadata[record["source"]]
                record.update({k: v for k, v in details.items() if k != "expiry"})
                if not details["missing"]:
                    record["expiry"] = record.get("expiry") or details["expiry"]
        return {"library": path, "projects": projects}

    def inspect_source(self, library, source):
        try:
            path = library.resolve(source)
            stat = path.stat()
            signature = f"{stat.st_mtime_ns}:{stat.st_size}"
            key = str(path)
            with self.metadata_lock:
                cached = self.metadata_cache.get(key)
            if cached and cached[0] == signature:
                pages, expiry = cached[1:]
            else:
                pages, expiry = None, None
                cacheable = True
                if path.suffix.lower() == ".docx":
                    try:
                        # Pages and expiry share one Word archive read.
                        with zipfile.ZipFile(path) as doc:
                            pages = saved_word_pages(path, archive=doc)
                            try:
                                _, evidence, _ = word_metadata(path, archive=doc)
                                expiry = min((e["date"] for e in evidence), default=None)
                            except Exception:
                                expiry = None
                    except OSError:
                        cacheable = False
                    except (ValueError, zipfile.BadZipFile, RuntimeError):
                        pass
                after = path.stat()
                unchanged = (stat.st_mtime_ns, stat.st_size) == (after.st_mtime_ns, after.st_size)
                if cacheable and unchanged:
                    with self.metadata_lock:
                        self.metadata_cache[key] = (signature, pages, expiry)
            return dict(
                updated=datetime.fromtimestamp(stat.st_mtime, timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M"),
                pages=pages, expiry=expiry, file_signature=signature, missing=False)
        except OSError:
            return dict(pages=None, missing=True, file_signature=None)

    def action(self, data):
        import re
        library = self.library()
        kind = data["kind"]
        if kind == "classic":
            import subprocess
            subprocess.Popen([sys.executable,str(ROOT / "Assay" / "app.py")],
                             creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            return {"ok":True}
        if kind == "recycle":
            return {"items": library.recycle_items()}
        project = data["project"].strip().upper()
        if not re.fullmatch(PATTERN, project):
            raise ValueError("项目号格式不正确。")
        if kind == "create":
            library.create(project)
        elif kind == "expiry":
            value = data["expiry"]
            library.set_expiry(project, date.fromisoformat(value).isoformat() if value else None,
                               data["revision"])
        elif kind == "delete":
            library.delete_record(project, data["id"], data["version"])
        elif kind == "rename_project":
            library.rename_project(project, data["target_project"].strip().upper(), data["revision"])
        elif kind == "edit":
            target = data["target_project"].strip().upper()
            if not re.fullmatch(PATTERN, target):
                raise ValueError("目标项目号格式不正确。")
            library.edit_record(project, data["id"], data["version"], target, data["name"].strip())
        elif kind == "restore":
            library.restore(project, data.get("token"), data.get("revision"))
        elif kind in ("open", "print"):
            record = next((r for r in library.load(project)["records"] if r["id"] == data["id"]), None)
            if record is None:
                raise ValueError("记录已不存在，请刷新。")
            path = library.resolve(record["source"])
            if not path.is_file():
                raise OSError("找不到对应的 Word 文件。")
            if kind == "print":
                import shutil
                import tempfile
                with library.lock(project):
                    current = next((r for r in library.load(project)['records'] if r['id']==data['id']),None)
                    stat = path.stat()
                    signature = f'{stat.st_mtime_ns}:{stat.st_size}'
                    if not current or current['version'] != data.get('version') or signature != data.get('file_signature'):
                        raise ValueError('文件已更新，请刷新列表并重新确认打印。')
                    local = Path(tempfile.mkdtemp(prefix='facs-word-print-')) / path.name
                    shutil.copyfile(path, local)
                    after = path.stat()
                    if signature != f'{after.st_mtime_ns}:{after.st_size}':
                        raise ValueError('复制期间文件已更新，请刷新后重试。')
                os.startfile(str(local), 'print')
            else:
                os.startfile(str(path))
        elif kind == "import":
            from folder_picker import choose_word
            name = validate_name(data["name"].strip())
            if not re.fullmatch(r'(?:SA|Qualification)(?:_[^<>:"/\\|?*\x00-\x1f]+)?', name) or name.endswith("."):
                raise ValueError("记录名须为 SA 或 Qualification，可加下划线和说明。")
            value = choose_word()
            if not value:
                return {"ok":True,"cancelled":True}
            source = Path(value)
            if source.suffix.lower() not in (".docx",".doc"):
                raise ValueError("请选择 Word 文件。")
            library.commit_record(project, uuid.uuid4().hex, name, source, saved_word_pages(source),
                                  datetime.now().strftime("%Y-%m-%d %H:%M"), live=True, incoming=source)
        else:
            raise ValueError("不支持的操作。")
        return {"ok":True}


class PdfQueue:
    def __init__(self):
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.rows = []
        self.running = False
        self.message = ""
        self.scan_id = 0
        self.waiting = None
        self.advance = threading.Event()

    def state(self):
        with self.lock:
            return {"rows":[dict(row) for row in self.rows],"running":self.running,
                    "message":self.message,"scan":self.scan_id,
                    "waiting":dict(self.waiting) if self.waiting else None}

    def proceed(self, data):
        with self.lock:
            if not self.running or not self.waiting or data.get("token") != self.waiting["token"]:
                raise ValueError("当前文件已变化，请等待页面刷新。")
            self.waiting = None
            self.advance.set()
        return self.state()

    def wait_for_user(self, row, stage, message):
        with self.lock:
            self.advance.clear()
            self.waiting = {"token":uuid.uuid4().hex,"name":row["name"],
                            "stage":stage,"message":message}
            row["status"] = message
        while not self.stop.is_set():
            if self.advance.wait(.1):
                return not self.stop.is_set()
        return False

    def scan(self, data):
        path = directory(data["folder"])
        with self.lock:
            if self.running:
                raise ValueError("请等当前操作结束。")
            files, errors = pdf.scan_folders([str(path)], bool(data.get("recursive")))
            self.rows = [{"id":i,"path":filename,"name":Path(filename).name,"status":"待处理"}
                         for i,filename in enumerate(files)]
            self.message = f"找到 {len(files)} 份 PDF" + (f"，{len(errors)} 个目录无法读取" if errors else "")
            self.scan_id += 1
        return self.state()

    def start(self, data):
        mode = data["mode"]
        if mode not in ("check","print","review"):
            raise ValueError("不支持的处理方式。")
        with self.lock:
            if self.running or data["scan"] != self.scan_id:
                raise ValueError("列表已变化或正在处理，请刷新后重新选择。")
            ids = set(data["ids"])
            batch = [row for row in self.rows if row["id"] in ids]
            if not batch:
                raise ValueError("请至少选择一份 PDF。")
            printer = pdf.default_printer() if mode == "print" else None
            if mode == "print" and data.get("printer") != printer:
                raise ValueError("默认打印机已变化，请重新确认。")
            self.running = True
            self.stop.clear()
            self.waiting = None
            threading.Thread(target=self.run,args=(batch,printer,mode,bool(data.get("manual",True)),bool(data.get("auto_close",False))),daemon=True).start()
        return self.state()

    def run(self, batch, printer, mode="check", manual=True, auto_close=False):
        completed = 0
        failed = False
        try:
            for row in batch:
                if self.stop.is_set():
                    break
                with self.lock:
                    row["status"] = "正在处理…"
                    self.message = f"{completed + 1}/{len(batch)} · {row['name']}"
                try:
                    with open(row["path"],"rb") as f:
                        if b"%PDF-" not in f.read(1024):
                            raise OSError("未找到 PDF 文件头")
                    if mode == "review" or (printer and manual):
                        os.startfile(row["path"])
                        stage = "ready" if printer else "closed"
                        message = "请在 PDF 阅读器中核对当前文件，再确认开始打印。" if printer else "请逐页检查；手动关闭当前 PDF 后点击继续。"
                        if not self.wait_for_user(row,stage,message):
                            with self.lock:
                                row["status"] = "已停止，未提交打印"
                            break
                    job = pdf.submit_and_confirm(row["path"], printer, self.stop, lambda: None) if printer else None
                    if printer and job is None:
                        with self.lock:
                            row["status"] = "已停止"
                        break
                    with self.lock:
                        row["status"] = f"已入队 #{job}" if printer else ("已人工检查" if mode == "review" else "可读取（文件头检查）")
                    completed += 1
                    if printer and manual:
                        if not self.wait_for_user(row,"closed",f"已入队 #{job}。确认当前文件处理完成，手动关闭 PDF 后点击继续。"):
                            with self.lock:
                                row["status"] = f"已入队 #{job}，后续已停止"
                            break
                        with self.lock:
                            row["status"] = f"已入队 #{job} · 已确认关闭"
                    elif printer and auto_close:
                        with self.lock:
                            row["status"] = f"已入队 #{job} · 等待队列处理后关闭"
                        while not self.stop.is_set() and job in pdf.queue_jobs(printer):
                            self.stop.wait(.5)
                        if self.stop.is_set():
                            with self.lock:
                                row["status"] = f"已入队 #{job} · 已停止自动关闭"
                            break
                        # Close only this document, never all Acrobat windows.
                        pdf.send_acrobat_command(pdf.acrobat_file_command("FileClose",row["path"]))
                        with self.lock:
                            row["status"] = f"已入队 #{job} · 已发送关闭命令"
                except Exception as error:
                    failed = True
                    with self.lock:
                        row["status"] = str(error)
                    if printer:
                        break
        finally:
            with self.lock:
                self.running = False
                self.waiting = None
                outcome = "已停止" if self.stop.is_set() else ("处理结束，存在失败" if failed else "处理完成")
                self.message = f"{outcome} · 完成 {completed} / {len(batch)} 份。" + ("入队不代表已打印完成，请查看实际打印结果。" if printer else "")
