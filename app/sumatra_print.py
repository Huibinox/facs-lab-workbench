"""v1.0.0 sequential Sumatra printing adapted to the web queue."""
import json
import os
import subprocess
import threading
from datetime import datetime
from pathlib import Path

from extra_tools import PdfQueue
from storage import atomic_json


CONFIG = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'FACS Lab Workbench' / 'pdf.json'


def printers():
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
        '[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; Get-CimInstance Win32_Printer | Select-Object -ExpandProperty Name | ConvertTo-Json -Compress'],
        capture_output=True, text=True, encoding='utf-8', errors='replace',
        creationflags=subprocess.CREATE_NO_WINDOW, check=True, timeout=25)
    text = result.stdout.strip().lstrip('\ufeff')
    names = json.loads(text) if text else []
    return [names] if isinstance(names, str) else names


def arguments(data, path):
    copies = int(data.get('copies', 1))
    if not 1 <= copies <= 999:
        raise ValueError('份数须为 1–999。')
    options = [f'{copies}x', 'collate']
    for key, allowed, default in [('scale', ('shrink','fit','noscale'), 'shrink'),
                                  ('duplex', ('','simplex','duplexlong','duplexshort'), ''),
                                  ('color', ('','monochrome','color'), ''),
                                  ('paper', ('','A4','A3','Letter'), '')]:
        value = data.get(key, default)
        if value not in allowed:
            raise ValueError('打印选项无效。')
        if value:
            options.append('paper='+value if key == 'paper' else value)
    return ['-print-to', data['printer'], '-print-settings', ','.join(options), '-silent', str(Path(path).resolve())]


class SumatraQueue(PdfQueue):
    def settings(self):
        try:
            return json.loads(CONFIG.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return {'engine': ''}

    def save_settings(self, data):
        path = Path(data['engine'].strip().strip('"'))
        if not path.is_absolute() or not path.is_file() or path.name.lower() != 'sumatrapdf.exe':
            raise ValueError('请选择现有的 SumatraPDF.exe。')
        with self.lock:
            if self.running:
                raise ValueError('请等待当前批次结束。')
            CONFIG.parent.mkdir(parents=True, exist_ok=True)
            atomic_json(CONFIG, {'engine': str(path)})
        return self.settings()

    def start(self, data):
        mode = data['mode']
        if mode not in ('check','print'):
            raise ValueError('请选择试运行或打印。')
        engine = self.settings()['engine']
        if mode == 'print':
            if not Path(engine).is_file():
                raise ValueError('先选择 SumatraPDF 程序路径。')
            if data.get('printer') not in printers():
                raise ValueError('打印机不可用，请刷新打印机列表。')
            arguments(data, 'test.pdf')
        with self.lock:
            if self.running or data['scan'] != self.scan_id:
                raise ValueError('列表已变化或正在处理，请刷新。')
            batch = [row for row in self.rows if row['id'] in set(data['ids'])]
            if not batch:
                raise ValueError('请至少选择一份 PDF。')
            # Create the log before submitting any documents.
            CONFIG.parent.mkdir(parents=True, exist_ok=True)
            log = CONFIG.parent / ('pdf-print-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.log')
            log.write_text(json.dumps(data, ensure_ascii=False)+'\n', encoding='utf-8')
            self.running = True
            self.stop.clear()
            threading.Thread(target=self.run_sumatra, args=(batch, data.copy(), engine, log), daemon=True).start()
        return self.state()

    def run_sumatra(self, batch, data, engine, log):
        completed = 0
        try:
            for row in batch:
                if self.stop.is_set():
                    break
                with self.lock:
                    row['status'] = '正在处理…'
                    self.message = f'{completed+1}/{len(batch)} · {row["name"]}'
                try:
                    with open(row['path'], 'rb') as stream:
                        if b'%PDF-' not in stream.read(1024):
                            raise ValueError('缺少 PDF 文件头。')
                    if data['mode'] == 'print':
                        process = subprocess.Popen([engine, *arguments(data, row['path'])],
                            creationflags=subprocess.CREATE_NO_WINDOW)
                        try:
                            code = process.wait(timeout=180)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait()
                            raise ValueError('超时，提交状态不确定，请先检查打印队列。')
                        if code:
                            raise ValueError(f'打印引擎退出码 {code}，可能部分提交，请先检查打印队列。')
                    with self.lock:
                        row['status'] = '已提交（未确认出纸）' if data['mode']=='print' else '试运行通过'
                    completed += 1
                except Exception as error:
                    with self.lock:
                        row['status'] = str(error)
                    if data['mode']=='print':
                        self.stop.set()
                with log.open('a', encoding='utf-8') as stream:
                    stream.write(row['path']+' · '+row['status']+'\n')
        except Exception as error:
            with self.lock:
                self.message = str(error)
        finally:
            with self.lock:
                self.running = False
                self.message += f' · 通过/提交 {completed}/{len(batch)}。日志：{log}'
