"""Batch Sumatra printing adapted to the web queue."""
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
            for key in ('ProgramFiles','ProgramFiles(x86)','FACS_LOCAL_BASE'):
                candidate=Path(os.environ.get(key,''))/'SumatraPDF'/'SumatraPDF.exe'
                if candidate.is_absolute() and candidate.is_file():
                    return {'engine':str(candidate)}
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
            ids = set(data['ids'])
            batch = [row for row in self.rows if row['id'] in ids]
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
        printing = data['mode']=='print'
        completed = 0
        message = '已停止'
        current = []
        try:
            with self.lock:
                self.message = '正在检查所选 PDF…'
                for row in batch:
                    row['status'] = '等待提交' if printing else '等待检查'
            groups = []
            prefix = [engine,*arguments(data,batch[0]['path'])[:-1]] if printing else []
            base = len(subprocess.list2cmdline(prefix).encode('utf-16-le'))
            size = base
            group = []
            for row in batch:
                if self.stop.is_set():return
                current = [row]
                with open(row['path'],'rb') as f:
                    if b'%PDF-' not in f.read(1024):
                        raise ValueError(row['name']+' 缺少 PDF 文件头，整批未提交')
                length = len(subprocess.list2cmdline([row['path']]).encode('utf-16-le'))+2
                if base+length>60000:raise ValueError('文件路径过长')
                if size+length>60000:
                    groups.append(group)
                    group,size = [],base
                group.append(row)
                size += length
            groups.append(group)
            for i,current in enumerate(groups,1):
                if self.stop.is_set():return
                with self.lock:
                    self.message=f'批次 {i}/{len(groups)} · {len(current)} 份'
                    for row in current:row['status']='处理中'
                if printing:
                    code=subprocess.run(prefix+[r['path'] for r in current],
                        creationflags=subprocess.CREATE_NO_WINDOW,timeout=max(180,30*len(current))).returncode
                    if code:raise ValueError(f'退出码 {code}，请核对打印队列后再操作')
                with self.lock:
                    for row in current:
                        row['status']='已提交（未确认出纸）' if printing else '试运行通过'
                completed+=len(current)
            message='已批量提交' if printing else '检查完成'
        except Exception as exc:
            message=str(exc)
            with self.lock:
                for row in current:row['status']='请核对打印队列' if printing else '检查失败'
        finally:
            with self.lock:
                for row in batch:
                    if row['status'] in ('等待提交','等待检查'):row['status']='未处理'
                self.message=f'{message} · {completed}/{len(batch)}'
                try:
                    with log.open('a',encoding='utf8') as stream:
                        for row in batch:stream.write(row['path']+' · '+row['status']+chr(10))
                except OSError:
                    self.message+=' · 日志写入失败'
                self.running=False
