"""Shared-folder daily workload records and the FACS project list.

Data lives in workload.json in the Team Tasks shared folder and is written under the same
file lock as team tasks / inventory. Display reads take no lock and reuse the last parsed
copy while the file is unchanged; every write re-reads the file under the lock.
"""
import copy
import json
import re
import uuid
from datetime import date, datetime
from pathlib import Path

from shared_storage import atomic_json, cached_json
from people import ADMIN

FILE = 'workload.json'
EMPTY = {'schema': 1, 'admins': [], 'next_temp': 1, 'projects': [], 'entries': []}
FORMAL = re.compile(r'^\d{6}-\d{6}-F(SA|MV|MD)(-[A-Z]+)?( .+)?$')
TYPES = ('SA', 'MV', 'MD', 'Archive', '其他')
STATUSES = ('formal', 'temp', 'internal')
PROJECT_FIELDS = ('code', 'customer', 'contract', 'clinical', 'pi', 'analyte', 'type', 'glp',
                  'sample_type', 'panels', 'priority', 'pm', 'comment')
ENTRY_FIELDS = ('date', 'project', 'operator', 'run', 'samples', 'workload', 'failed', 'note')

def normalize_run(value):
    """'run49' / '49' / 'Run 37、38' / 'Run ' → 'Run 49' / 'Run 49' / 'Run 37/38' / ''."""
    text = re.sub(r'\s+', ' ', str(value or '')).strip()
    text = re.sub(r'^run\s*', '', text, flags=re.I).strip()
    if not text:
        return ''
    text = re.sub(r'\s*[、,，/;；]\s*', '/', text)
    text = re.sub(r'\s*[-–~～]\s*', '-', text)
    if len(text) > 40:
        raise ValueError('Run 号过长。')
    return 'Run ' + text


def type_from_code(code):
    m = FORMAL.match(code or '')
    return {'SA': 'SA', 'MV': 'MV', 'MD': 'MD'}[m.group(1)] if m else ''


def number(value, field, low, high, allow_blank=False):
    if value in (None, '') and allow_blank:
        return ''
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError(f'{field}必须是数字。')
    if not low <= value <= high:
        raise ValueError(f'{field}应在 {low:g}–{high:g} 之间。')
    return int(value) if value.is_integer() else round(value, 2)


def text(value, limit=200):
    value = re.sub(r'\s+', ' ', str(value or '')).strip()
    if len(value) > limit:
        raise ValueError('内容过长。')
    return value


