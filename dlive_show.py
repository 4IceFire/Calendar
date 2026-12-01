"""Bounded offline show layout parser. No device I/O or filesystem extraction.

Contiguous ordinal-preserving stereo AUX model, not a vendor live getter.
Adapted from the locally owned standalone topology inspector.
"""
import copy
import re
import gzip
import hashlib
import io
import tarfile
import zlib

MIX = 'Show/MixConfig/MixConfig.dat'
CURRENT = 'Show/Scenes/StageBoxScene65535.tar.gz'
SIGNATURE = b'Input Mixer\0'
FIELDS = ('monoGroup', 'stereoGroup', 'monoFX', 'stereoFX', 'monoAux', 'stereoAux',
          'combinedMain', 'mainType', 'stereoMatrix', 'monoMatrix', 'stereoPAFL')


class Rejected(ValueError):
    def __init__(self, code, detail):
        self.code = code
        super().__init__(detail)


def require(condition, code, detail):
    if not condition:
        raise Rejected(code, detail)


def parse_config(config):
    require(len(config) == 13, 'mixconfig-length', 'Expected exactly 13 bytes')
    require(config[0] == 1, 'mixconfig-version', 'Only observed MixConfig version 1 supported')
    require(config[12] == 0x17, 'mixconfig-tail', 'Unknown tail; only observed 0x17 supported')
    c = dict(zip(FIELDS, config[1:12]))
    require(all(c[k] % 2 == 0 for k in ('monoGroup', 'monoFX', 'monoAux', 'monoMatrix')),
            'mixconfig-mono-parity', 'Odd mono counts unsupported')
    require(c['combinedMain'] in (0, 1), 'mixconfig-main-strips', 'Main strips must be 0 or 1')
    require(c['mainType'] in range(7), 'mixconfig-main-type', 'Unknown Main type')
    require(c['stereoPAFL'] in (1, 2), 'mixconfig-pafl', 'Only PAFL counts 1 and 2 supported')
    require(c['monoFX'] + 2 * c['stereoFX'] <= 16, 'mixconfig-fx-limit', 'Conservative FX leg limit 16')
    slots = (c['monoGroup'] + 2*c['stereoGroup'] + c['monoFX'] + 2*c['stereoFX'] +
             c['monoAux'] + 2*c['stereoAux'] + c['monoMatrix'] + 2*c['stereoMatrix'] +
             2*c['stereoPAFL'] + (0, 2, 4, 4, 4, 6, 4)[c['mainType']])
    require(slots <= 64, 'mixconfig-slot-limit', 'Documented slot ordering exceeds 64 slots')
    return c


def input_header(data):
    require(data.count(SIGNATURE) == 1, 'input-mixer-signature', 'Expected exactly one Input Mixer label')
    start = data.index(SIGNATURE)
    length = int.from_bytes(data[max(0, start-2):start], 'big')
    require(start >= 2 and length >= len(SIGNATURE) + 12 and start + length <= len(data),
            'input-mixer-frame', 'Missing, short or truncated labelled frame')
    header = data[start + len(SIGNATURE):start + len(SIGNATURE) + 12]
    require(header[0] == 3, 'input-mixer-version', 'Only observed Input Mixer v3 supported')
    return header


NAME_LABEL = b'Stereo Aux Channel Name Colour Manager'
NAME_CAPACITY = 32


