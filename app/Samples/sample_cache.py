"""User-local read model. The shared append-only log remains authoritative."""
import copy
import hashlib
import json
import os
import sqlite3
import threading
import time
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from Samples.archive import pointer,base,combine,MARK
from Samples.stability96 import STAMP, deadline, replay


class SampleCache:
    def __init__(self, folder, store):
        self.store = store
        key = hashlib.sha256(os.path.normcase(str(store.root)).encode()).hexdigest()
        self.path = folder / ('samples-v1-' + key + '.sqlite3')
        self.lock = threading.Lock()
        self.done = threading.Event()
        self.busy = False
        self.generation = 0
        self.next_check = 0
        self.error = ''
        self.progress = ''
        self.online = False
        self.snapshot = None
        self.index = {}
        self.highest = 0
        self.state = {}
        self.reports = []
        self.persisted = False
        try:
            with closing(sqlite3.connect(self.path, timeout=.3)) as db:
                db.execute('CREATE TABLE IF NOT EXISTS snapshot(id INTEGER PRIMARY KEY, body TEXT)')
                row = db.execute('SELECT body FROM snapshot WHERE id=1').fetchone()
            if row:
                index, state, reports, stamp, self.highest = json.loads(row[0])
                view = self.view(state, reports, stamp)
                self.index, self.state, self.reports = index, state, reports
                self.snapshot = view
                self.persisted = True
        except sqlite3.DatabaseError as exc:
            if getattr(exc, 'sqlite_errorcode', None) in (sqlite3.SQLITE_CORRUPT,sqlite3.SQLITE_NOTADB):
                try:
                    self.path.rename(self.path.with_suffix(f'.bad-{time.time_ns()}'))
                    with closing(sqlite3.connect(self.path)) as db:
                        db.execute('CREATE TABLE snapshot(id INTEGER PRIMARY KEY, body TEXT)')
                except (OSError,sqlite3.Error):
                    pass
        except (ValueError,TypeError,KeyError,AttributeError):
            pass

    @staticmethod
    def view(state, reports, stamp):
        return ([(s, deadline(s)) for s in state.values()], reports, stamp)

    def invalidate(self):
        with self.lock:
            self.generation += 1
            self.online = False
            self.next_check = 0

    def get(self, force=False):
        with self.lock:
            if not self.busy and (force or time.monotonic() >= self.next_check):
                self.busy = True
                self.done.clear()
                self.progress = '正在核对共享记录'
                threading.Thread(target=self.sync, args=(self.generation,), daemon=True).start()
            wait = self.busy and (self.snapshot is None or self.online)
        if wait:
            self.done.wait(.25)
        with self.lock:
            rows, reports, stamp = self.snapshot or ([], [], '')
            status = dict(synced=stamp, syncing=self.busy, online=self.online and not self.busy,
                          error=self.error, progress=self.progress, ready=self.snapshot is not None)
            return rows, reports, status

    def manifest(self):
        self.store.root.stat()
        info=pointer(self.store)
        try:
            it = os.scandir(self.store.events)
        except FileNotFoundError:
            if self.index or info:
                raise OSError('共享操作记录目录缺失')
            return {}
        result = {}
        with it:
            for entry in it:
                if entry.name.lower().endswith('.json') and entry.is_file():
                    stat = entry.stat()
                    result[entry.name] = [stat.st_size, stat.st_mtime_ns]
        if pointer(self.store)!=info:raise OSError('快照切换中，请稍后重试')
        if info:
            if not (self.store.root/'样本状态快照'/(info['key']+'.json')).is_file():
                raise OSError('归档快照不可访问，暂时只读')
            result[MARK]=info['key']
        return result

    def sync(self, generation):
        try:
            files = self.manifest()
            if self.index and not files:
                raise OSError('共享记录为空，请核对目录')
            if self.snapshot is not None and files == self.index:
                state, reports = self.state, self.reports
                view = self.snapshot[:2] + (datetime.now().strftime(STAMP),)
            else:
                # An append can be replayed on the old state. A restore or replacement
                # requires a full replay, including the effects of removed records.
                incremental = files.get(MARK)==self.index.get(MARK) and all(files.get(name) == sig for name, sig in self.index.items())
                names = sorted(files.keys() - self.index.keys()) if incremental else sorted(files)
                events = []
                def read_one(name):
                    if name==MARK:return base(self.store,files[MARK])
                    e = json.loads((self.store.events / name).read_text(encoding='utf8'))
                    if not isinstance(e.get('seq'), int) or e.get('kind') not in ('import','complete','undo','edit'):
                        raise ValueError('操作记录格式错误')
                    return e
                with ThreadPoolExecutor(max_workers=3) as pool:
                    for start in range(0,len(names),64):
                        for e in pool.map(read_one,names[start:start+64]):
                            events.append(e)
                            self.progress = f'正在同步操作记录 {len(events)}/{len(names)}'
                events.sort(key=lambda e: (e['seq'],e['id']))
                if incremental and self.index and events and events[0]['seq'] <= self.highest:
                    events = sorted((read_one(n) for n in files),key=lambda e:(e["seq"],e["id"]))
                    incremental = False
                    if self.manifest() != files:
                        raise OSError('共享记录正在变化，稍后重试')
                if not incremental:
                    events=combine(events)
                if incremental:
                    state = self.state.copy()
                    touched = set()
                    for e in events:
                        p = e['payload']
                        if e['kind']=='import':
                            touched.update(row['bas'] for row in p['rows'])
                        else:
                            touched.add(p['bas'])
                    for bas in touched & state.keys():
                        state[bas] = copy.deepcopy(state[bas])
                    state, reports = replay(events, state, list(self.reports))
                else:
                    state, reports = replay(events)
                highest = max((e['seq'] for e in events), default=0)
                view = self.view(state, reports, datetime.now().strftime(STAMP))
                self.highest = highest
                self.persisted = False
            if not self.persisted:
                try:
                    body = json.dumps([files,state,reports,view[2],self.highest],ensure_ascii=False)
                    with closing(sqlite3.connect(self.path, timeout=.3)) as db, db:
                        db.execute('INSERT OR REPLACE INTO snapshot VALUES(1,?)',(body,))
                    self.persisted = True
                except sqlite3.Error:
                    pass
            with self.lock:
                self.index, self.state, self.reports = files, state, reports
                self.snapshot = view
                self.online = generation == self.generation
                self.error = ''
        except Exception as exc:
            with self.lock:
                self.online = False
                self.error = str(exc)
        finally:
            with self.lock:
                self.next_check = time.monotonic()+9 if generation==self.generation else 0
                self.busy = False
                self.done.set()
