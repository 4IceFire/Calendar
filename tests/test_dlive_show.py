"""Synthetic show bytes only; no venue scene data."""
import gzip
import io
import tarfile
import unittest


def archive(files):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode='w', format=tarfile.USTAR_FORMAT) as tar:
        for name, data in files:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return gzip.compress(stream.getvalue(), mtime=0)


def show(names=('Lower', 'Target', 'Upper'), config=bytes.fromhex('01000000000003000100000117'), version=b'14', extra=(), capacity=32, name_version=1, mutate_scene=None):
    header = bytes([3, *config[1:7], config[10], config[9], config[8], config[7], config[11]])
    label = b'Stereo Aux Channel Name Colour Manager\0' + bytes([name_version])
    slots = b''.join(n.encode('ascii').ljust(9, b'\0') for n in names)
    slots += bytes((capacity-len(names))*9)
    record = label + slots + bytes(capacity)
    input_record = b'Input Mixer\0' + header
    scene = len(input_record).to_bytes(2, 'big') + input_record + len(record).to_bytes(2, 'big') + record
    if mutate_scene:
        scene = mutate_scene(scene)
    nested = archive([('StageBoxScene65535.dat', scene)])
    return archive([('Show/Version.dat', version), ('Show/MixConfig/MixConfig.dat', config),
                    ('Show/Scenes/StageBoxScene65535.tar.gz', nested), *extra])


class ShowConfigurationTests(unittest.TestCase):
    def test_import_binds_and_derives_only_existing_stereo_rows(self):
        import dlive_show
        from personal_mixes import validate_config
        from test_dlive import config
        cfg = config(12345)
        before = dict(cfg['dlive_auxes'][0])
        updated = dlive_show.import_layout(cfg, show())
        result = validate_config(updated)
        self.assertEqual(result['dlive_auxes'], [dict(before, pan_bus_slot=2, group='', icon='', colour='', order=1)])
        self.assertEqual(len(result['dlive_channels']), 1)
        self.assertEqual(result['dlive_show_layout']['binding'], dlive_show.binding(cfg))
        altered = dict(result, dlive_port=12346)
        with self.assertRaises(ValueError):
            validate_config(altered)
        altered = dict(result, dlive_show_layout=dict(result['dlive_show_layout'], schemaVersion=2))
        with self.assertRaises(ValueError):
            validate_config(altered)


class ShowParserTests(unittest.TestCase):
    def test_bounded_archive_versions_paths_duplicates_and_malformed_names_reject(self):
        import dlive_show
        bad = [b'not gzip', show(version=b'15'), show(extra=[('Show/MixConfig/MixConfig.dat', b'x')]),
               show(extra=[('Show/../outside', b'x')]), show(extra=[('/absolute', b'x')]),
               show(extra=[('Show/C:\\path', b'x')]), show(names=('123456789', 'Target', 'Upper')),
               show(config=bytes.fromhex('02000000000003000100000117')),
               gzip.compress(bytes(32*1024*1024+512), mtime=0)]
        for blob in bad:
            with self.subTest(size=len(blob)), self.assertRaises(ValueError):
                dlive_show.parse_show(blob)
        with self.assertRaises(ValueError):
            dlive_show.parse_show(bytes(16*1024*1024+1))
        nested = archive([('StageBoxScene65535.dat', b'bad current scene')])
        blob = archive([('Show/Version.dat', b'14'), ('Show/MixConfig/MixConfig.dat', bytes.fromhex('01000000000003000100000117')),
                        ('Show/Scenes/StageBoxScene65535.tar.gz', nested)])
        with self.assertRaises(ValueError):
            dlive_show.parse_show(blob)

    def test_required_name_versions_capacity_current_header_and_link_members_reject(self):
        import dlive_show
        for blob in (show(capacity=31), show(capacity=33), show(name_version=2),
                     show(mutate_scene=lambda s: s.replace(b'Input Mixer', b'Unsupported')),
                     show(mutate_scene=lambda s: s.replace(b'Input Mixer\0\3', b'Input Mixer\0\4')),
                     show(mutate_scene=lambda s: s+s),
                     show(mutate_scene=lambda s: s.replace(b'Target', b'Bad\x01xx'))):
            with self.subTest(size=len(blob)), self.assertRaises(ValueError):
                dlive_show.parse_show(blob)
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE):
            stream = io.BytesIO()
            with tarfile.open(fileobj=stream, mode='w', format=tarfile.USTAR_FORMAT) as tar:
                info = tarfile.TarInfo('Show/link')
                info.type = kind
                info.linkname = '/outside'
                tar.addfile(info)
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                dlive_show.parse_show(gzip.compress(stream.getvalue(), mtime=0))

    def test_metadata_tamper_and_malformed_config_are_validation_errors(self):
        import copy
        import dlive_show
        from personal_mixes import validate_config
        from test_dlive import config
        cfg = dlive_show.import_layout(config(12345), show())
        for field, value in [('schemaVersion', True), ('names', ['short']), ('mixConfigHex', '00'),
                             ('sha256', 'x'*64), ('binding', {})]:
            altered = copy.deepcopy(cfg)
            altered['dlive_show_layout'][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_config(altered)
        for auxes in (None, {}, [None], [dict(bus=[], stereo=True, channel=2002)]):
            altered = copy.deepcopy(cfg)
            altered['dlive_auxes'] = auxes
            with self.subTest(auxes=auxes), self.assertRaises(ValueError):
                validate_config(altered)

    def test_bytes_parse_required_current_layout_and_names_without_live_authority(self):
        import dlive_show
        result = dlive_show.parse_show(show())
        self.assertEqual(result['schemaVersion'], 1)
        self.assertEqual(result['names'], ['Lower', 'Target', 'Upper'])
        self.assertEqual(dlive_show.slots(result), {1: 0, 2: 2, 3: 4})
        self.assertNotIn('liveCommissioningAllowed', result)
        self.assertEqual(result['mixConfigHex'], '01000000000003000100000117')
        self.assertEqual(len(result['sha256']), 64)
