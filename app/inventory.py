"""Shared-folder reagent inventory (boxes + reagents), locked like team tasks."""
import json
import uuid
from datetime import date, datetime, timedelta

from shared_storage import atomic_json, cached_json

ITEM_FIELDS = ('company', 'project', 'panel', 'stock_type', 'target', 'fluor', 'catalog', 'lot',
               'storage', 'remaining', 'unit', 'fridge', 'shelf', 'box', 'expiry', 'notes')
BOX_FIELDS = ('type', 'project', 'company', 'storage', 'location', 'owner', 'notes')
EMPTY = {'schema': 1, 'boxes': [], 'items': []}


def status(item, today):
    if item.get('expiry') and item['expiry'] < today:
        return '过期'
    r = item.get('remaining')
    if r in (None, ''):
        return '待确认'
    if not isinstance(r, (int, float)):
        return '充足'                    # free text such as “很多”
    return '充足' if r >= 3 else '偏低' if r >= 2 else '仅剩最后一管' if r > 0 else '用尽'


def clean(field, value):
    if field == 'remaining':
        if value in (None, ''):
            return ''
        try:
            value = float(value)
            return int(value) if value.is_integer() else value
        except (TypeError, ValueError):
            text = str(value).strip()
            if len(text) > 20:
                raise ValueError('剩余量过长。')
            return text
    if field == 'expiry':
        return date.fromisoformat(value).isoformat() if value else ''
    if field == 'box':
        value = str(value or '').strip()
        return str(int(value)) if value.isdigit() else value
    value = str(value or '').strip()
    if len(value) > (500 if field == 'notes' else 200):
        raise ValueError('内容过长。')
    return value


