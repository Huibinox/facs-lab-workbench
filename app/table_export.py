"""Build Excel downloads from the currently selected Workbench table."""
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


def workbook_bytes(data):
    columns = data['columns']
    rows = data['rows']
    if not 1 <= len(columns) <= 250 or len(rows) > 25000:
        raise ValueError('导出范围过大，请缩小范围后重试。')
    book = Workbook()
    sheet = book.active
    sheet.title = '汇总' if data.get('summary') else '试剂清单'
    sheet.freeze_panes = 'B2'
    widths = [len(str(value)) + 4 for value in columns]
    for index, entry in enumerate([{'values': columns}, *rows], 1):
        values = entry['values']
        if len(values) != len(columns):
            raise ValueError('导出列数不一致。')
        style = entry.get('style')
        for col, value in enumerate(values, 1):
            cell = sheet.cell(index, col, value)
            if isinstance(value, str):
                cell.data_type = 's'
            if data.get('summary') and isinstance(value, (int, float)):
                cell.number_format = '0.00'
            if index == 1 or style in ('week', 'total'):
                cell.font = Font(bold=True, color='FFFFFF' if index == 1 else '332943')
                cell.fill = PatternFill('solid', fgColor='51435B' if index == 1 else 'EEE7F2')
            elif style == 'project':
                cell.font = Font(bold=True)
            if col == 1 and style in ('project', 'run'):
                cell.alignment = Alignment(indent=1 if style == 'project' else 2)
            widths[col - 1] = max(widths[col - 1], len(str(value or '')) + 6)
    for index, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(index)].width = min(62, max(12, width))
    if not data.get('summary'):
        sheet.auto_filter.ref = sheet.dimensions
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()
