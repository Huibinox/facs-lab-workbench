from datetime import date, timedelta
from concurrent.futures import ThreadPoolExecutor
import re

_READERS = ThreadPoolExecutor(max_workers=5, thread_name_prefix="home-read")
_PROJECT_NUMBER = re.compile(r'^\d{6}-(\d{6})(?:-|$)')


def sample_project_label(sample):
    project = (sample.get('project') or '').strip()
    match = _PROJECT_NUMBER.match(project)
    return match.group(1) if match else project or '项目号缺失'


def dashboard(hub):
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    end = monday + timedelta(days=7)
    actor = hub.tasks.settings().get('actor', '')
    if actor:
        actor = hub.people.canonical(actor)

    weekdays = [(monday + timedelta(days=i)).isoformat() for i in range(5)]

    def this_week(row):
        return monday.isoformat() <= row['date'] < end.isoformat()

    def samples():
        try:
            summary = hub.sample_dashboard.upcoming()
            if len(summary) != 3:
                return [None, '样本模块版本不匹配，请覆盖完整 app 后重启。', []]
            count, rows, sa = summary
        except OSError:
            return [None, '无法读取样本目录，请检查共享盘连接和权限。', []]
        except ValueError as exc:
            return [None, str(exc) if str(exc).startswith('请在共享设置') else '样本数据读取失败，请查看样本清单。', []]
        except (KeyError, TypeError, AttributeError):
            return [None, '请检查样本数据和 Samples 模块版本。', []]
        return [count, '条待上机 · 未来 24h 到期',
                [[sample_project_label(r), r['due'][5:16]] for r in rows], sa]

    def schedule():
        rows = sorted((r for r in hub.schedule_store.read()['shifts']
                       if actor in (r['staff'], r['pi']) and r['date'] in weekdays),
                      key=lambda r: (r['date'], r['start']))
        return [len(rows), '项安排 · 本周', [{k: r[k] for k in ('date','start','end','task','pi','staff')} for r in rows]]

    def inventory():
        data = hub.inventory.listing()
        boxes = {b['id']: [] for b in data['boxes'] if b['owner'] == actor}
        for item in data['items']:
            if item['box'] in boxes:
                boxes[item['box']].append(item['status'])
        alerts = {'过期','用尽','仅剩最后一管','偏低','待确认'}
        counts = sorted(((key, len(items), sum(s in alerts for s in items)) for key, items in boxes.items()),
                        key=lambda r: (-r[2], r[0]))
        return [len(boxes), '个负责的盒子', counts[:4]]

    def tasks():
        data = hub.tasks.listing()
        if not data['settings'].get('folder'):
            raise ValueError('未连接待办目录')
        rows = sorted((t for t in data['tasks'] if t['assignee'] == actor and not t.get('completed')),
                      key=lambda t: t.get('due') or '9999')
        return [len(rows), '项未完成', [{k: t.get(k) for k in ('title','due','id','revision')} for t in rows[:5]]]

    def workload():
        rows = [r for r in hub.workload.listing()['entries'] if r['operator'] == actor and this_week(r)]
        total = sum(float(r.get('workload') or 0) for r in rows)
        return [f'{total:g}', '本周工作量', f"{sum(float(r.get('samples') or 0) for r in rows):g}"]

    readers = [('samples', samples), ('schedule', schedule), ('tasks', tasks), ('inventory', inventory), ('workload', workload)]
    pending = {name: _READERS.submit(reader) for name, reader in readers if actor or name == 'samples'}
    cards = {}
    for name, _ in readers:
        try:
            cards[name] = pending[name].result() if name in pending else [None, '请在共享设置选择人员', []]
        except (OSError, ValueError, KeyError, TypeError, TimeoutError):
            cards[name] = [None, '数据暂不可用，请检查模块连接', []]
    return dict(actor=actor, today=today.isoformat(), weekdays=weekdays, cards=cards)
