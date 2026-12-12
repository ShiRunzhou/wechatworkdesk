"""Configure the four device folders and migrate existing exports without losing their indexes."""
from contextlib import closing
import filecmp
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import sqlite3
import subprocess
from datetime import datetime
import uuid

from .device_paths import WEFLOW_EXPORTS, WORKDESK_EXPORTS, device_defaults, read_config, update_state
from .flow_config import atomic_json


def remap(value, moves):
    if isinstance(value, dict):
        content_fields = {'body', 'quote', 'voice_text', 'content', 'supplement'}
        return {key: item if key in content_fields else remap(item, moves)
                for key, item in value.items()}
    if isinstance(value, list):
        return [remap(item, moves) for item in value]
    if not isinstance(value, str) or len(value) > 2048 or '\n' in value:
        return value
    candidate = Path(value)
    if candidate.is_absolute():
        for source, target in moves:
            if candidate.is_relative_to(source):
                return str(target/candidate.relative_to(source))
    return value


def copy_folder(source, target, moves):
    target.mkdir(parents=True, exist_ok=True)
    for directory, dirs, files in os.walk(source):
        folder = Path(directory)
        dest = target/folder.relative_to(source)
        dest.mkdir(parents=True, exist_ok=True)
        for name in dirs + files:
            path = folder/name
            if path.is_symlink() or path.is_junction():
                raise ValueError(f'资料目录包含链接，请先确认用途：{path}')
            if (dest/name).is_symlink() or (dest/name).is_junction():
                raise ValueError(f'迁移目标包含链接：{dest/name}')
        for name in files:
            path, copy = folder/name, dest/name
            if name.startswith('inventory-') and name.endswith('.json'):
                expected = remap(read_config(path), moves)
                if copy.exists() and read_config(copy) != expected:
                    raise ValueError(f'目标已有不同清单：{copy}')
                if not copy.exists():
                    atomic_json(copy, expected)
            else:
                if not copy.exists():
                    temporary = copy.with_name('.migration-'+uuid.uuid4().hex)
                    try:
                        shutil.copy2(path, temporary)
                        temporary.replace(copy)
                    finally:
                        temporary.unlink(missing_ok=True)
                if not filecmp.cmp(path, copy, shallow=False):
                    raise ValueError(f'目标已有不同文件或副本校验失败：{copy}')


def copy_ledger(data, source, target, moves):
    old = update_state(data, source)/'update.sqlite3'
    if not old.is_file():
        return 0
    new = update_state(data, target)/'update.sqlite3'
    new.parent.mkdir(parents=True, exist_ok=True)
    temporary = new.with_name('.migration-'+uuid.uuid4().hex)
    try:
        with closing(sqlite3.connect(old.as_uri()+'?mode=ro', uri=True)) as original, closing(sqlite3.connect(temporary)) as copied:
            original.backup(copied)
            rows = copied.execute('SELECT talker,key,payload,old_source FROM messages').fetchall()
            for talker, key, payload, location in rows:
                mapped = remap(location, moves)
                mapped_payload = remap(json.loads(payload), moves)
                if mapped != location or mapped_payload != json.loads(payload):
                    copied.execute('UPDATE messages SET old_source=?,payload=? WHERE talker=? AND key=?',
                                   (mapped, json.dumps(mapped_payload, ensure_ascii=False), talker, key))
            copied.commit()
            if copied.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('新去重索引校验失败')
            if new.is_file():
                with closing(sqlite3.connect(new.as_uri()+'?mode=ro', uri=True)) as existing:
                    if any(existing.execute(f'SELECT * FROM {table} ORDER BY 1,2').fetchall() !=
                           copied.execute(f'SELECT * FROM {table} ORDER BY 1,2').fetchall()
                           for table in ('metadata', 'messages')):
                        raise ValueError(f'目标目录已有不同的去重索引：{new}')
        if not new.exists():
            temporary.replace(new)
        return len(rows)
    finally:
        temporary.unlink(missing_ok=True)


def listeners(ports):
    for port in ports:
        with socket.socket() as connection:
            connection.settimeout(.5)
            if connection.connect_ex(('127.0.0.1', port)) == 0:
                return True
    return False


