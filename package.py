from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
import hashlib,sys
target=Path('release')
target.mkdir(exist_ok=True)
version=sys.argv[1] if len(sys.argv)>1 else '6.0.1.0'
with ZipFile(target/'Workbench.zip','w',ZIP_DEFLATED) as z:
 for f in sorted(Path('app').rglob('*')):
  if not f.is_file() or f.suffix not in {'.css','.js','.html','.py','.txt'}:continue
  if f.as_posix() in {'app/workbench_backup.py','app/preview.py','app/stability96_web.py','app/stability96.py','app/web.html','app/Samples/desktop_workbench.py','app/pilot.py','app/Schedule/set_password.py'}:continue
  if f.suffix=='.py':compile(f.read_bytes(),str(f),'exec')
  content=version.encode() if f.name=='version.txt' else f.read_bytes()
  if f.name=='settings.html' and version=='6.0.0.2':
   content=content.decode().replace('本机环境</h2>','本机环境 · 更新测试成功</h2>').encode()
  z.writestr(f.as_posix(),content)
(target/'release.txt').write_text(version+' '+hashlib.sha256((target/'Workbench.zip').read_bytes()).hexdigest().upper(),encoding='utf8')