class Workload:
    def __init__(self, tasks):
        self.tasks = tasks          # shared folder, actor and lock come from Team Tasks settings

    # ---------- storage ----------
    def path(self, store):
        return store.directory / FILE

    def read(self, store):
        try:
            return json.loads(self.path(store).read_text(encoding='utf-8'))
        except FileNotFoundError:
            return copy.deepcopy(EMPTY)

    def snapshot(self, store):
        def locked_read():
            with store.locked():
                return self.read(store)
        return cached_json(self.path(store), EMPTY, locked_read)

    # ---------- reads ----------
    def people(self):
        try:
            return [p['name'] for p in self.tasks.people.active('Analyst')]
        except Exception:
            return []

    def listing(self, state=None):
        if state is None:
            state = self.snapshot(self.tasks.store())
        roster = self.tasks.people.snapshot()
        analysts = [p['name'] for p in roster.active('Analyst')]
        actor = roster.canonical(self.tasks.settings().get('actor', ''))
        projects = [{k: v for k, v in p.items() if k != 'history'} for p in state['projects'] if not p.get('archived')]
        entries = [{k: v for k, v in e.items() if k != 'history'} for e in state['entries'] if not e.get('deleted')]
        for project in projects:
            project['pi'] = ' / '.join(dict.fromkeys(roster.canonical(v, 'PI')
                for v in re.split(r'\s*/\s*', project.get('pi', '')) if v))
        for entry in entries:
            entry['operator'] = roster.canonical(entry.get('operator', ''), 'Analyst')
        operators = sorted(set(analysts) | {e['operator'] for e in entries if e['operator']})
        pis = [p['name'] for p in roster.active('PI')]
        return dict(today=date.today().isoformat(), actor=actor, admins=[ADMIN],
                    is_admin=actor == ADMIN, operators=operators, analysts=analysts, pis=pis, types=TYPES,
                    projects=projects, entries=entries)

    def history(self, data):
        state = self.snapshot(self.tasks.store())
        pool = state['projects'] if data.get('type') == 'project' else state['entries']
        record = next((r for r in pool if r['id'] == data['id']), None)
        return {'history': record.get('history', []) if record else []}

    # ---------- writes ----------
    def clean_entry(self, data, state):
        entry = {}
        try:
            entry['date'] = date.fromisoformat(str(data.get('date', ''))).isoformat()
        except ValueError:
            raise ValueError('日期无效。')
        project = next((p for p in state['projects'] if p['id'] == data.get('project') and not p.get('archived')), None)
        if not project:
            raise ValueError('请选择项目；找不到时可先新建临时项目。')
        entry['project'] = project['id']
        entry['operator'] = self.tasks.people.canonical(text(data.get('operator'), 80), 'Analyst', True)
        active = set(self.people())
        if entry['operator'] not in active:
            raise ValueError('请选择 People 中在职的 Analyst。')
        entry['run'] = normalize_run(data.get('run'))
        entry['samples'] = number(data.get('samples'), '样本数', 0, 1000, allow_blank=True)
        entry['workload'] = number(data.get('workload'), 'Workload', 0, 100)
        entry['failed'] = text(data.get('failed'), 200)
        entry['note'] = text(data.get('note'), 500)
        return entry

    def clean_project(self, data, admin, current=None):
        project = {f: text(data.get(f), 500 if f == 'comment' else 200) for f in PROJECT_FIELDS if f not in ('panels', 'pi')}
        raw_pis = data.get('pi', [])
        if isinstance(raw_pis, str):
            raw_pis = re.split(r'\s*(?:/|,|，|、|;|；)\s*', raw_pis) if raw_pis else []
        selected = []
        for value in raw_pis:
            name = self.tasks.people.canonical(value, 'PI', True)
            if name not in selected:
                selected.append(name)
        allowed = {p['name'] for p in self.tasks.people.active('PI')}
        old = set(re.split(r'\s*/\s*', (current or {}).get('pi', ''))) - {''}
        if any(name not in allowed and name not in old for name in selected):
            raise ValueError('请选择 People 中在职的 PI。')
        project['pi'] = ' / '.join(selected)
        project['panels'] = number(data.get('panels'), 'Panel数', 0, 50, allow_blank=True)
        if project['type'] and project['type'] not in TYPES:
            raise ValueError('项目类型无效。')
        status = data.get('status') or (current or {}).get('status') or 'temp'
        if status not in STATUSES:
            raise ValueError('项目状态无效。')
        if status == 'formal':
            if not FORMAL.match(project['code']):
                raise ValueError('正式项目的 BAS 号格式应为 123456-654321-FSA（可带 -HGR 等后缀）。')
            if not admin and (not current or current.get('status') != 'formal' or current.get('code') != project['code']):
                raise ValueError('新建正式项目、转为正式或修改 BAS 号需要管理员。')
        elif not project['code']:
            raise ValueError('请填写项目名称。')
        if current and current.get('status') == 'formal' and status != 'formal' and not admin:
            raise ValueError('修改正式项目状态需要管理员。')
        project['status'] = status
        if not project['type']:
            project['type'] = type_from_code(project['code'])
        return project

    def action(self, data):
        store = self.tasks.store()
        actor = self.tasks.people.canonical(self.tasks.settings().get('actor', ''), required=True)
        if not actor:
            raise ValueError('请先在 Team Tasks 的共享设置里填写姓名。')
        now = datetime.now().astimezone().isoformat(timespec='seconds')
        kind = data.get('kind')
        with store.locked():
            state = self.read(store)
            state['admins'] = [ADMIN]
            admin = actor == ADMIN

            def find(pool, rid, revision=None):
                record = next((r for r in state[pool] if r['id'] == rid), None)
                if not record or (revision is not None and record['revision'] != revision):
                    raise ValueError('记录已被其他人更新，请刷新后再操作。')
                return record

            def log(record, what, changes=None):
                record.setdefault('history', []).append(dict(actor=actor, at=now, kind=what, changes=changes or {}))

            def diff(record, new):
                changes = {}
                for k, v in new.items():
                    if record.get(k, '') != v:
                        changes[k] = [record.get(k, ''), v]
                        record[k] = v
                return changes

            if kind == 'entry_create':
                entry = self.clean_entry(data, state)
                entry.update(id=uuid.uuid4().hex, revision=1, created_by=actor, created_at=now)
                log(entry, 'create')
                state['entries'].append(entry)
            elif kind == 'entry_update':
                entry = find('entries', data.get('id'), data.get('revision'))
                changes = diff(entry, self.clean_entry(data, state))
                entry['revision'] += 1
                log(entry, 'update', changes)
            elif kind == 'entry_delete':
                entry = find('entries', data.get('id'), data.get('revision'))
                entry.update(deleted=True, revision=entry['revision'] + 1)
                log(entry, 'delete')
            elif kind == 'project_create':
                project = self.clean_project(data, admin)
                if project['status'] == 'temp' and not data.get('code'):
                    raise ValueError('请填写项目名称。')
                self.check_duplicate(state, project)
                project.update(id=uuid.uuid4().hex, revision=1, archived=False, created_by=actor, created_at=now)
                if project['status'] == 'temp':
                    project['temp_no'] = 'TMP-%04d' % state.get('next_temp', 1)
                    state['next_temp'] = state.get('next_temp', 1) + 1
                log(project, 'create')
                state['projects'].append(project)
            elif kind == 'project_update':
                project = find('projects', data.get('id'), data.get('revision'))
                new = self.clean_project(data, admin, project)
                self.check_duplicate(state, new, project['id'])
                changes = diff(project, new)
                project['revision'] += 1
                log(project, 'formalize' if changes.get('status', [''])[-1] == 'formal' else 'update', changes)
            elif kind == 'project_merge':
                if not admin:
                    raise ValueError('合并项目需要管理员。')
                source = find('projects', data.get('id'), data.get('revision'))
                target = find('projects', data.get('into'))
                if source['id'] == target['id'] or target.get('archived'):
                    raise ValueError('请选择另一个有效项目。')
                moved = 0
                for entry in state['entries']:
                    if entry['project'] == source['id']:
                        entry['project'] = target['id']
                        entry['revision'] += 1
                        log(entry, 'merge', {'project': [source['id'], target['id']]})
                        moved += 1
                source.update(archived=True, merged_into=target['id'], revision=source['revision'] + 1)
                log(source, 'merge', {'into': target['code'], 'entries': moved})
                log(target, 'merge', {'from': source['code'], 'entries': moved})
            elif kind == 'project_archive':
                if not admin:
                    raise ValueError('停用项目需要管理员。')
                project = find('projects', data.get('id'), data.get('revision'))
                if any(e['project'] == project['id'] and not e.get('deleted') for e in state['entries']):
                    raise ValueError('该项目已有工作量记录，请改用“合并”。')
                project.update(archived=True, revision=project['revision'] + 1)
                log(project, 'archive')
            elif kind == 'admins_set':
                raise ValueError('管理员固定为 Guibin Huang，请在 People 中管理人员。')
            else:
                raise ValueError('操作无效。')
            atomic_json(self.path(store), state)
        return self.listing(state)

    @staticmethod
    def check_duplicate(state, project, own_id=None):
        if project['status'] != 'formal':
            return
        for other in state['projects']:
            if other['id'] != own_id and not other.get('archived') and other['status'] == 'formal' \
                    and other['code'].lower() == project['code'].lower():
                raise ValueError(f'BAS 号 {project["code"]} 已存在；如是同一项目请用“合并”。')
