from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from workdesk.device_paths import default_data_root, read_config, update_state
from workdesk.device_setup import configure
from workdesk.flow_config import atomic_json


class DeviceSetupTests(unittest.TestCase):
    def test_new_windows_device_uses_wfdata_on_available_drive(self):
        c_drive, d_drive = Path('C:/'), Path('D:/')
        with patch.dict('os.environ', {'SystemDrive': 'C:'}), patch.object(Path, 'is_dir', return_value=False):
            for drives, expected in [([c_drive, d_drive], d_drive), ([c_drive], c_drive)]:
                with self.subTest(drives=drives), patch('workdesk.device_paths.fixed_windows_drives', return_value=drives):
                    self.assertEqual(default_data_root({}), expected/'WFData')

    def test_standalone_weflow_cache_is_not_used_as_new_workdesk_root(self):
        with tempfile.TemporaryDirectory() as temp:
            legacy = Path(temp)/'WeFlow'
            cache = legacy/'Cache'
            cache.mkdir(parents=True)
            with patch('workdesk.device_paths.fixed_windows_drives', return_value=[]), patch('workdesk.local_voice.documents_directory', return_value=Path(temp)):
                self.assertEqual(default_data_root({'cachePath': str(cache)}), Path(temp)/'WFData')
                (legacy/'Exports').mkdir()
                self.assertEqual(default_data_root({'cachePath': str(cache)}), legacy)

    def test_moving_existing_exports_preserves_messages_and_attachment_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            data = base/'repo/data'
            old = base/'old/Exports'
            new_root = base/'new'
            increment = old/'increments/group@chatroom'
            increment.mkdir(parents=True)
            message = increment/'1-message.md'
            message.write_text('message', encoding='utf8')
            inventory = increment/'inventory-test.json'
            atomic_json(inventory, {'messages':{'id':{'source':str(message)}}})
            config = base/'WeFlow-config.json'
            atomic_json(config, {'dbPath':str(base/'wechat'), 'httpApiToken':'existing'})
            executable = base/'program/WeFlow.exe'
            executable.parent.mkdir()
            executable.touch()
            assistant = data/'assistant'
            settings = assistant/'settings.json'
            atomic_json(settings, {'export_directory':str(old), 'selection':['group@chatroom']})
            job = assistant/'jobs/test.json'
            atomic_json(job, {'export_directory':str(old), 'inventory':str(inventory)})
            state = update_state(assistant, old)
            state.mkdir(parents=True)
            with closing(sqlite3.connect(state/'update.sqlite3')) as db, db:
                db.executescript('CREATE TABLE metadata(key,value); CREATE TABLE messages(talker,key,payload,old_source);')
                db.execute('INSERT INTO metadata VALUES (?,?)', ('account','original'))
                db.execute('INSERT INTO messages VALUES (?,?,?,?)',
                           ('group@chatroom','server:1',json.dumps({'source':str(message)}),str(message)))
            with patch('workdesk.device_setup.listeners',return_value=False), patch('workdesk.device_setup.subprocess.check_output',return_value=b''):
                result = configure(data, new_root, str(executable), str(config))
                again = configure(data, new_root, str(executable), str(config))
            new = new_root/'WorkDeskChatData'
            self.assertEqual(read_config(config)['exportPath'], str(new_root/'WeFlowExports'))
            new_message = new/message.relative_to(old)
            new_inventory = new/inventory.relative_to(old)
            self.assertEqual(result['ledger_rows'], 1)
            self.assertEqual(again['copied_folders'], 0)
            self.assertEqual(read_config(settings)['selection'], ['group@chatroom'])
            self.assertEqual(read_config(config)['httpApiToken'], 'existing')
            self.assertEqual(read_config(job)['inventory'],str(new_inventory))
            self.assertEqual(read_config(new_inventory)['messages']['id']['source'],str(new_message))
            self.assertEqual(new_message.read_bytes(),message.read_bytes())
            with closing(sqlite3.connect(update_state(assistant,new)/'update.sqlite3')) as db:
                self.assertEqual(db.execute('SELECT old_source FROM messages').fetchone()[0],str(new_message))
                self.assertEqual(db.execute('SELECT value FROM metadata').fetchone()[0],'original')
