"""Monthly compaction of the append-only log, enabled once per shared data root."""
from datetime import date, datetime
from pathlib import Path
import hashlib
import json
import re
import threading
from shared_storage import atomic_json, file_lock

MARK = '@snapshot'


def pointer(store):
    root = store.root / '样本状态快照'
    try:
        return json.loads((root/'current.json').read_text(encoding='utf8'))
    except FileNotFoundError:
        if (store.meta/'归档已启用').exists():
            raise OSError('缺失归档索引，请恢复样本状态快照')
        return None


def base(store, key):
    if not re.fullmatch('[0-9a-f]{64}',key):
        raise ValueError('快照索引无效')
    raw = (store.root/'样本状态快照'/(key+'.json')).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=key:
        raise ValueError('样本快照校验失败，请恢复备份')
    return json.loads(raw)


def combine(events):
    snapshots = [e for e in events if e['kind']=='snapshot']
    if not snapshots:
        return sorted(events,key=lambda e:(e['seq'],e['id']))
    first, = snapshots
    covered = set(first['payload']['ids'])
    tail = [e for e in events if e is not first and e['id'] not in covered]
    if any(e['seq']<=first['seq'] for e in tail):
        raise ValueError('操作序号与归档冲突，请核对客户端版本')
    return [first]+sorted(tail,key=lambda e:(e['seq'],e['id']))


def finish_moves(store, snap):
    # On an interrupted move, the committed snapshot already covers duplicates.
    for filename, month, digest in snap['payload']['moves']:
        if Path(filename).name!=filename or not re.fullmatch(r'\d{4}-\d{2}',month):
            raise ValueError('归档路径无效')
        src = store.events/filename
        dest = store.root/'历史归档'/month/filename
        if not src.exists():
            if not dest.is_file():
                raise OSError('归档原始记录缺失：'+filename)
            continue
        dest.parent.mkdir(parents=True,exist_ok=True)
        if dest.exists() or hashlib.sha256(src.read_bytes()).hexdigest()!=digest:
            raise OSError('记录发生变化，已停止归档：'+filename)
        src.rename(dest)


def compact(store, month=None, enable=False):
    from Samples.stability96 import replay
    month = month or date.today().strftime('%Y-%m')
    folder = store.root/'样本状态快照'
    if not store.root.is_dir():
        raise OSError('共享盘未连接')
    if not enable and not pointer(store):
        return '未启用'
    with file_lock(store.meta/'monthly.lock',timeout=2):
        old = pointer(store)
        if old and old.get('moving'):
            finish_moves(store,base(store,old['key']))
            old['moving']=False
            atomic_json(folder/'current.json',old)
        if old and old['month']>=month:
            return old['status']
        events=store.read_events()
        previous=events[:1] if events and events[0]['kind']=='snapshot' else []
        batch=[]
        moves=[]
        for e in events[len(previous):]:
            period=datetime.fromisoformat(e['at']).strftime('%Y-%m')
            if period>=month:
                break
            name=e['id']+'.json'
            if Path(name).name!=name:
                raise ValueError('操作记录名称无效')
            raw=(store.events/name).read_bytes()
            if json.loads(raw)!=e:
                raise ValueError('记录已变化，暂停归档')
            moves.append([name,period,hashlib.sha256(raw).hexdigest()])
            batch.append(e)
        state,reports=replay(previous+batch)
        ids=(list(previous[0]['payload']['ids']) if previous else [])+[e['id'] for e in batch]
        seq=(previous+batch)[-1]['seq'] if previous or batch else 0
        snap=dict(kind='snapshot',seq=seq,id=MARK,payload=dict(state=state,reports=reports,ids=ids,moves=moves))
        if replay([snap]+events[len(previous)+len(batch):])!=replay(events):
            raise ValueError('归档前后样本状态不一致')
        folder.mkdir(exist_ok=True)
        stage=folder/'pending.tmp'
        atomic_json(stage,snap)
        raw=stage.read_bytes()
        key=hashlib.sha256(raw).hexdigest()
        path=folder/(key+'.json')
        if not path.exists():
            stage.rename(path)
        if base(store,key)!=snap:
            raise ValueError('快照校验失败')
        status=f'{month} · 已归档 {len(ids)} 条历史记录'
        info=dict(month=month,key=key,moving=True,status=status)
        with store.lock():
            atomic_json(folder/'current.json',info)
            (store.meta/'归档已启用').touch()
        finish_moves(store,snap)
        info['moving']=False
        atomic_json(folder/'current.json',info)
        return status


class Maintenance:
    def __init__(self,root):
        from Samples.stability96 import SharedStore
        self.store=SharedStore(root/'Samples')
        self.status='等待检查'
        self.busy=threading.Lock()

    def start(self,enable=False):
        if not self.busy.acquire(False):
            return
        self.status='正在检查快照及归档…'
        def run():
            try:
                self.status=compact(self.store,enable=enable)
            except Exception as exc:
                self.status='归档未完成：'+str(exc)
            finally:
                self.busy.release()
        threading.Thread(target=run,daemon=False).start()