class Inventory:
    def __init__(self, tasks):
        self.tasks = tasks          # reuse shared folder, actor name and the schedule file lock

    def path(self, store):
        return store.directory / 'inventory.json'

    def read(self, store):
        try:
            return json.loads(self.path(store).read_text(encoding='utf-8'))
        except FileNotFoundError:
            return json.loads(json.dumps(EMPTY))

    def snapshot(self, store):
        """Display read: no shared lock, re-read only when the file changed."""
        def locked_read():
            with store.locked():
                return self.read(store)
        return cached_json(self.path(store), EMPTY, locked_read)

    def listing(self, state=None):
        if state is None:
            state = self.snapshot(self.tasks.store())
        today = date.today()
        iso = today.isoformat()
        soon = (today + timedelta(days=90)).isoformat()
        stale = (today - timedelta(days=90)).isoformat()
        items = [dict(i) for i in state['items'] if not i.get('archived')]
        for item in items:
            item['status'] = status(item, iso)
            item.pop('history', None)                     # keep the payload small
        count = lambda f: sum(1 for i in items if f(i))
        stats = {
            'total': len(items),
            'in_use': count(lambda i: i['stock_type'] == 'In-use'),
            'backup': count(lambda i: i['stock_type'] == 'Backup'),
            'low': count(lambda i: i['status'] == '偏低'),
            'last': count(lambda i: i['status'] == '仅剩最后一管'),
            'empty': count(lambda i: i['status'] == '用尽'),
            'expired': count(lambda i: i['status'] == '过期'),
            'soon': count(lambda i: i['expiry'] and iso <= i['expiry'] <= soon),
            'no_catalog': count(lambda i: not i['catalog']),
            'no_lot': count(lambda i: not i['lot']),
            'no_expiry': count(lambda i: not i['expiry']),
            'no_audit': count(lambda i: not i.get('audit_date')),
            'stale_audit': count(lambda i: i.get('audit_date') and i['audit_date'] < stale),
            'no_location': count(lambda i: not i['fridge'] or not i['box']),
        }
        roster = self.tasks.people.snapshot()
        analysts = [p['name'] for p in roster.active('Analyst')]
        # Resolve names once per response instead of checking the share for every row.
        analyst_names = roster.alias_map('Analyst')
        all_names = roster.alias_map()

        def canonical(value, names):
            text = str(value or '').strip()
            return names.get(text.casefold(), text)

        boxes = [dict(b, owner=canonical(b.get('owner', ''), analyst_names)) for b in state['boxes'] if not b.get('archived')]
        for item in items:
            item['auditor'] = canonical(item.get('auditor', ''), analyst_names)
        return dict(today=iso, soon=soon, stale=stale, stats=stats, boxes=boxes, items=items,
                    actor=canonical(self.tasks.settings().get('actor', ''), all_names),
                    analysts=analysts)

    def history(self, item_id):
        state = self.snapshot(self.tasks.store())
        item = next((i for i in state['items'] if i['id'] == item_id), None)
        return {'history': item['history'] if item else []}

    def action(self, data):
        store = self.tasks.store()
        actor = self.tasks.people.canonical(self.tasks.settings()['actor'], required=True)
        now = datetime.now().astimezone().isoformat(timespec='seconds')
        kind = data['kind']
        with store.locked():
            state = self.read(store)                      # writes always use a fresh locked read
            def ensure_box_available(box_id):
                target = next((b for b in state['boxes'] if b['id'] == box_id), None)
                if target and target.get('archived'):
                    raise ValueError('该盒子已被移除，请刷新后重新选择盒子。')

            if kind == 'box_archive':
                box_id = clean('box', data.get('id', ''))
                box = next((b for b in state['boxes'] if b['id'] == box_id), None)
                if not box_id or not box or box.get('archived') or box['revision'] != data.get('revision'):
                    raise ValueError('盒子信息已被其他人更新或移除，请刷新。')
                remaining = sum(1 for item in state['items']
                                if item.get('box', '') == box_id and not item.get('archived'))
                if remaining:
                    raise ValueError(f'盒子里还有 {remaining} 条试剂记录，请先转移或移除这些记录。')
                box.setdefault('history', []).append(dict(
                    actor=actor, at=now, kind='archive',
                    values={field: box.get(field, '') for field in BOX_FIELDS}))
                box.update(archived=True, archived_by=actor, archived_at=now,
                           revision=box['revision'] + 1, updated_by=actor, updated_at=now)
            elif kind in ('box_create', 'box_update'):
                box_id = clean('box', data['id'])
                if not box_id:
                    raise ValueError('请填写盒子编号。')
                box = next((b for b in state['boxes'] if b['id'] == box_id), None)
                if kind == 'box_create':
                    if box and not box.get('archived'):
                        raise ValueError(f'盒子 {box_id} 已存在。')
                    if box:
                        box.setdefault('history', []).append(dict(actor=actor, at=now, kind='restore'))
                    else:
                        box = dict(id=box_id, revision=0)
                        state['boxes'].append(box)
                elif not box or box.get('archived') or box['revision'] != data['revision']:
                    raise ValueError('盒子信息已被其他人更新，请刷新。')
                values = {f: clean(f, data.get(f, '')) for f in BOX_FIELDS}
                if values['owner']:
                    values['owner'] = self.tasks.people.canonical(values['owner'], 'Analyst', True)
                    if values['owner'] not in {p['name'] for p in self.tasks.people.active('Analyst')} \
                            and values['owner'] != box.get('owner'):
                        raise ValueError('请选择 People 中在职的 Analyst。')
                box.update(values, archived=False, revision=box['revision'] + 1,
                           updated_by=actor, updated_at=now)
            elif kind == 'create':
                item = {f: clean(f, data.get(f, '')) for f in ITEM_FIELDS}
                ensure_box_available(item.get('box', ''))
                if not item['target']:
                    raise ValueError('请填写靶标/试剂。')
                item.update(id=uuid.uuid4().hex, revision=1, archived=False, audit_date=now[:10], auditor=actor,
                            history=[dict(actor=actor, at=now, kind='create')])
                state['items'].append(item)
            elif kind in ('update', 'audit', 'archive'):
                item = next((i for i in state['items'] if i['id'] == data['id']), None)
                if not item or item['revision'] != data['revision']:
                    raise ValueError('记录已被其他人更新，请刷新后再操作。')
                changes = {}
                if kind == 'archive':
                    changes['archived'] = [item.get('archived', False), True]
                    item['archived'] = True
                else:
                    for f in ITEM_FIELDS:
                        if f in data:
                            value = clean(f, data[f])
                            if value != item.get(f, ''):
                                changes[f] = [item.get(f, ''), value]
                                item[f] = value
                    ensure_box_available(item.get('box', ''))
                    if kind == 'audit':
                        item.update(audit_date=now[:10], auditor=actor)
                item['revision'] += 1
                item['history'].append(dict(actor=actor, at=now, kind=kind, changes=changes))
            else:
                raise ValueError('操作无效。')
            atomic_json(self.path(store), state)
        return self.listing(state)                        # no second read of the share