def configure(data, root, executable='', config_path=''):
    data, root = Path(data).resolve(), Path(root).expanduser()
    if not root.is_absolute() or not Path(root.anchor).is_dir():
        raise ValueError('请选择存在的磁盘上的完整资料根目录')
    root = root.resolve()
    if root == Path(root.anchor) or root.is_relative_to(data.parent) or data.parent.is_relative_to(root):
        raise ValueError('请选择独立于项目目录的资料文件夹')
    settings_path = data/'assistant/settings.json'
    paths_path = data/'flow/device-paths.json'
    assistant = read_config(settings_path)
    standalone = read_config(paths_path)
    defaults = device_defaults()
    exe = executable or assistant.get('weflow_executable') or standalone.get('weflow_executable') or defaults['weflow_executable']
    config_path = Path(config_path or assistant.get('weflow_config') or standalone.get('weflow_config') or defaults['weflow_config'])
    if not config_path.is_absolute() or not config_path.is_file():
        raise ValueError('请先打开 WeFlow 连接本机微信，再运行首次配置')
    if not exe or not Path(exe).is_absolute() or not Path(exe).is_file():
        raise ValueError('未找到 WeFlow.exe，请通过 --weflow-executable 指定程序路径')
    if root == Path(exe).resolve().parent or root.is_relative_to(Path(exe).resolve().parent):
        raise ValueError('资料根目录须与 WeFlow 安装目录分开')
    weflow = read_config(config_path)
    cache, models = root/'Cache', root/'Models'
    export, manual = root/WORKDESK_EXPORTS, root/WEFLOW_EXPORTS
    from .local_voice import model_directory
    old_model = model_directory({**assistant, 'weflow_config': str(config_path), 'weflow_executable': exe})
    exports = [(data/'assistant', assistant.get('export_directory')), (data, standalone.get('export_directory'))]
    pairs = [(weflow.get('cachePath'), cache), (weflow.get('exportPath'), manual), (old_model, models/'sensevoice')]
    pairs.extend((source, export) for _, source in exports)
    moves = []
    for raw, target in pairs:
        if not raw:
            continue
        path = Path(raw)
        if not path.is_absolute():
            path = config_path.parent/path
        source = path.resolve()
        if source == target or not source.is_dir() or (source, target) in moves:
            continue
        if target.is_relative_to(source) or source.is_relative_to(target):
            raise ValueError(f'迁移前后目录不能互相包含：{source}')
        moves.append((source, target))
    paths = dict(data_root=str(root), export_directory=str(export), weflow_executable=exe, weflow_config=str(config_path))
    next_weflow = {**weflow, 'cachePath': str(cache), 'exportPath': str(manual),
                   'whisperModelDir': str(models/'sensevoice'), 'httpApiEnabled': True, 'httpApiHost': '127.0.0.1'}
    if not next_weflow.get('httpApiToken'):
        next_weflow['httpApiToken'] = secrets.token_urlsafe(32)
    next_assistant = {**assistant, **paths, 'voice_model_directory': ''}
    next_standalone = {**standalone, **paths}
    workdesk_changed = next_assistant != assistant or next_standalone != standalone or bool(moves)
    if workdesk_changed and listeners((8770, 8771)):
        raise ValueError('请先关闭本机工作台和更新助手，再配置或迁移资料')
    if next_weflow != weflow and os.name == 'nt':
        processes = subprocess.check_output(['tasklist', '/FI', 'IMAGENAME eq WeFlow.exe', '/FO', 'CSV', '/NH'])
        if b'"WeFlow.exe"' in processes or listeners((int(weflow.get('httpApiPort', 5031)),)):
            raise ValueError('请先从系统托盘退出 WeFlow，再配置或迁移资料')
    for path in (cache, models, export, manual):
        if path.is_symlink() or path.is_junction():
            raise ValueError(f'请选择实际的资料目录：{path}')
        path.mkdir(parents=True, exist_ok=True)
    for source, target in moves:
        copy_folder(source, target, moves)
    ledger_rows = 0
    for state, previous in exports:
        if previous and Path(previous).resolve() != export:
            ledger_rows += copy_ledger(state, Path(previous).resolve(), export, moves)
    changes = []
    if moves:
        for pattern in ('assistant/jobs/*.json', 'flow/jobs/*.json'):
            for job in data.glob(pattern):
                changes.append((job, remap(read_config(job), moves)))
    changes.extend([(config_path, next_weflow), (paths_path, next_standalone), (settings_path, next_assistant)])
    changes = [(path, value) for path, value in changes if read_config(path) != value]
    backup = data/'backups'/('device-setup-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8])
    originals = {}
    if changes:
        backup.mkdir(parents=True)
        for index, (path, _) in enumerate(changes):
            if path.is_file():
                originals[path] = backup/f'{index}-{path.name}'
                shutil.copy2(path, originals[path])
        atomic_json(backup/'paths.json', {str(k): v.name for k,v in originals.items()})
    written = []
    try:
        for path, value in changes:
            atomic_json(path, value)
            written.append(path)
    except BaseException:
        for path in reversed(written):
            if path in originals:
                atomic_json(path, read_config(originals[path]))
            else:
                path.unlink(missing_ok=True)
        raise
    return {'root': str(root), 'copied_folders':len(moves), 'ledger_rows':ledger_rows,
            'backup':str(backup) if changes else ''}
