import io
from pathlib import Path
from types import SimpleNamespace
import struct
import unittest
from unittest.mock import patch
import wave

from workdesk.opus_voice import opus_to_wav, _crc


class OpusVoiceTests(unittest.TestCase):
    def test_opus_packets_are_wrapped_with_valid_crc_and_pcm_wav(self):
        audio=b'#!OPUS_RAW_V1'+bytes([2,1,0])+struct.pack('<H',3)+b'\xb8\xff\xfe'
        captured=[]
        def decode(args, **kwargs):
            captured.append(kwargs['input'])
            return SimpleNamespace(returncode=0,stdout=bytes(640),stderr=b'')
        with patch.object(Path,'is_file',return_value=True),patch('workdesk.opus_voice.subprocess.run',side_effect=decode):
            result=opus_to_wav(audio,{'weflow_executable':'WeFlow.exe'})
        with wave.open(io.BytesIO(result),'rb') as wav:
            self.assertEqual((wav.getframerate(),wav.getnchannels(),wav.getnframes()),(16000,1,320))
        data=captured[0];offset=0;pages=[]
        while offset<len(data):
            count=data[offset+26];size=27+count+sum(data[offset+27:offset+27+count])
            page=data[offset:offset+size];pages.append(page)
            self.assertEqual(struct.unpack('<I',page[22:26])[0],_crc(page[:22]+bytes(4)+page[26:]))
            offset+=size
        self.assertEqual(len(pages),3)
        self.assertEqual(pages[-1][5],4)
        self.assertEqual(struct.unpack('<Q',pages[-1][6:14])[0],960)

    def test_truncated_or_missing_packets_are_rejected(self):
        header=b'#!OPUS_RAW_V1'+bytes([2,1,0])
        for suffix in [b'',b'\x01',b'\x05\x00x',b'\x00\x00']:
            with self.subTest(suffix=suffix),self.assertRaises(ValueError):
                opus_to_wav(header+suffix,{})

    def test_other_formats_are_not_mislabelled_as_opus(self):
        with self.assertRaises(ValueError):opus_to_wav(b'#!SILK_V3'+bytes(40),{})


if __name__=='__main__':unittest.main()
