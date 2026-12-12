"""First-use setup, directory migration and diagnostics for this Windows device."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from urllib import error, request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from workdesk.device_paths import WEFLOW_EXPORTS, WORKDESK_EXPORTS, device_defaults, read_config
from workdesk.device_setup import configure


def check(data):
    from workdesk.chat_update import Client
    from workdesk.local_voice import status

    settings = {**device_defaults(), **read_config(data/'assistant/settings.json')}
    exe = Path(settings['weflow_executable'])
    print('资料根目录', settings['data_root'])
    print('WeFlow 程序', str(exe) if exe.is_file() else '未找到')
    print('WeFlow 配置', settings['weflow_config'])
    config = read_config(settings['weflow_config'])
    print('微信账号与数据路径', '已配置' if config.get('myWxid') and Path(config.get('dbPath') or '.').is_dir()
          and config.get('dbPath') else '请先在 WeFlow 连接微信')
    folders = {'Cache':config.get('cachePath'), 'Models':config.get('whisperModelDir'),
               WORKDESK_EXPORTS:settings['export_directory'], WEFLOW_EXPORTS:config.get('exportPath')}
    for name, folder in folders.items():
        expected = Path(settings['data_root'])/name
        if name == 'Models':
            expected /= 'sensevoice'
        current = Path(folder or '.')
        print(name, f'{current}（已配置）' if current == expected and current.is_dir() else f'待核对，预期 {expected}')
    try:
        client = Client(settings['weflow_config'])
        client.get('/api/v1/sessions', {'limit': 1})
        print('WeFlow 本机接口 已连接')
    except (OSError, ValueError, RuntimeError):
        print('WeFlow 本机接口 未连接，请启动 WeFlow 并确认账号可读取')
    voice = status(settings)
    print('SenseVoice 模型', '已找到' if voice['model_found'] else '请在 WeFlow 下载或选择模型')
    print('转写组件', '已安装' if voice['runtime_ready'] else '尚未安装，请运行初始化程序')
    ffmpeg = exe.parent/'resources/app.asar.unpacked/node_modules/ffmpeg-static/ffmpeg.exe'
    opus = False
    if ffmpeg.is_file():
        try:
            result = subprocess.run([str(ffmpeg), '-hide_banner', '-decoders'], capture_output=True, timeout=10)
            opus = result.returncode == 0 and b' opus ' in result.stdout
        except (OSError, subprocess.TimeoutExpired):
            pass
    print('Opus 音频解码', '可用' if opus else '未找到支持 Opus 的 WeFlow 内置解码器')
    website = settings.get('website', 'https://desk.plantisland.cn').rstrip('/')
    opener = request.build_opener(request.ProxyHandler({}))
    try:
        with opener.open(website+'/api/health', timeout=5) as response:
            print('网站连接', f'HTTP {response.status}')
    except error.HTTPError as exc:
        print('网站连接', '已连通，登录后配对' if exc.code == 401 else f'HTTP {exc.code}')
    except (OSError, ValueError):
        print('网站连接 暂时不可达')


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', type=Path, default=ROOT/'data')
    parser.add_argument('--root', type=Path, help='设置或迁移到此资料根目录')
    parser.add_argument('--weflow-executable', default='')
    parser.add_argument('--weflow-config', default='')
    parser.add_argument('--check', action='store_true', help='只检查现有配置')
    args = parser.parse_args()
    if args.check:
        check(args.data)
        return
    defaults = {**device_defaults(), **read_config(args.data/'assistant/settings.json')}
    exe = args.weflow_executable or defaults['weflow_executable']
    if not exe and not args.root:
        exe = input('未找到 WeFlow.exe，请粘贴程序路径：').strip().strip('"')
    root = args.root
    if root is None:
        value = input(f"资料根目录 [{defaults['data_root']}]，按回车使用默认值：").strip().strip('"')
        root = Path(value or defaults['data_root'])
    try:
        result = configure(args.data, root, exe, args.weflow_config)
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__=='__main__':
    main()
