import os,sys,traceback,threading,tempfile
from pathlib import Path
os.environ['FACS_LOCAL_BASE']=os.environ['LOCALAPPDATA']
root=Path(os.environ['LOCALAPPDATA'])/'FACS Lab Workbench 6'
profile=root/'Profile'
os.environ['LOCALAPPDATA']=str(profile)
os.environ['FACS_SYSTEM_ROOT']=str(root)

def connect(config):
    from data_root import read_config, SUBFOLDERS, prepare_root, atomic_json
    from tkinter import Tk, filedialog, messagebox
    saved=read_config(config)
    def ready(path):
        return path.is_absolute() and all((path/n).is_dir() for n in SUBFOLDERS.values())
    path=Path(saved.get('data_root',''))
    if ready(path):
        return path
    window=Tk()
    window.withdraw()
    window.attributes('-topmost',True)
    try:
        if saved.get('data_root'):
            while not ready(path):
                if not messagebox.askretrycancel('共享数据未连接',f'{path} 不可访问或缺少子目录。请恢复网络后重试。取消将退出，不会创建空库。',parent=window):
                    return None
            return path
        while True:
            folder=filedialog.askdirectory(title='选择共享盘上的 FACS Lab Data（新建库请选择空文件夹）',mustexist=True,parent=window)
            if not folder:return None
            path=Path(folder)
            if (path/'demo-v1.json').exists():
                messagebox.showerror('无法连接','请选择正式数据目录。',parent=window)
                continue
            if not ready(path):
                if any(path.iterdir()):
                    messagebox.showwarning('目录不完整','请选择同时包含 Samples、Schedule、Team、Assay 的总目录。',parent=window)
                    continue
                if not messagebox.askyesno('确认新建空库',f'{path} 为空。仅新部署时选择是。要新建空库吗？',parent=window):continue
                prepare_root(path,{})
            config.parent.mkdir(parents=True,exist_ok=True)
            atomic_json(config,dict(data_root=str(path),schedule=str(path/'Schedule')))
            return path
    finally:
        window.destroy()

def start():
    import workbench
    if '--check' in sys.argv:
        import openpyxl,et_xmlfile,tkinter,table_export
        from Schedule.schedule import make_server
        from Samples.stability96_web import make_server as make_samples
        with tempfile.TemporaryDirectory() as tmp, workbench.local_server(workbench.Hub),make_server(Path(tmp)/'Schedule/data'),make_samples():pass
        if not workbench.find_chrome():
            raise RuntimeError('未找到 Chrome 或 Microsoft Edge，请联系 IT。')
        for f in ('hub.html','home.html','ui.css','about.html','settings.html'):
            assert workbench.asset(f)
        print('OK')
        return 0
    if sys.version_info < (3,11): raise RuntimeError('需要 Python 3.11 或更高版本。')
    path=connect(workbench.SETTINGS)
    if not path:return 0
    from daily import backup
    timer = threading.Timer(120, backup, args=(path,))
    timer.daemon = True
    timer.start()
    result=workbench.main()
    signal=os.environ.get('FACS_CLOSED_SIGNAL')
    if signal and result==0:
        print(signal,file=sys.stderr,flush=True)
    return result
if __name__=='__main__':
    try:sys.exit(start())
    except Exception:
        root.mkdir(parents=True,exist_ok=True)
        (root/'startup-error.txt').write_text(traceback.format_exc(),encoding='utf8')
        raise
