# SPDX-License-Identifier: MIT
from pathlib import Path
import hashlib, struct, sys, tempfile, unittest, zipfile
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
import lisa_stage as stage
from lisa_signed import NotSigned

class Stage(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        sync = patch.object(stage.os, "sync")
        self.sync = sync.start()
        self.addCleanup(sync.stop)
        self.root = Path(folder.name)
        self.reader = self.root/'reader'
        self.reader.write_bytes(b'reader')
        self.raw = b'bare image stage'
        self.header = struct.pack('<8sQ32s16x', b'LISAM1V1', len(self.raw), hashlib.sha256(self.raw).digest())
        self.template = dict(boot_object='m1n1.bin', next_object='m1n1/boot.bin',
                             partitions=[dict(type='EFI', source='esp', format='fat')])
        for name, data in [('READER_SHA256', b'reader'), ('STAGE_SHA256', self.raw)]:
            change = patch.object(stage, name, hashlib.sha256(data).hexdigest())
            change.start()
            self.addCleanup(change.stop)

    def package(self, data, extra=None):
        with zipfile.ZipFile(self.root/'p.zip','w') as z:
            z.writestr('esp/m1n1/boot.bin',data)
            if extra: z.writestr(extra,b'other')
        with zipfile.ZipFile(self.root/'p.zip') as z:
            return stage.preflight(self.template,z,self.reader)

    def test_refuse_mismatched_pair_before_writes(self):
        self.assertEqual(self.package(self.raw), self.header+self.raw)
        for bad in (b'', b'other', self.header+self.raw):
            with self.assertRaises(NotSigned): self.package(bad)
        for extra in ('esp/m1n1/boot.prev','esp/M1N1/BOOT.BIN'):
            with self.assertRaises(NotSigned): self.package(self.raw,extra)
        self.reader.write_bytes(b'legacy')
        with self.assertRaises(NotSigned): self.package(self.raw)

    def test_wrong_paths(self):
        for field in ('boot_object','next_object','partitions'):
            with self.subTest(field=field), patch.dict(self.template,{field:[]}), self.assertRaises(NotSigned):
                self.package(self.raw)

    def test_both_copies_checked(self):
        dest = self.root/'m1n1'
        dest.mkdir()
        (dest/'boot.bin').write_bytes(self.raw)
        blob = self.package(self.raw)
        stage.install(self.root,blob)
        for name in ('boot.bin','boot.prev'):
            p = dest/name
            self.assertEqual(p.read_bytes(),blob)
            p.write_bytes(blob[:-1])
            with self.assertRaises(NotSigned): stage.verify(self.root,blob)
            p.write_bytes(blob)
        stage.verify(self.root,blob)

    def test_unexpected_primary_is_left_alone(self):
        dest = self.root/'m1n1'
        dest.mkdir()
        (dest/'boot.bin').write_bytes(b'other')
        with self.assertRaises(NotSigned): stage.install(self.root,self.header+self.raw)
        self.assertEqual((dest/'boot.bin').read_bytes(),b'other')
        self.assertFalse((dest/'boot.prev').exists())

    def test_stop_after_spare_leaves_primary_unchanged(self):
        dest = self.root/'m1n1'
        dest.mkdir()
        (dest/'boot.bin').write_bytes(self.raw)
        self.sync.side_effect = InterruptedError()
        with self.assertRaises(InterruptedError):
            stage.install(self.root, self.package(self.raw))
        self.assertEqual((dest/'boot.prev').read_bytes(), self.header+self.raw)
        self.assertEqual((dest/'boot.bin').read_bytes(), self.raw)

    def test_boot_object_has_this_reader_and_esp(self):
        import m1n1
        stub = self.root/'stub'
        with patch.object(stage, 'reader', return_value=b'reader'):
            m1n1.build(self.reader, stub, ['chosen.asahi,efi-system-partition=abc', 'chainload=abc;m1n1/boot.bin'])
            stage.verify_boot_object(stub, 'ABC')
            with self.assertRaises(NotSigned): stage.verify_boot_object(stub, 'xyz')
            stub.write_bytes(b'old'+stub.read_bytes())
            with self.assertRaises(NotSigned): stage.verify_boot_object(stub, 'abc')
