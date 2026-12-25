"""One settings interface over the modules' existing local configuration files."""
import json
import threading
from pathlib import Path

from people import ADMIN
from shared_storage import atomic_json
from data_root import prepare_root, read_config


class WorkbenchSettings:
    def __init__(self, hub, samples, schedule, config):
        self.hub = hub
        self.samples = samples.dashboard
        self.schedule = schedule
        self.config = config
        self.lock = threading.RLock()

    def theme(self):
        try:
            data = json.loads(self.config.with_name("appearance.json").read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            data = {}
        return {"theme": "black-gold" if data.get("theme") == "black-gold" else "light"}

    def save_theme(self, data):
        theme = data.get("theme")
        if theme not in ("light", "black-gold"):
            raise ValueError("无效的外观设置。")
        with self.lock:
            atomic_json(self.config.with_name("appearance.json"), {"theme": theme})
        return {"theme": theme}

    def paths(self):
        tasks = self.hub.tasks.settings()
        sample = self.samples.settings()
        try:
            configured = json.loads(self.config.read_text(encoding='utf-8')).get('schedule', '')
        except FileNotFoundError:
            configured = ''
        active = str(self.schedule.store.directory.parent)
        return dict(data_root=read_config(self.config).get('data_root',''), actor=tasks.get('actor', ''), schedule=configured or active,
                    samples=sample.get('shared', ''), tasks=tasks.get('folder', ''),
                    assay=self.hub.assay.settings().get('library', ''),
                    engine=self.hub.pdf.settings().get('engine', ''), active_schedule=active)

    def listing(self):
        with self.lock:
            data = self.paths()
            data['root_pending'] = bool(data['data_root']) and str(Path(data['data_root']) / 'Schedule') != data['active_schedule']
            data['people'] = [p['name'] for p in self.hub.people.active()]
            data['protected_actor'] = '' if self.hub.tasks.admin_verified() else ADMIN
            data['connections'] = {}
            for key in ('schedule', 'samples', 'tasks', 'assay', 'engine'):
                path = data[key]
                try:
                    reachable = bool(path) and (Path(path).is_file() if key == 'engine' else Path(path).is_dir())
                except OSError:
                    reachable = False
                data['connections'][key] = '可访问' if reachable else ('路径不可访问' if path else '未设置')
            data['restart_required'] = str(Path(data['schedule'])) != str(Path(data['active_schedule']))
            return data

    def save(self, data):
        key = data.get('key')
        value = str(data.get('value', '')).strip().strip('"')
        with self.lock:
            if key == 'data_root':
                root = Path(value)
                if not root.is_absolute():
                    raise ValueError('请选择完整的 FACS Lab Data 路径。')
                copied = prepare_root(root, {})
                settings = read_config(self.config)
                settings.update(data_root=str(root.resolve()), schedule=str(root.resolve() / 'Schedule'))
                self.config.parent.mkdir(parents=True, exist_ok=True)
                atomic_json(self.config, settings)
                result = self.listing()
                result['copied'] = copied
                return result
            elif key == 'actor':
                value = self.hub.people.canonical(value, required=True)
                if value not in {p['name'] for p in self.hub.people.active()}:
                    raise ValueError('请选择在职人员。')
                self.hub.tasks.verify_actor(value, data.get("password"))
                # Validate both settings documents before updating either file.
                task = self.hub.tasks.settings()
                sample = self.samples.settings()
                task['actor'] = sample['actor'] = value
                self.hub.tasks.config.parent.mkdir(parents=True, exist_ok=True)
                self.samples.config.parent.mkdir(parents=True, exist_ok=True)
                previous = self.hub.tasks.settings()
                atomic_json(self.hub.tasks.config, task)
                try:
                    atomic_json(self.samples.config, sample)
                except Exception:
                    atomic_json(self.hub.tasks.config, previous)
                    raise
            elif key == 'engine':
                self.hub.pdf.save_settings({'engine': value})
            elif key in ('schedule', 'samples', 'tasks', 'assay'):
                if read_config(self.config).get('data_root'):
                    raise ValueError('请在 Settings 选择 FACS Lab Data 总目录。')
                path = Path(value)
                if not value or not path.is_absolute() or not path.is_dir():
                    raise ValueError('请选择可访问的文件夹。')
                if key == 'schedule':
                    self.config.parent.mkdir(parents=True, exist_ok=True)
                    atomic_json(self.config, {'schedule': value})
                elif key == 'samples':
                    actor = self.hub.tasks.settings().get('actor', '')
                    self.samples.configure({'actor': actor, 'shared': value})
                elif key == 'tasks':
                    self.hub.tasks.configure({'actor': self.hub.tasks.settings().get('actor', ''), 'folder': value})
                else:
                    self.hub.assay.settings_save({'library': value})
            else:
                raise ValueError('设置项无效。')
        return self.listing()
