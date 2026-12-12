"""Paths belong to this device, independent of the selected model profile."""
from contextlib import closing
import json, os
import hashlib, sqlite3
from pathlib import Path
from .store import DeskError

DATA_ROOT_NAME = 'WFData'
WORKDESK_EXPORTS = 'WorkDeskChatData'
WEFLOW_EXPORTS = 'WeFlowExports'


def default_weflow_config():
    return Path(os.environ.get('APPDATA', str(Path.home()))) / 'weflow/WeFlow-config.json'


def read_config(path):
    return json.loads(Path(path).read_text('utf8')) if Path(path).is_file() else {}


def fixed_windows_drives():
    if os.name != 'nt':
        return []
    import ctypes

    kernel = ctypes.windll.kernel32
    mask = kernel.GetLogicalDrives()
    roots = [f'{chr(65+i)}:/' for i in range(26) if mask & (1 << i)]
    return [Path(root) for root in roots if kernel.GetDriveTypeW(root) == 3]


def default_data_root(config=None):
    from .local_voice import documents_directory
    config = config if config is not None else read_config(default_weflow_config())
    for field, names in [('cachePath', {'cache'}), ('exportPath', {WEFLOW_EXPORTS.casefold(), 'manualexports'})]:
        path = Path(config.get(field) or '')
        if path.is_absolute() and path.name.casefold() in names and path.is_dir():
            root = path.parent
            # Standalone WeFlow installs can already have a Cache folder.
            if root.name.casefold() == DATA_ROOT_NAME.casefold() or any((root/name).is_dir() for name in (WORKDESK_EXPORTS, 'Exports')):
                return root
    drives = fixed_windows_drives()
    preferred = Path('D:/')
    system = Path(os.environ.get('SystemDrive', 'C:') + '/')
    ordered = [drive for drive in dict.fromkeys([preferred, system, *drives]) if drive in drives]
    for drive in ordered:
        existing = drive/DATA_ROOT_NAME
        if any((existing/name).is_dir() for name in (WORKDESK_EXPORTS, 'Exports')):
            return existing
    return (ordered[0] if ordered else documents_directory())/DATA_ROOT_NAME


def discover_weflow():
    if os.name != 'nt':
        return ''
    import winreg

    candidates = []
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for base in ('SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\App Paths',
                     'SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall'):
            try:
                with winreg.OpenKey(hive, base) as entries:
                    names = [winreg.EnumKey(entries, i) for i in range(winreg.QueryInfoKey(entries)[0])]
                    for name in names:
                        if 'weflow' not in name.casefold():
                            continue
                        with winreg.OpenKey(entries, name) as entry:
                            field = None if base.endswith('App Paths') else 'InstallLocation'
                            value = winreg.QueryValueEx(entry, field)[0].strip().strip('"')
                            if value:
                                candidates.append(Path(value) if field is None else Path(value)/'WeFlow.exe')
            except OSError:
                pass
    for variable, relative in [('LOCALAPPDATA', 'Programs/WeFlow'), ('ProgramFiles', 'WeFlow'),
                               ('ProgramFiles(x86)', 'WeFlow')]:
        if os.environ.get(variable):
            candidates.append(Path(os.environ[variable])/relative/'WeFlow.exe')
    for drive in fixed_windows_drives():
        candidates.append(drive/'WeFlow/WeFlow.exe')
    return next((str(path) for path in candidates if path.is_file()), '')


def device_defaults():
    config = default_weflow_config()
    root = default_data_root()
    return {'data_root': str(root), 'export_directory': str(root/WORKDESK_EXPORTS),
            'weflow_config': str(config), 'weflow_executable': discover_weflow()}


def default_export_directory():
    return default_data_root()/WORKDESK_EXPORTS


def load_paths(settings):
    path=settings.path.parent/'device-paths.json'
    saved = read_config(path)
    required = {'data_root', 'export_directory', 'weflow_config', 'weflow_executable'}
    if required <= saved.keys():
        return saved
    return {**device_defaults(), **saved}

def save_paths(settings,payload):
    from .flow_config import atomic_json
    if not isinstance(payload,dict):raise DeskError('设备路径设置格式错误')
    c=load_paths(settings)
    for k in ('export_directory', 'weflow_executable', 'weflow_config'):
        if k not in payload:continue
        v=payload[k]
        if not isinstance(v,str) or len(v)>2000:raise DeskError('路径须为文本')
        v=v.strip()
        if not v and k=='weflow_executable':c[k]='';continue
        p=Path(v)
        if not v or not p.is_absolute():raise DeskError('请填写完整的本机绝对路径')
        if not Path(p.anchor).exists():raise DeskError('路径所在磁盘不存在，请选择本机目录')
        if k=='export_directory':
            if p.exists() and not p.is_dir():raise DeskError('聊天记录路径必须是目录')
            root=settings.path.parents[1].resolve()
            resolved=p.resolve()
            if resolved==root or resolved.is_relative_to(root) or root.is_relative_to(resolved):raise DeskError('聊天记录目录不能包含工作台数据目录或位于其中')
        elif not p.is_file():raise DeskError('WeFlow程序或配置文件不存在，请核对路径')
        c[k]=str(p)
    atomic_json(settings.path.parent/'device-paths.json',c)
    return c

def update_state(root, export):
    """Keep dedup ledgers scoped to their output directory; reuse the legacy ledger."""
    base=Path(root)/'chat-update';target=Path(export).resolve()
    old=base/'update.sqlite3'
    if old.exists():
        with closing(sqlite3.connect(old)) as con:
            row=con.execute("SELECT old_source FROM messages WHERE old_source!='' LIMIT 1").fetchone()
        if row:
            source=Path(row[0])
            for parent in source.parents:
                if parent.name in ('texts','increments') and parent.parent.resolve()==target:return base
    identity=hashlib.sha256(str(target).casefold().encode()).hexdigest()[:16]
    return base/'directories'/identity
