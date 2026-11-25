"""One-off: convert 01_流式抗体及关键试剂库存.xlsx into inventory.json (source file is only read).

Usage:  python migrate_inventory.py <xlsx> <output inventory.json>
A text report of every cleaned/suspicious value is written next to the JSON.
"""
import json
import re
import sys
import uuid
from datetime import date, datetime
from pathlib import Path

import openpyxl

COLUMNS = ('legacy_id', 'company', 'project', 'panel', 'stock_type', 'target', 'fluor', 'catalog',
           'lot', 'storage', 'remaining', 'unit', 'excel_status', 'fridge', 'shelf', 'box',
           'expiry', 'audit_date', 'auditor', 'notes')
DATE = re.compile(r'(20\d{2})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})')


def text(value):
    if value is None:
        return ''
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return re.sub(r'\s+', ' ', str(value)).strip()


def dates(value):
    """Return every ISO date in a cell (handles datetime, 2027.02.13, a/b)."""
    if isinstance(value, (datetime, date)):
        return [value.strftime('%Y-%m-%d')]
    found = []
    for m in DATE.finditer(text(value)):
        try:
            found.append(date(*map(int, m.groups())).isoformat())
        except ValueError:
            pass
    return found


def number(value):
    if isinstance(value, (int, float)):
        return int(value) if float(value).is_integer() else float(value)
    value = text(value)
    try:
        return float(value) if '.' in value else int(value)
    except ValueError:
        return value                      # keep e.g. “很多” as text


def box_id(value):
    value = text(value)
    return str(int(value)) if value.isdigit() else value   # '021' / 21 / '21' → '21'


def migrate(xlsx, output):
    output = Path(output)
    if output.exists():
        raise SystemExit(f'{output} 已存在，为防止覆盖共享数据请先改名或删除旧文件。')
    wb = openpyxl.load_workbook(xlsx, data_only=True, read_only=True)
    report = []
    now = datetime.now().astimezone().isoformat(timespec='seconds')

    boxes = {}
    for row in wb['盒子标签'].iter_rows(min_row=6, values_only=True):
        if row[0] is None:
            continue
        bid = box_id(row[0])
        boxes[bid] = dict(id=bid, type=text(row[1]) or 'In-use', project=text(row[2]),
                          company=text(row[3]), storage=text(row[4]), location=text(row[5]),
                          owner=text(row[8]), notes=text(row[9]), revision=1)

    items = []
    for n, row in enumerate(wb['库存清单'].iter_rows(min_row=4, max_col=20, values_only=True), start=4):
        if row[5] is None or not text(row[5]):
            continue
        raw = dict(zip(COLUMNS, row))
        item = {k: text(raw[k]) for k in COLUMNS if k not in ('remaining', 'expiry', 'audit_date', 'excel_status')}
        item['box'] = box_id(raw['box'])
        item['remaining'] = number(raw['remaining']) if raw['remaining'] is not None else ''
        if isinstance(item['remaining'], str) and item['remaining']:
            report.append(f'行{n}: 剩余量“{item["remaining"]}”不是数字，保留原文')

        expiry = dates(raw['expiry'])
        item['expiry'] = min(expiry) if expiry else ''
        if len(expiry) > 1:
            item['notes'] = (item['notes'] + f' [原到期日 {text(raw["expiry"])}]').strip()
            report.append(f'行{n}: 多个到期日 {expiry}，取最早 {item["expiry"]}')
        elif raw['expiry'] and not isinstance(raw['expiry'], datetime) and text(raw['expiry']) != item['expiry']:
            report.append(f'行{n}: 到期日“{text(raw["expiry"])}”已规范为 {item["expiry"] or "空"}')
        audit = dates(raw['audit_date'])
        item['audit_date'] = audit[0] if audit else ''

        if isinstance(raw['catalog'], str) and raw['catalog'] != raw['catalog'].strip():
            report.append(f'行{n}: 货号去除首尾空格 “{raw["catalog"]}”')
        if item['box'] and item['box'] not in boxes:
            boxes[item['box']] = dict(id=item['box'], type=item['stock_type'] or 'In-use', project=item['project'],
                                      company=item['company'].split('_')[0], storage=item['storage'],
                                      location=item['fridge'], owner='', notes='迁移时自动补建', revision=1)
            report.append(f'行{n}: 盒子 {item["box"]} 不在“盒子标签”页，已自动补建')
        if item['box'] and boxes[item['box']]['project'] and item['project'] \
                and not set(re.findall(r'\d{6}', item['project'])) & set(re.findall(r'\d{6}', boxes[item['box']]['project'])):
            report.append(f'行{n}: 项目号 {item["project"]} 与盒子 {item["box"]} 标签项目号 {boxes[item["box"]]["project"]} 不一致，请核对')

        item.update(id=uuid.uuid4().hex, revision=1, archived=False,
                    history=[dict(actor='migration', at=now, kind='import',
                                  changes={'source_row': n, 'excel_status': text(raw['excel_status'])})])
        items.append(item)

    state = {'schema': 1, 'migrated_at': now, 'source': str(xlsx),
             'boxes': sorted(boxes.values(), key=lambda b: (not b['id'].isdigit(), int(b['id']) if b['id'].isdigit() else 0, b['id'])),
             'items': items}
    output.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding='utf-8')
    output.with_name(output.stem + '_迁移报告.txt').write_text('\n'.join(report) or '无需清理', encoding='utf-8')
    print(f'{len(items)} 条试剂，{len(boxes)} 个盒子，{len(report)} 条需关注 → {output}')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit('用法：python migrate_inventory.py <Excel 文件> <输出 inventory.json>')
    migrate(sys.argv[1], sys.argv[2])
