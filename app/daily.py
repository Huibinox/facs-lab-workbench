from shared_storage import file_lock
from datetime import date
from zipfile import ZipFile,ZIP_DEFLATED
from pathlib import Path
import json,os,tempfile

def backup(root):
    status=Path(os.environ['FACS_SYSTEM_ROOT'])/'backup.txt'
    try:
        folder=root/'Backups'
        folder.mkdir(exist_ok=True)
        target=folder/f'facs-{date.today()}.zip'
        with file_lock(folder/'daily.lock',timeout=30):
            if not target.exists():
                with tempfile.TemporaryDirectory(dir=folder) as tmp:
                    stage=Path(tmp)/'daily.zip'
                    with ZipFile(stage,'w',ZIP_DEFLATED) as out:
                        for module in ('Schedule','Team','Samples'):
                            for f in (root/module).rglob('*.json'):
                                content=f.read_bytes()
                                json.loads(content.decode('utf-8-sig'))
                                out.writestr(f.relative_to(root).as_posix(),content)
                    with ZipFile(stage) as z:
                        if z.testzip():raise ValueError('备份校验失败')
                        if not z.namelist():
                            status.write_text('暂时没有可备份的记录',encoding='utf8')
                            return
                    os.replace(stage,target)
        message=str(target)
    except Exception as exc:
        message='未完成：'+str(exc)
    status.write_text(message,encoding='utf8')
