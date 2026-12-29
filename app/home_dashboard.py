from datetime import date, datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
import re

_READERS = ThreadPoolExecutor(max_workers=5, thread_name_prefix="home-read")
_PROJECT_NUMBER = re.compile(r'^\d{6}-(\d{6})(?:-|$)')


def sample_project_label(sample):
    project = (sample.get('project') or '').strip()
    match = _PROJECT_NUMBER.match(project)
    return match.group(1) if match else project or '项目号缺失'


def dashboard(hub, only=None):
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    end = monday + timedelta(days=7)
    actor = hub.tasks.settings().get('actor', '')
    if actor and only != 'samples':
        actor = hub.people.canonical(actor)

    weekdays = [(monday + timedelta(days=i)).isoformat() for i in range(7)]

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
        sync=sa.get('sync',{})
        label='条待上机 · 未来 24h 到期'
        if not sync.get('ready',True):
            label='共享盘读取失败，稍后重试' if sync.get('error') else sync.get('progress','同步中')
        elif not sync.get('online',True):
            label+=' · 缓存 '+sync['synced']+(' · 未连接' if sync.get('error') else ' · 核对中')
        elif sync.get('scanning'):
            label+=' · 正在检查 Excel'
        return [count, label,
                [[sample_project_label(r), r['due'][5:16]] for r in rows], sa]

    def team():
        return team_status(hub,datetime.now())

    def schedule():
        rows = sorted((r for r in hub.schedule_store.read()['shifts']
                       if actor in (r['staff'], r['pi']) and r['date'] in weekdays),
                      key=lambda r: (r['date'], r['start']))
        from time_off import day_span
        items=[{k:r[k] for k in ('date','start','end','task','pi','staff')} for r in rows]
        for rest in hub.schedule_store.leave.read()['items']:
            if rest['name']!=actor or rest['state'] not in ('pending','approved'):
                continue
            for day in weekdays:
                if rest['first']<=day<=rest['last']:
                    left,right=day_span(rest,day)
                    items.append(dict(date=day,start=left,end=right,task='休息',rest=rest['state']))
        return [len(items),'项安排 · 本周',sorted(items,key=lambda r:(r['date'],r['start']))]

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

    readers = [('team',team),('samples', samples), ('schedule', schedule), ('tasks', tasks), ('inventory', inventory), ('workload', workload)]
    if only:
        readers=[r for r in readers if r[0]==only]
    pending = {name: _READERS.submit(reader) for name, reader in readers if actor or name in ('samples','team')}
    cards = {}
    for name, _ in readers:
        try:
            cards[name] = pending[name].result() if name in pending else [None, '请在左下角选择人员', []]
        except (OSError, ValueError, KeyError, TypeError, TimeoutError):
            cards[name] = [None, '数据暂不可用，请检查模块连接', []]
    return dict(actor=actor, today=today.isoformat(), weekdays=weekdays, cards=cards)

def team_status(hub, now):
    from time_off import day_span
    day, clock = now.date().isoformat(), now.strftime('%H:%M')
    active = {p['name'] for p in hub.people.active('Analyst')}
    spans = {n: [] for n in active}
    absent, morning, afternoon = set(), set(), set()
    rests = hub.schedule_store.leave.read()['items']
    for r in rests:
        if r['state'] != 'approved' or not r['first'] <= day <= r['last']:
            continue
        name = r['name']
        if name not in active:
            continue
        start, end = day_span(r, day)
        spans[name].append((start,end))
        if start <= clock < end:
            absent.add(name)
        if start < '12:00' and end > '08:30':
            morning.add(name)
        if start < '17:30' and end > '13:00':
            afternoon.add(name)
    def covered(name, start, end):
        for left,right in sorted(spans[name]):
            if left > start:
                break
            start = max(start,right)
        return start >= end
    full = {n for n in morning & afternoon if covered(n,'08:30','12:00') and covered(n,'13:00','17:30')}
    onsite = active - absent
    leave_labels = {}
    for n in absent:
        period = next((r['period'] for r in rests if r['state']=='approved' and r['name']==n
                       and r['first']<=day<=r['last'] and day_span(r,day)[0]<=clock<day_span(r,day)[1]),'custom')
        leave_labels[n] = '全天休息' if n in full else {'am':'上午休息','pm':'下午休息'}.get(period,'休息中')
    today = [r for r in hub.schedule_store.read()['shifts'] if r['date']==day]
    for r in today:
        for name in {r['staff'],r['pi']} & active:
            spans[name].append((r['start'],r['end']))
    def minutes(t):
        return int(t[:2])*60+int(t[3:5])
    available=[]
    for periods in spans.values():
        free=0
        for lo,hi in [('08:30','12:00'),('13:00','17:30')]:
            cursor=max(clock,lo)
            for left,right in sorted(periods):
                free+=max(0,minutes(min(left,hi))-minutes(cursor))
                cursor=max(cursor,right)
            free+=max(0,minutes(hi)-minutes(cursor))
        available.append(free)
    busy = {r[k] for r in today for k in ('staff','pi')
            if r['date']==day and r['start']<=clock<r['end']} & onsite
    rows = [('在职实验员',active),('全天休息',full),('下午休息',afternoon-full),
            ('当前在岗',onsite),('当前已安排实验',busy),('当前可安排',onsite-busy)]
    detail = []
    for n in sorted(active):
        until = max((r['end'] for r in today if n in (r['staff'],r['pi']) and r['start']<=clock<r['end']),default='')
        status = leave_labels.get(n,'实验中' if until else '可安排')
        detail.append([n,status,until+' 结束' if n in busy else '—'])
    detail.sort(key=lambda r:r[0] in absent)
    return [len(active),clock,[[label,sorted(names)] for label,names in rows],sorted(available,reverse=True),detail]
