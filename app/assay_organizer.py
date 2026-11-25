"""Preview an old folder and copy it to a fresh library without changing sources."""
import copy
import hashlib
import os
import re
import shutil
import threading
import uuid
import zipfile
import xml.etree.ElementTree as ET
from datetime import date, datetime
from pathlib import Path

from storage import Library, atomic_json
from naming import PROJECT, method_name, validate_name


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def word_metadata(path, archive=None):
    if path.suffix.lower() != '.docx':
        return '', [], '旧版 .doc 无法直接读取正文，有效期待人工填写。' if path.suffix.lower() == '.doc' else ''
    if archive is None:
        with zipfile.ZipFile(path) as doc:
            return word_metadata(path, archive=doc)
    # Limit decompression of malformed archives.
    parts = [n for n in archive.namelist() if re.fullmatch(r'word/(document|header\d+|footer\d+)\.xml', n)]
    if sum(archive.getinfo(n).file_size for n in parts) > 32 * 1024 * 1024:
        raise ValueError('Word 正文过大，请人工核对。')
    roots = [ET.fromstring(archive.read(n)) for n in parts]
    ns = {'w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
    paragraphs = [''.join(p.itertext()) for root in roots for p in root.findall('.//w:p', ns)]
    label = re.compile(r'expir(?:y|ation)?|exp\.?\s*date|有效期|过期日期|失效日期', re.I)
    evidence = []
    def collect(text, source):
        for m in re.finditer(r'(?<!\d)(20\d{2})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})(?:日)?(?!\d)', text):
            try:
                value = date(*map(int,m.groups())).isoformat()
                evidence.append({'date':value,'text':source[:300]})
            except ValueError:
                pass
    for text in paragraphs:
        hit = label.search(text)
        if hit:
            collect(text[hit.end():],text)
    for root in roots:
        for table in root.findall('.//w:tbl', ns):
            rows = [[''.join(c.itertext()) for c in row.findall('./w:tc', ns)] for row in table.findall('./w:tr', ns)]
            columns = set()
            for row in rows:
                for i, cell in enumerate(row):
                    if label.search(cell):
                        columns.add(i)
                        if i+1<len(row):
                            collect(row[i+1], cell+' | '+row[i+1])
                for i in columns:
                    if i<len(row):
                        collect(row[i], '有效期列 | '+row[i])
    evidence = list({(e['date'],e['text']):e for e in evidence}.values())
    return '\n'.join(paragraphs), evidence, ''


class Organizer:
    def __init__(self):
        self.lock = threading.RLock()
        self.phase = 'idle'
        self.rows = []
        self.message = ''
        self.token = ''
        self.source = None
        self.output = ''

    def state(self):
        with self.lock:
            return copy.deepcopy(dict(phase=self.phase,rows=self.rows,message=self.message,token=self.token,output=self.output))

    def scan(self, data):
        source = Path(data['source'].strip()).resolve()
        if not source.is_dir():
            raise ValueError('请选择可访问的旧文件夹。')
        with self.lock:
            if self.phase in ('scanning','copying'):
                raise ValueError('当前任务尚未结束。')
            self.source = source
            self.rows = []
            self.output = ''
            self.token = uuid.uuid4().hex
            self.phase = 'scanning'
            self.message = '正在扫描旧文件夹…'
            threading.Thread(target=self._scan,daemon=False).start()
        return self.state()

    def _scan(self):
        try:
            def onerror(error):
                raise error
            for folder, dirs, files in os.walk(self.source,onerror=onerror):
                dirs[:] = sorted(d for d in dirs if not (Path(folder)/d).is_symlink() and not getattr(Path(folder)/d,'is_junction',lambda:False)())
                for filename in sorted(files):
                    path = Path(folder)/filename
                    if path.is_symlink():
                        continue
                    relative = path.relative_to(self.source).as_posix()
                    row = dict(id=uuid.uuid4().hex,relative=relative,project='',name='',expiry='',evidence=[],note='',sha256='',result='')
                    try:
                        row['sha256'] = digest(path)
                        body, evidence, note = word_metadata(path)
                        row['evidence'] = evidence
                        row['expiry'] = min((e['date'] for e in evidence),default='')
                        row['note'] = note
                        ids = set(re.findall(PROJECT,relative.upper()))
                        if not ids:
                            ids = set(re.findall(PROJECT,body.upper()))
                        if len(ids)==1:
                            row['project'] = ids.pop()
                        if path.suffix.lower() in ('.doc','.docx') and not filename.startswith('~$'):
                            row['name'] = method_name(path.stem) or ''
                        if not row['project'] or not row['name']:
                            row['note'] += ' 分类不确定，将保留到待分类文件夹；可在预览中填写。'
                        if not row['expiry'] and path.suffix.lower() in ('.doc','.docx'):
                            row['note'] += ' 未识别有效期。'
                    except Exception as error:
                        row['note'] = '读取失败，需人工核对：'+str(error)
                    with self.lock:
                        self.rows.append(row)
                        self.message = f'已扫描 {len(self.rows)} 个文件…'
            with self.lock:
                self.phase = 'preview'
                self.message = f'扫描完成：{len(self.rows)} 个文件。请核对分类和日期；无法识别的文件会原样复制到待分类。'
        except Exception as error:
            with self.lock:
                self.phase = 'error'
                self.message = '扫描未完成：'+str(error)

    def edit(self, data):
        with self.lock:
            self._preview(data)
            row = next(r for r in self.rows if r['id']==data['id'])
            project = data['project'].strip().upper()
            if project and not re.fullmatch(PROJECT,project):
                raise ValueError('项目号格式应为 123456-123456-FSA，可加 -HGR。')
            name = validate_name(data['name']) if data['name'].strip() else ''
            expiry = date.fromisoformat(data['expiry']).isoformat() if data['expiry'] else ''
            row.update(project=project,name=name,expiry=expiry)
        return {'ok':True,'row':copy.deepcopy(row)}

    def _preview(self, data):
        if self.phase!='preview' or data.get('token')!=self.token:
            raise ValueError('预览已变化或正在处理，请重新扫描。')

    def build(self, data):
        with self.lock:
            self._preview(data)
            parent = Path(data['parent'].strip()).resolve()
            if not parent.is_dir() or parent.is_relative_to(self.source):
                raise ValueError('请在旧文件夹外选择新库的存放位置。')
            if not self.rows:
                raise ValueError('旧文件夹中没有文件。')
            target = parent/('Assay Library '+datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6])
            target.mkdir(exist_ok=False)
            self.output = str(target)
            self.phase = 'copying'
            self.message = '正在建立新库…'
            threading.Thread(target=self._build,args=(target,),daemon=False).start()
        return self.state()

    def _build(self, target):
        try:
            library = Library(target)
            used = set()
            errors = 0
            for i,row in enumerate(self.rows):
                try:
                    source = self.source/row['relative']
                    if not row['sha256'] or digest(source)!=row['sha256']:
                        raise ValueError('源文件在预览后变化或无法读取，请重新扫描。')
                    key = (row['project'],row['name'].casefold())
                    classified = bool(row['project'] and row['name'] and source.suffix.lower() in ('.doc','.docx') and key not in used)
                    if classified:
                        record = library.commit_record(row['project'],uuid.uuid4().hex,row['name'],source,None,
                            datetime.now().strftime('%Y-%m-%d %H:%M'),live=True)
                        destination = library.resolve(record['source'])
                        used.add(key)
                        with library.lock(row['project']):
                            project = library.load(row['project'])
                            saved = next(r for r in project['records'] if r['id']==record['id'])
                            saved.update(expiry=row['expiry'] or None,expiry_evidence=row['evidence'],original_source=str(source))
                            library.write(project)
                    else:
                        destination = target/'待分类'/row['relative']
                        destination.parent.mkdir(parents=True,exist_ok=True)
                        # Relative path is from the server-side scan, never supplied by the client.
                        with source.open('rb') as src,destination.open('xb') as dst:
                            shutil.copyfileobj(src,dst)
                    if digest(destination)!=row['sha256']:
                        raise OSError('复制校验失败。')
                    with self.lock:
                        row['result'] = destination.relative_to(target).as_posix()
                        if not classified:
                            row['note'] += ' 原样保留到待分类（未识别、非 Word 或同名冲突）。'
                except Exception as error:
                    errors += 1
                    with self.lock:
                        row['result'] = '失败：'+str(error)
                with self.lock:
                    self.message = f'已处理 {i+1}/{len(self.rows)} 个文件…'
                atomic_json(target/'整理清单.json',self.state())
            with self.lock:
                self.phase = 'done' if not errors else 'partial'
                self.message = f'新库已生成；{len(self.rows)-errors} 个文件复制成功，{errors} 个失败。原文件未改动。'
            atomic_json(target/'整理清单.json',self.state())
        except Exception as error:
            with self.lock:
                self.phase = 'error'
                self.message = '建库中断，已复制的文件保留：'+str(error)