def optional_aux_names(data, allocated):
    # Metadata remains optional and can never change core header validity.
    absent = {'status': 'unsupported', 'reason': 'missing-record'}
    if NAME_LABEL not in data:
        return absent, []
    if data.count(NAME_LABEL) != 1:
        return {'status': 'invalid', 'reason': 'duplicate-label'}, []
    start = data.index(NAME_LABEL)
    length = int.from_bytes(data[max(0, start-2):start], 'big')
    if start < 2 or length < len(NAME_LABEL) + 2:
        return {'status': 'invalid', 'reason': 'record-frame'}, []
    if start + length > len(data):
        return {'status': 'invalid', 'reason': 'record-truncated'}, []
    suffix = start + len(NAME_LABEL)
    if data[suffix] != 0:
        return {'status': 'invalid', 'reason': 'label-terminator'}, []
    if data[suffix+1] != 1:
        return {'status': 'unsupported', 'reason': 'record-version'}, []
    body_length = length - len(NAME_LABEL) - 2
    if body_length % 10:
        return {'status': 'invalid', 'reason': 'record-length'}, []
    capacity = body_length // 10
    if not 0 <= allocated <= capacity:
        return {'status': 'invalid', 'reason': 'allocation-exceeds-capacity'}, []
    if capacity != NAME_CAPACITY:
        return {'status': 'unsupported', 'reason': 'storage-capacity', 'observedStorageCapacity': capacity}, []
    slots_start = suffix + 2
    slots = [data[slots_start+i*9:slots_start+(i+1)*9] for i in range(NAME_CAPACITY)]
    colours = data[slots_start+NAME_CAPACITY*9:start+length]
    if any(b'\0' not in slot or not all(32 <= value <= 126 for value in slot.split(b'\0', 1)[0])
           for slot in slots):
        return {'status': 'invalid', 'reason': 'name-slot'}, []
    if any(colour not in range(8) for colour in colours):
        return {'status': 'unsupported', 'reason': 'colour-id'}, []
    names = [slot.split(b'\0', 1)[0].decode('ascii') for slot in slots]
    metadata = {'status': 'supported', 'storageCapacity': NAME_CAPACITY, 'allocatedCount': allocated,
                'labelOffset': start, 'recordPayloadBytes': length, 'recordVersion': 1,
                'storageSlots': [{'number': i+1, 'allocated': i < allocated,
                                  'rawNameSlotHex': slot.hex(), 'colourID': colours[i]}
                                 for i, slot in enumerate(slots)]}
    return metadata, [{'offlineName': names[i], 'offlineColourID': colours[i]} for i in range(allocated)]


