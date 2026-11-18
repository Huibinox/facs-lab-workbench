"""Shared-folder tasks, serialized with the schedule's Windows file lock."""
import json
import os
import uuid
from datetime import date, datetime
from pathlib import Path

from stability96 import atomic_json


class TeamTasks:
    def __init__(self, schedule):
        self.schedule = schedule
        self.config = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'FACS Lab Workbench' / 'tasks.json'

    def settings(self):
        try:
            return json.loads(self.config.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return {'folder': '', 'actor': ''}

    def configure(self, data):
        folder = Path(data['folder'].strip())
        actor = data['actor'].strip()
        if not folder.is_absolute() or not folder.is_dir() or not actor or len(actor) > 80:
            raise ValueError('请选择可访问的共享文件夹，并填写姓名。')
        self.config.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(self.config, {'folder': str(folder), 'actor': actor})
        return self.listing()

    def store(self):
        settings = self.settings()
        folder = settings.get('folder', '')
        if not folder or not settings.get('actor') or not Path(folder).is_dir():
            raise ValueError('请先设置姓名和共享文件夹。')
        return type(self.schedule.store)(Path(folder))

    def read(self, store):
        path = store.directory / 'team-tasks.json'
        try:
            return json.loads(path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return {'schema': 1, 'tasks': []}

    def listing(self):
        settings = self.settings()
        people = self.schedule.store.personnel()
        names = sorted({p['name'] for group in people.values() for p in group if p.get('active', True)})
        assignees = names + ['General']
        tasks = []
        if settings.get('folder'):
            store = self.store()
            with store.locked():
                tasks = self.read(store)['tasks']
        return dict(settings=settings, people=names, assignees=assignees, tasks=tasks)

    def action(self, data):
        store = self.store()
        actor = self.settings()['actor']
        now = datetime.now().astimezone().isoformat(timespec='seconds')
        with store.locked():
            state = self.read(store)
            if data['kind'] == 'create':
                title = data['title'].strip()
                note = data.get('note', '').strip()
                assignee = data['assignee']
                allowed = {p['name'] for group in self.schedule.store.personnel().values() for p in group if p.get('active', True)} | {'General'}
                if not title or len(title) > 200 or len(note) > 2000 or assignee not in allowed:
                    raise ValueError('请填写事项，并选择人员或 General。')
                due = data.get('due', '')
                if due:
                    due = date.fromisoformat(due).isoformat()
                state['tasks'].append(dict(id=uuid.uuid4().hex, title=title, note=note,
                    creator=actor, assignee=assignee, due=due, created=now,
                    completed=False, completed_by='', completed_at='', revision=1, history=[]))
            elif data['kind'] == 'complete':
                task = next((t for t in state['tasks'] if t['id'] == data['id']), None)
                if not task or task['revision'] != data['revision']:
                    raise ValueError('事项已被其他人更新，请刷新后再操作。')
                completed = data['completed']
                if not isinstance(completed, bool):
                    raise ValueError('状态无效。')
                task.update(completed=completed, completed_by=actor if completed else '',
                            completed_at=now if completed else '', revision=task['revision']+1)
                task['history'].append(dict(actor=actor, at=now, completed=completed))
            else:
                raise ValueError('操作无效。')
            atomic_json(store.directory / 'team-tasks.json', state)
        return self.listing()
