"""Read-only fallback for WeChat OPUS_RAW_V1 voices unsupported by WeFlow HTTP.

Use the installed WeFlow database worker and decoder binaries; never change its
installation or write decrypted database keys/audio to disk.
"""
import base64
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import threading
import wave

_lock = threading.Lock()


def _runtime(exe, root):
    archive = exe.parent/'resources/app.asar'
    stamp = str(archive.stat().st_mtime_ns)
    marker = root/'ready.txt'
    with _lock:
        if marker.exists() and marker.read_text() == stamp:
            return
        root.mkdir(parents=True, exist_ok=True)
        with archive.open('rb') as stream:
            _, header_size, _, json_size = struct.unpack('<IIII', stream.read(16))
            if json_size > 32*1024**2:
                raise ValueError('WeFlow归档头过大')
            tree = json.loads(stream.read(json_size))
            def extract(node, prefix=''):
                for name, entry in node.get('files', {}).items():
                    if name in ('.', '..') or '/' in name or '\\' in name:
                        raise ValueError('WeFlow归档路径无效')
                    relative = prefix+name
                    if 'files' in entry:
                        extract(entry, relative+'/')
                    elif relative == 'dist-electron/wcdbWorker.js' or relative.startswith('node_modules/koffi/'):
                        target = root/relative
                        target.parent.mkdir(parents=True, exist_ok=True)
                        if entry.get('unpacked'):
                            shutil.copyfile(archive.parent/'app.asar.unpacked'/relative, target)
                        else:
                            stream.seek(8+header_size+int(entry['offset']))
                            target.write_bytes(stream.read(entry['size']))
            extract(tree)
        source = archive.parent/'app.asar.unpacked/node_modules/@koromix/koffi-win32-x64'
        shutil.copytree(source, root/'node_modules/@koromix/koffi-win32-x64', dirs_exist_ok=True)
        shutil.copyfile(Path(__file__).with_name('voice_reader.cjs'), root/'voice_reader.cjs')
        marker.write_text(stamp)


def raw_voices(config, config_path, talker, messages, root):
    from .local_token import read_token
    exe = Path(config.get('weflow_executable', ''))
    if os.name != 'nt' or not exe.is_file():
        raise ValueError('Opus语音读取需要本机WeFlow程序')
    _runtime(exe, root)
    settings = json.loads(Path(config_path).read_text('utf8'))
    payload = dict(accountDir=str(Path(settings['dbPath'])/settings['myWxid']),
                   key=read_token(settings['decryptKey'], config_path),
                   resourcesPath=str(exe.parent/'resources/resources'),
                   talker=talker, selfId=settings['myWxid'].rsplit('_', 1)[0],
                   messages=[{k:m.get(k) for k in ('localId', 'serverId', 'createTime', 'senderUsername')} for m in messages])
    result = subprocess.run([str(exe), str(root/'voice_reader.cjs')],
                            input=json.dumps(payload).encode(), capture_output=True,
                            env={**os.environ, 'ELECTRON_RUN_AS_NODE':'1'},
                            creationflags=subprocess.CREATE_NO_WINDOW, timeout=180)
    marker = b'WCWD_VOICE_RESULT:'
    if result.returncode or marker not in result.stdout:
        raise ValueError('WeFlow原始语音读取失败，未生成转写')
    if len(result.stdout) > 64*1024**2:
        raise ValueError('原始语音批次过大')
    data = json.loads(result.stdout.rsplit(marker, 1)[1].splitlines()[0])
    return {str(k):base64.b64decode(v, validate=True) for k,v in data.items()}


def _crc(data):
    value = 0
    for byte in data:
        value ^= byte << 24
        for _ in range(8):
            value = ((value << 1) ^ (0x04c11db7 if value & 0x80000000 else 0)) & 0xffffffff
    return value


def _page(packet, sequence, flags, granule):
    laces = [255]*(len(packet)//255)+[len(packet)%255]
    if len(laces)>255:
        raise ValueError('Opus音频帧过大')
    data = b'OggS'+bytes([0, flags])+struct.pack('<QII', granule, 1, sequence)+bytes(4)+bytes([len(laces)])+bytes(laces)+packet
    return data[:22]+struct.pack('<I', _crc(data))+data[26:]


def opus_to_wav(audio, config):
    if not audio.startswith(b'#!OPUS_RAW_V1') or not 16<=len(audio)<=25*1024**2:
        raise ValueError('不支持的原始语音格式')
    rate_index, channels, reserved = audio[13:16]
    if rate_index>4 or channels not in (1,2) or reserved:
        raise ValueError('Opus语音头无效')
    rate = (8000,12000,16000,24000,48000)[rate_index]
    packets=[]; offset=16
    while offset<len(audio):
        if offset+2>len(audio):raise ValueError('Opus语音帧头不完整')
        length=int.from_bytes(audio[offset:offset+2], 'little');offset+=2
        if not length or offset+length>len(audio):
            raise ValueError('Opus语音丢帧或不完整，未生成转写')
        packets.append(audio[offset:offset+length]);offset+=length
    if not packets:raise ValueError('Opus语音为空')
    output = [_page(b'OpusHead'+struct.pack('<BBHIhB',1,channels,0,rate,0,0),0,2,0),
              _page(b'OpusTags'+struct.pack('<II',0,0),1,0,0)]
    granule=0
    for index, packet in enumerate(packets):
        mode=packet[0]>>3; code=packet[0]&3
        samples=(120<<(mode&3)) if mode>=16 else ((480<<(mode&1)) if mode>=12 else (2880 if mode&3==3 else 480<<(mode&3)))
        if code==3 and len(packet)<2:raise ValueError('Opus音频帧不完整')
        frames=1 if code==0 else (packet[1]&63 if code==3 else 2)
        if not 0<samples*frames<=5760:raise ValueError('Opus音频帧时长无效')
        granule+=samples*frames
        if granule>600*48000:raise ValueError('语音超过10分钟')
        output.append(_page(packet,index+2,4 if index==len(packets)-1 else 0,granule))
    exe=Path(config.get('weflow_executable',''))
    ffmpeg=exe.parent/'resources/app.asar.unpacked/node_modules/ffmpeg-static/ffmpeg.exe'
    if not ffmpeg.is_file():raise ValueError('未找到WeFlow自带的音频解码器')
    decoded=subprocess.run([str(ffmpeg),'-v','error','-i','pipe:0','-f','s16le','-ar','16000','-ac','1','pipe:1'],
                           input=b''.join(output),capture_output=True,timeout=60,
                           creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if decoded.returncode or not decoded.stdout:raise ValueError('Opus音频解码失败')
    buffer=io.BytesIO()
    with wave.open(buffer,'wb') as wav:
        wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(16000);wav.writeframes(decoded.stdout)
    return buffer.getvalue()