def unpack(blob, root, expanded_limit, member_limit):
    """Bounded gzip + strict basic TAR. Never extracts to the filesystem.

    Parse one raw header at a time: TarFile iteration may silently consume
    extended headers; these must instead be explicitly refused here.
    """
    with gzip.GzipFile(fileobj=io.BytesIO(blob), mode='rb') as stream:
        raw = stream.read(expanded_limit + 1)
    require(len(raw) <= expanded_limit, 'archive-expanded-limit', 'Expanded TAR exceeds limit')
    files, seen = {}, set()
    pos = 0
    while True:
        require(pos + 512 <= len(raw), 'archive-truncated', 'Missing TAR header/terminator')
        block = raw[pos:pos+512]
        if block == bytes(512):
            require(pos + 1024 <= len(raw) and raw[pos+512:pos+1024] == bytes(512),
                    'archive-truncated', 'TAR requires two zero terminator blocks')
            require(len(raw) % 512 == 0 and not any(raw[pos:]),
                    'archive-trailing', 'Nonzero or unaligned bytes after TAR terminator')
            break
        info = tarfile.TarInfo.frombuf(block, encoding='ascii', errors='strict')
        require(info.type in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE),
                'archive-type', 'Only basic regular files and directories supported (no links/extensions/sparse)')
        name = info.name
        require(name and all(32 <= ord(c) <= 126 for c in name) and
                not any(c in name for c in ('\\', ':')) and
                all(part not in ('', '.', '..') for part in name.split('/')) and
                (root is None or name == root or name.startswith(root + '/')),
                'archive-path', 'Noncanonical or unexpected archive member path')
        require(name not in seen, 'archive-duplicate', 'Duplicate archive member path')
        seen.add(name)
        require(len(seen) <= 4096, 'archive-count-limit', 'More than 4096 TAR members')
        require(0 <= info.size <= member_limit, 'archive-member-limit', 'TAR member exceeds bound')
        require(not info.isdir() or info.size == 0, 'archive-type', 'Directory contains a payload')
        start = pos + 512
        end = start + info.size
        next_pos = start + ((info.size + 511) // 512) * 512
        require(next_pos <= len(raw), 'archive-truncated', 'Truncated TAR member')
        require(not any(raw[end:next_pos]), 'archive-trailing', 'Nonzero TAR payload padding')
        if info.isfile():
            files[name] = raw[start:end]
        pos = next_pos
    for name in seen:
        parts = name.split('/')
        require(not any('/'.join(parts[:i]) in files for i in range(1, len(parts))),
                'archive-path-conflict', 'Regular file is also an archive path ancestor')
    return files


def parse_show(blob):
    """Validate bounded uploaded bytes; retain only compact layout metadata."""
    require(type(blob) is bytes and len(blob) <= 16*1024*1024,
            'archive-compressed-limit', 'Show upload must be bytes of at most 16 MiB')
    try:
        files = unpack(blob, 'Show', 32*1024*1024, 8*1024*1024)
        require(all(k in files for k in ('Show/Version.dat', MIX, CURRENT)),
                'required-member', 'Missing required show/current layout files')
        require(files['Show/Version.dat'] in (b'14', b'14\n'), 'show-version', 'Unsupported show version')
        config = files[MIX]
        counts = parse_config(config)
        scenes = unpack(files[CURRENT], None, 8*1024*1024, 4*1024*1024)
        require(set(scenes) == {'StageBoxScene65535.dat'}, 'current-scene-members', 'Unsupported current scene members')
        data = scenes['StageBoxScene65535.dat']
        expected = bytes([3, *config[1:7], config[10], config[9], config[8], config[7], config[11]])
        require(input_header(data) == expected, 'current-config-disagreement', 'Current scene and show layout disagree')
        metadata, names = optional_aux_names(data, counts['stereoAux'])
        require(metadata['status'] == 'supported', 'required-names', 'Unsupported or malformed required stereo AUX names')
        return dict(schemaVersion=1, mixConfigHex=config.hex(),
                    names=[n['offlineName'] for n in names], sha256=hashlib.sha256(blob).hexdigest())
    except (OSError, EOFError, tarfile.TarError, UnicodeError, zlib.error) as exc:
        raise ValueError('Malformed show archive') from exc


BINDING_KEYS = ('dlive_ip', 'dlive_port', 'dlive_pan_port', 'dlive_midi_channel')
BINDING_DEFAULTS = ('', 51325, 51321, 1)


def binding(cfg):
    return {key: cfg.get(key, default) for key, default in zip(BINDING_KEYS, BINDING_DEFAULTS)}


def validate_layout(layout, cfg):
    if layout is None:
        return None
    require(isinstance(layout, dict) and set(layout) == {'schemaVersion', 'mixConfigHex', 'names', 'sha256', 'binding'},
            'layout-schema', 'Invalid imported layout metadata')
    require(type(layout['schemaVersion']) is int and layout['schemaVersion'] == 1,
            'layout-version', 'Unsupported layout metadata version')
    require(isinstance(layout['mixConfigHex'], str) and re.fullmatch('[0-9a-f]{26}', layout['mixConfigHex']),
            'layout-config', 'Invalid layout MixConfig')
    c = parse_config(bytes.fromhex(layout['mixConfigHex']))
    names = layout['names']
    require(isinstance(names, list) and len(names) == c['stereoAux'] and all(
        isinstance(n, str) and len(n) <= 8 and all(32 <= ord(ch) <= 126 for ch in n) for n in names),
        'layout-names', 'Invalid imported AUX names')
    require(isinstance(layout['sha256'], str) and re.fullmatch('[0-9a-f]{64}', layout['sha256']),
            'layout-digest', 'Invalid archive digest')
    require(layout['binding'] == binding(cfg) and all(type(layout['binding'][k]) is type(v) for k, v in binding(cfg).items()),
            'layout-binding', 'Mixer binding changed; reimport the show layout')
    require(c['stereoAux'] <= 31, 'layout-allocation', 'Unsupported stereo AUX allocation')
    return copy.deepcopy(layout)


def import_layout(cfg, blob):
    result = copy.deepcopy(cfg)
    result['dlive_show_layout'] = dict(parse_show(blob), binding=binding(cfg))
    derive_mappings(result)
    return result


def derive_mappings(cfg):
    layout = validate_layout(cfg.get('dlive_show_layout'), cfg)
    if layout is None:
        return
    mapping = slots(layout)
    auxes = cfg.get('dlive_auxes', [])
    require(isinstance(auxes, list) and all(isinstance(a, dict) for a in auxes),
            'layout-mappings', 'AUX mappings must be a list of objects')
    for aux in auxes:
        if aux.get('stereo'):
            require(type(aux.get('bus')) is int and aux['bus'] in mapping, 'layout-aux', 'Configured stereo AUX is absent from imported layout')
            aux['pan_bus_slot'] = mapping[aux['bus']]


def slots(layout):
    config = bytes.fromhex(layout['mixConfigHex'])
    c = parse_config(config)
    base = c['monoGroup'] + 2*c['stereoGroup'] + c['monoFX'] + c['monoAux'] + 2*c['stereoFX']
    return {n+1: base + 2*n for n in range(c['stereoAux'])}
