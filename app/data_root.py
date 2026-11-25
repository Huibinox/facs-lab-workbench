"""Connect existing module stores through one data root."""
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path

from shared_storage import atomic_json

SUBFOLDERS = {'schedule': 'Schedule', 'samples': 'Samples', 'tasks': 'Team', 'assay': 'Assay'}


def read_config(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}


def prepare_root(root, sources):
    """Fill absent module folders from current stores, without merging existing data."""
    root = Path(root).resolve()
    if not root.is_dir():
        raise ValueError('请先创建并选择 FACS Lab Data 文件夹。')
    plans = []
    for key, name in SUBFOLDERS.items():
        target = root / name
        if target.exists():
            if not target.is_dir():
                raise ValueError(f'{name} 已存在且不是文件夹。')
            continue
        source = Path(sources[key]).resolve() if sources.get(key) else None
        if source and source.is_dir():
            if root.is_relative_to(source):
                raise ValueError(f'总目录不能放在当前 {name} 数据库里面，请选外部目录。')
        elif source:
            raise ValueError(f'当前 {name} 路径不可访问：{source}。请展开“旧库来源”重新选择；没有该库时勾选“不迁移”。')
        plans.append((key, name, source))
    copied = []
    # Stage a complete copy before exposing a new module folder.
    with tempfile.TemporaryDirectory(prefix='.facs-copy-', dir=root) as temp:
        for key, name, source in plans:
            stage = Path(temp) / name
            stage.mkdir()
            if source:
                candidates = [source / 'data', source / 'admin'] if key == 'schedule' else list(source.iterdir())
                for path in candidates:
                    if not path.exists() or path.name == '__pycache__' or path.suffix in ('.lock', '.pyc'):
                        continue
                    if path.is_symlink() or getattr(path, 'is_junction', lambda:False)():
                        raise ValueError(f'数据中包含链接，请先核对路径：{path}')
                    target = stage / path.name
                    if path.is_dir():
                        for folder, dirs, files in os.walk(path, followlinks=False):
                            for child_name in dirs + files:
                                child = Path(folder) / child_name
                                if child.is_symlink() or getattr(child, 'is_junction', lambda:False)():
                                    raise ValueError(f'数据中包含链接，请先核对路径：{child}')
                        shutil.copytree(path, target, ignore=shutil.ignore_patterns('*.lock','__pycache__','*.pyc'))
                    else:
                        shutil.copy2(path, target)
                for file in stage.rglob('*'):
                    if file.is_file():
                        original = source / file.relative_to(stage)
                        with original.open('rb') as a, file.open('rb') as b:
                            original_hash = hashlib.sha256()
                            copied_hash = hashlib.sha256()
                            for block in iter(lambda:a.read(1024*1024), b''):
                                original_hash.update(block)
                            for block in iter(lambda:b.read(1024*1024), b''):
                                copied_hash.update(block)
                            if original_hash.digest() != copied_hash.digest():
                                raise ValueError(f'复制期间源文件发生变化，请关闭其他工作台后重试：{original}')
            copied.append(name)
        for _, name, _ in plans:
            (Path(temp) / name).rename(root / name)
    return copied


def apply_root(config, sample_config, tasks_config, assay_config):
    """Apply the saved root before any module starts serving requests."""
    settings = read_config(config)
    if not settings.get('data_root'):
        return
    root = Path(settings['data_root'])
    if not root.is_dir() or any(not (root / name).is_dir() for name in SUBFOLDERS.values()):
        raise ValueError('FACS Lab Data 不可访问或缺少子文件夹，请恢复共享盘连接后启动。')
    for path, field, subfolder in [(sample_config,'shared','Samples'), (tasks_config,'folder','Team'), (assay_config,'library','Assay')]:
        previous = read_config(path)
        data = dict(previous)
        data[field] = str(root / subfolder)
        if field == 'shared':
            data['actor'] = read_config(tasks_config).get('actor', data.get('actor',''))
        path.parent.mkdir(parents=True, exist_ok=True)
        if data != previous:
            atomic_json(path, data)
    if settings.get('schedule') != str(root / 'Schedule'):
        settings['schedule'] = str(root / 'Schedule')
        atomic_json(config, settings)
