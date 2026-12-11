"""Account preferences shared by the private website's paired desktop assistants."""
import re
import threading

from .device_paths import read_config
from .flow_config import atomic_json
from .store import DeskError


def valid_talker(value):
    return (isinstance(value, str) and bool(re.fullmatch(r'[A-Za-z0-9_.@-]{1,180}', value))
            and '..' not in value and value != '.')


def selection(values):
    if not isinstance(values, list) or not 1 <= len(values) <= 50 or not all(map(valid_talker, values)):
        raise DeskError('常用范围须包含1到50个会话标识')
    return list(dict.fromkeys(values))


class DesktopPreferences:
    def __init__(self, store):
        self.store = store
        self.path = store.root/'desktop-preferences.json'
        self.lock = threading.RLock()

    def read(self):
        with self.lock:
            return {'selection': [], 'presets': {}, 'mapping': {}, **read_config(self.path)}

    def save(self, payload):
        with self.lock:
            data = self.read()
            if 'selection' in payload:
                data['selection'] = selection(payload['selection'])
            if 'presets' in payload:
                presets = payload['presets']
                if not isinstance(presets, dict) or len(presets)>100:
                    raise DeskError('常用范围最多100组')
                for name, values in presets.items():
                    if not name.strip() or len(name)>50:
                        raise DeskError('常用范围名称无效')
                    data['presets'][name] = selection(values)
                if len(data['presets'])>100:
                    raise DeskError('常用范围最多100组')
            if 'mapping' in payload:
                mapping = payload['mapping']
                if not isinstance(mapping, dict) or len(mapping)>500:
                    raise DeskError('网站对象对应关系无效')
                with self.store.connect() as connection:
                    objects = {row[0] for row in connection.execute('SELECT id FROM objects')}
                for talker, object_id in mapping.items():
                    if not valid_talker(talker) or not isinstance(object_id,str) or (object_id and object_id not in objects):
                        raise DeskError('网站对象对应关系无效')
                    if object_id:
                        data['mapping'][talker] = object_id
                    else:
                        data['mapping'].pop(talker,None)
                if len(data['mapping'])>2000:
                    raise DeskError('网站对象对应关系过多')
            atomic_json(self.path, data)
            return data
