"""Validate and store the web packages used by the browser overlay."""

from copy import copy
from dataclasses import dataclass, replace
import json
from hashlib import sha256
from pathlib import Path
import re
import shutil
import stat
import sys
from runpy import run_path
from tempfile import NamedTemporaryFile
from threading import RLock
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile
from zlib import error as CompressionError

from .hud_web_language import STOCK_PACKAGES


WEB_ROOT = Path(__file__).with_name('hud_web')
DEFAULT_ID = 'deadlock-default'
SLUG = re.compile(r'[a-z0-9][a-z0-9-]{0,47}')
FIELD_KEY = re.compile(r'[a-zA-Z][a-zA-Z0-9_]{0,47}')
COLOR = re.compile(r'#[0-9a-fA-F]{6}')
MAX_ARCHIVE = 100 * 1024 * 1024
MAX_EXPANDED = 240 * 1024 * 1024
MAX_ASSET = 48 * 1024 * 1024
MAX_METADATA = 64 * 1024
SOURCE_EXTENSIONS = {'.html', '.htm', '.css', '.js', '.mjs'}
LIVE_TEXT_SCALE_FIELDS = ('rosterNameScale', 'selectedNameScale', 'teamNameScale')
# Upgrade exact official layouts without overwriting installed archives.
STOCK_BATTLE_REPORT_173 = {
    'hud.json': '66de2b603f9ad030c7a6f53c21b8e1dc0627714171af66c74672112489ef483b',
    'battle-report.js': '3913fb4161eba10fadbff41459c5484a3228a8378677ed7ffe1ea831cf2d04c6',
    'overlay.css': '09ff7f8e274a0d85c0419140a1d52898804df7356bac9a0e611db6db5a3de6d7',
    'index.html': '33156bb4bd06aa68718952885903f0c2a4f81c28c3d07197f5a9a1b0896a873e',
}
STOCK_BATTLE_REPORT = {
    'hud.json': 'b860d9f81263dcfbdd82728159a3643c8bb335dd2b5cc1853842a84928d5fdc5',
    'battle-report.js': '3b9c3f7fb4cfaab7a8b4e511832d38e756114b626f23a4e66db3d5709c9bf113',
    'overlay.css': '43fdde7f049ba810bd95f3b146695ef8cb49f21e037b53e72144ca5e8b997b51',
    'index.html': '33156bb4bd06aa68718952885903f0c2a4f81c28c3d07197f5a9a1b0896a873e',
}
STOCK_BATTLE_REPORT_19 = {
    'hud.json': '41e412a27d7409d12d0fc89506ed77e33fb17b4491eb92de5e86faa93beed841',
    'battle-report.js': 'bf8c443007433fde125d0d6aa7551fba7d20da8eae3c41a2c6ded3c4e45cf42d',
    'overlay.css': 'b6c433bf74343789c1d7c87c842c65bb5daa000b439f059a302653de1b96e17b',
    'index.html': '33156bb4bd06aa68718952885903f0c2a4f81c28c3d07197f5a9a1b0896a873e',
}
STOCK_BATTLE_REPORT_110 = {
    'hud.json': '246d2834b458ef8921f25e1d2032ac68def197100045712fb816a069e6487395',
    'battle-report.js': 'bf8c443007433fde125d0d6aa7551fba7d20da8eae3c41a2c6ded3c4e45cf42d',
    'overlay.css': 'b85ec648ccfd90ac742ddb46ec7404a127aacac57264d384efbb4464b9454007',
    'index.html': '33156bb4bd06aa68718952885903f0c2a4f81c28c3d07197f5a9a1b0896a873e',
}
STOCK_BATTLE_REPORT_111 = {
    'hud.json': 'd25b19853e215a2777e29a2b06727772e6124cc2466db0183c02c978eaf43709',
    'battle-report.js': '9c517ebb8fb226390065bcccbb5bcf728a09925932be941503c19b670d37543e',
    'overlay.css': '26a2985c4beda91ddb32a65cbbad3b20bf56e095611941abae97d1b86f28ed32',
    'index.html': '33156bb4bd06aa68718952885903f0c2a4f81c28c3d07197f5a9a1b0896a873e',
}
STOCK_BATTLE_REPORT_112 = {
    'hud.json': 'f8826d54d96c4f13832e49f0592068a55849b687986f8f0c1b5d1fab4dce836d',
    'battle-report.js': '4d3b303a5c18f4dd064d1da12597f695140b84d3db422facf94bc7c2375b2893',
    'overlay.css': '51881f8bf9f407ef9d01f17f3c1034b96a2f6ee071a026f39563bd5d726820d8',
    'index.html': '33156bb4bd06aa68718952885903f0c2a4f81c28c3d07197f5a9a1b0896a873e',
}
STOCK_BATTLE_REPORT_113 = {
    'hud.json': '55e717907caf86026fd65b6052c2039cf3c96b788f609331f3f3f7e8dce9342f',
    'battle-report.js': '27c1afabc630d509a28813ec37d4e71420b4d2f1fbe90ea390a6d757eabeec28',
    'overlay.css': '9ef27c9a3fb4bdc7f3084ea3dcfe36c748147bceea9eea1792bac11308a65b43',
    'index.html': '2450241170fdcacf173ae2b33747f7f24c8106a7757ef5b92de460744c0b4b7d',
}
# 0.4.26 shipped the 1.14 manifest with the same primary BR sources.
STOCK_BATTLE_REPORT_114 = {**STOCK_BATTLE_REPORT_113,
    'hud.json': '8bf25f4e4e0b69977611aed84702944c043f6c4de1a89f4b950ed9a5def9f36f',
}
# 0.4.36–0.4.38 shipped the same 1.15 primary geometry.
STOCK_BATTLE_REPORT_115 = {**STOCK_BATTLE_REPORT_113,
    'hud.json': '5c9b3953340e7bb2ccc9a449eeccc7d84873e14c8c18c12624d55f4b6240cd2f',
}
STOCK_EMD_PRIMARY_10 = {**STOCK_BATTLE_REPORT_115,
    'hud.json': '3e1deb135b511435028333877c45d2be0c7f5d472960c4c7a085444c5fd10140',
    'index.html': '4975fb068d01bb94ad227f6bba296a4807eeb3b21a604dcdd3b04f2211d567ab',
}
# Gold 0.4.39 and 0.4.40 used the same official primary geometry.
STOCK_BATTLE_REPORT_GOLD040 = {**STOCK_BATTLE_REPORT_115,
    'overlay.css': 'c1e18e1e3099011f7143fc2bc14038baa7f6baf985b6830e776d226a49e45810',
}
STOCK_EMD_PRIMARY_GOLD040 = {**STOCK_EMD_PRIMARY_10,
    'overlay.css': STOCK_BATTLE_REPORT_GOLD040['overlay.css'],
}
STOCK_BATTLE_REPORT_GOLD046 = {**STOCK_BATTLE_REPORT_115,
    'battle-report.js': '142a52b453a48396eba4ebf021200f341e38d7b2470fd70be987c849db69421f',
    'overlay.css': '4c355e0e29f9a6eb78143dfcb321d06838dc9b582d62fe58102c0b2fac7b48e1',
    'index.html': '2e36a8d99933d9de6b826e2ab6b455e26642bb451e1f7a5627e91ff44702735f',
}
STOCK_EMD_PRIMARY_GOLD046 = {**STOCK_BATTLE_REPORT_GOLD046,
    'hud.json': STOCK_EMD_PRIMARY_10['hud.json'],
    'index.html': '30e4bc0f7a2c4d8a031b2ec9685c5aa1490613e80c84c102b5a07f58c6c7ae1d',
}
STOCK_BATTLE_REPORT_GOLD047 = {**STOCK_BATTLE_REPORT_GOLD046,
    'battle-report.js': 'cd93f6534b493025821f311cef6a371ec28daf90bc7fac51688354395125004c',
    'overlay.css': 'e57b97883bb90ec2b312a5e9ec12dcf37aab4072d446b47e4ce828c8ad47bf69',
    'index.html': '3af5a35e72293e92228c80099fe1b0145029a03610f77f7fad5977e3cd868ed2',
}
STOCK_EMD_PRIMARY_GOLD047 = {**STOCK_BATTLE_REPORT_GOLD047,
    'hud.json': STOCK_EMD_PRIMARY_10['hud.json'],
    'index.html': '109cd9bbab1b2270852d65142e9a9cbb16be44271793bb0652b83a3154fc24bd',
}
# Preserve automatic refresh only for the exact stock files shipped before the wider roster layout.
STOCK_BATTLE_REPORT_GOLD087 = {
    'hud.json': '5c9b3953340e7bb2ccc9a449eeccc7d84873e14c8c18c12624d55f4b6240cd2f',
    'battle-report.js': 'cd93f6534b493025821f311cef6a371ec28daf90bc7fac51688354395125004c',
    'overlay.css': 'ef5bcbaa4ac6ba391f8d9cb245eb01c54f56be9288f99b113854e2e35103398f',
    'index.html': '3af5a35e72293e92228c80099fe1b0145029a03610f77f7fad5977e3cd868ed2',
}
STOCK_EMD_PRIMARY_GOLD087 = {
    **STOCK_BATTLE_REPORT_GOLD087,
    'hud.json': '3e1deb135b511435028333877c45d2be0c7f5d472960c4c7a085444c5fd10140',
    'index.html': '109cd9bbab1b2270852d65142e9a9cbb16be44271793bb0652b83a3154fc24bd',
}
STOCK_BATTLE_REFRESH = {'hud.json': 'battle-report-stock.json',
                        'battle-report.js': 'battle-report-stock.js',
                        'overlay.css': 'battle-report-stock.css',
                        'index.html': 'battle-report-stock-index.html'}
STOCK_SHARED = {
    'overlay.js': (('467914b19dc8df5d0314742c50a0b5d40c16a404bea98a308b832d22d70d9c87',
                     'a7f7369e1fb41e5f8e9da5cc72801a8c6960068d2fefff5bf572af1968a7d50f',
                    '706e3b1ce3568588291658aa2453e83e835393707f7b6bb004baae3d12cb0eca',
                     'bbd596b608cab1330243fa7386ea6d2a43d368ec5710988ffd27734c1014e77c',
                     '202b38cbe2fac731e3e2563c5f67203f77533f81f84311e280be808866855bff',
                     'a76b5d66e415d5f371f889895736e9aa3d1579cc03ef39ae790662e93d544d7f',
                     '294c46080af8402ead464fd7cbbf1acbefa86648ad84d167d879f6ed526924eb',
                     '4703bedd0462058caa5feb084e302c371bdd72251acafb72c1b2b86298067052',
                     '4f691fca954396d71b913b44bc59b1530129a1f04c0b97a3c25592af998f7783',
                     '23bef5c3c4433004a4254cfe97ee901d1b3069a7e440a20d8472fe9f96a827b2',
                     'e10b5f8216fe88565b5dabc817bbf2c43793cf1e37de1e0946d2614ca7cb8b03',
                     '148ec4656fef5128bd0688fe8087f3516092ce2f3fac7484ac8c43ba606e9755',
                     '7dffcd0b7173bbe518ef9ab4b09105dbb0390aad5ae737ca53f90f98195af0e6',
                     '7d5fb4041f1221dfd16541eb4138df11bb16c3d1166bfdab6080c5616e18018c',
                     'f18ae73eaab1452092695f51e0456ad191fc47462c09ed76e0cd3631045811c5',
                     'adf7c5e3a055be17ebf28b216d8e808e333daee1473ec8de7833be4537242152',
                     '4b43c70393d567c7eb331c3225cd75988ac73a093da90b395366d1280e026059'), 'overlay.js'),
    'broadcast.css': (('d104041219442c74cd8585ed6e33059881be1e847343a4e1655fac3444693849',
                       '9e145fadef923549b5d68da79e3c97c945799fe48493335708ad67d1f2569885',
                       '58d238603b05386624392d2bafa9bda5fe5fefb3d40d46a73a25dba3c6b038f6',
                       'a8b8b7201b5dd921a5933e6054bbb10e589d60773ff90ea91c40ef04713c753f',
                       'bae464b05dac750be708b56c5d0ec9d4d0efd80e9df87c902fccb9eeadd20184',
                       '1a0fd7b7af24d63928ce92664cc580f11d416e3ae24b43b65e0a241807eb0dee',
                       'caf2b603ace9c60f7b74165b3d716946d46677409715363e4075078c0ae6b158',
                       '6d8af12204a70eca02de9fa520a5b047134f7ab02c7a6b6c60063f2be9645524',
                       '72fff6a775beed04170b494d19ce8c56b3f5827881c152762b373607e40acdd3',
                       '15d293c0efdbd4b1055a4b1ec68238d44191a6dbb554a7011a6323d758741a0a',
                       'a52a945f75b063fa7e3e9dfc7043a68f7ff9896784d909f9b6ff4cf098cb1d48',
                       '85ad68a4e91b6d84e21810660d71a705751f757c6f20a74ba9d2e5809d126a4d',
                     'e68cc6342b8514e3d538770db1fe504f21a7a058cde7d0f1d6955308fe80ee4f',
                     '8087921e638c4591c96a04355544bdf7285a1742640560641f5f9b2b3d85a030',
                     '27f4c81c74a9a897ecac5649beabd3ef4f30c7050a1be1c71b4a5c829db73167',
                     'c973d3b22c0ece48f665f8fd50485b8608b52747167451f3a201da159e8443bb'), 'overlay.css'),
    'signals.js': (('aeb750be0a298b4c8161d8d599f30a41fe9ce4fca0d5383aef48ceac6d0e844d',
                    '0c2ecb7189acfda13fd8a0ff51e9acafbcc3b31399b53e46c5ba19ad7fb8ad07',
                    'e34367b77207f64ee18cf2e65b265e8753fc746d1322126485d0e137b989cc80',
                    'b70f6ccd0591b6fa7574dca8e4c6b09e4f7673d4a3b7377b77cc7ad132c6d969',
                    '281d68f5d9f354c94313570428c0dd621cd8c5e3bb7c6550f791786e36fa3cc9'), 'signals.js'),
}
STOCK_PANEL_DIGESTS = {
    '783fcf88ef97e3061c36253e5211210278e17f0fd6dc0b9436f5cb6df1f312e0',
    'cb0a8b648ec53d23d93ad58146fef7ace656b03be7b4bb1b984de3639521f98c',
    '3ea713a69b97d3e26397d96886df997a8ac9d1e887c841c72e2e3a4d200d9a46',
    '782c1562444eeacd4adbcd94aaabef0d5a2f88164e0202baf183086010c58867',
    '6d784333854ffa6eba5f57816f30f37d20ea6b347a9dd23ddf7d06187c7093ab',
    'e87788914e32b1b115fe2e2f3485bdadace96881711c1db421b8cb988811925d',
}
STOCK_EMD_PANEL_DIGESTS = {
    '24219c35fae1d3ff040d5bdc66b7669200bf68ccb3e39ccd56b1982908edad01',
}
BATTLE_COPY_SLUG = re.compile(r'battle-report-stock(?:-[0-9]{1,8})?')
BATTLE_COPY_NAME = 'Боевая сводка (стандартная копия)'
EMD_ID = 'battle-report-emd'
STOCK_PAPER_OVERLAY = 'ffa4b290a5d4ed783acb119790f7fb492291c2758768a9bd702e14e875a4d53d'
STOCK_PAPER_EXTRAS = {
    '1.1.18': 'e55fc2a8230157156467eb9d5f0bac2b20e99c6f33ea405b3a57bd5cce658101',
    '1.1.19': 'f87a77a38ea7f96b6fb61d47b74fc6a6940be3ea706b4735b35cac2ddefe0cac',
}
# Exact previously shipped EMD.ONE paint layers; refresh only known stock CSS.
# Keep all operator-edited theme CSS byte-for-byte intact.
STOCK_EMD_CSS_DIGESTS = frozenset((
    'bb182e913583a316d1b510b8615284d9ff9134c8f965c9c1a2fab53423d1a021',
    '97320e24e95867be1ef02949b66cc38c7f28a9a610807b35f290d5b031c0df23',
    '7172f75789ba86b40e4261016d1bd861b13712f62cf78c913b4660d366a46eda',
    'c41e68e6b3c6bc894dc3e4408d284d94b918ca8d0586ef9093248c808cb5bdf7',
    '94271617a10bc9b738e875cce5a717ed0e5735cfd161ef77f9cb48032c235df0',
))


def is_battle_report_id(package_id):
    return isinstance(package_id, str) and (package_id in ('battle-report', EMD_ID) or
                                           BATTLE_COPY_SLUG.fullmatch(package_id) is not None)


def _source_digest(payload):
    # Checkouts, older copies and Windows text editors may differ only in
    # UTF-8 BOM or newline encoding. Normalize those, never source edits.
    return sha256(payload.removeprefix(b'\xef\xbb\xbf').replace(b'\r\n', b'\n')).hexdigest()


def _stock_primary(data, read, files):
    if not is_battle_report_id(data.get('id')):
        return False
    if data['id'] in ('battle-report', EMD_ID):
        manifest = read('hud.json')
    elif data.get('name') == BATTLE_COPY_NAME:
        manifest = (json.dumps({**data, 'id': 'battle-report', 'name': 'Боевая сводка'},
                               ensure_ascii=False, indent=2) + '\n').encode()
    else:
        return False
    # The new Battle Report layout depends on the shared renderer and
    # stylesheet. An edited shared file is not an intact official layout.
    if any(name in files and _source_digest(read(name)) not in (*hashes, _source_digest((WEB_ROOT / 'default' / shared).read_bytes()))
           for name, (hashes, shared) in STOCK_SHARED.items()):
        return False
    if data['id'] == EMD_ID:
        if 'emd.css' not in files or not STOCK_BATTLE_REFRESH.keys() <= files:
            return False
        current_emd = {name: _source_digest(_current_battle_asset(EMD_ID, name)) for name in STOCK_BATTLE_REFRESH}
        return any(all(_source_digest(read(name)) == digest for name, digest in stock.items())
                   for stock in (current_emd, STOCK_EMD_PRIMARY_10, STOCK_EMD_PRIMARY_GOLD040, STOCK_EMD_PRIMARY_GOLD046, STOCK_EMD_PRIMARY_GOLD047,
                                 STOCK_EMD_PRIMARY_GOLD087))
    current = {name: _source_digest((WEB_ROOT / mirror).read_bytes()) for name, mirror in STOCK_BATTLE_REFRESH.items()}
    for stock in (STOCK_BATTLE_REPORT_173, STOCK_BATTLE_REPORT, STOCK_BATTLE_REPORT_19, STOCK_BATTLE_REPORT_110, STOCK_BATTLE_REPORT_111, STOCK_BATTLE_REPORT_112, STOCK_BATTLE_REPORT_113, STOCK_BATTLE_REPORT_114, STOCK_BATTLE_REPORT_115, STOCK_BATTLE_REPORT_GOLD040, STOCK_BATTLE_REPORT_GOLD046, STOCK_BATTLE_REPORT_GOLD047, STOCK_BATTLE_REPORT_GOLD087, current,
                  {**STOCK_BATTLE_REPORT_113, 'battle-report.js': '4bafbc56b2ed9e2a498f22b6aac07ba2fb16e94a89dfdfd3b3c2c40da39dd6af'},
                  {**STOCK_BATTLE_REPORT_19, 'overlay.css': STOCK_BATTLE_REPORT_110['overlay.css']},
                  {**STOCK_BATTLE_REPORT_19, 'overlay.css': '16f3b3a07f6eba5d373d707ed3f8ce61f5780727e2492fa187e4c601a6ea74e0'}):
        if stock.keys() <= files and all(
                _source_digest(manifest if name == 'hud.json' else read(name)) == digest
                for name, digest in stock.items()):
            return True
    return False


def _current_manifest(package_id):
    content = (WEB_ROOT / STOCK_BATTLE_REFRESH['hud.json']).read_bytes()
    if package_id == 'battle-report':
        return content
    if package_id == EMD_ID:
        return (WEB_ROOT / 'battle-report-emd.json').read_bytes()
    data = json.loads(content)
    data.update(id=package_id, name=BATTLE_COPY_NAME)
    return (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode()


def _current_battle_asset(package_id, name):
    if name == 'hud.json':
        return _current_manifest(package_id)
    content = (WEB_ROOT / STOCK_BATTLE_REFRESH[name]).read_bytes()
    if package_id == EMD_ID and name == 'index.html':
        content = content.replace(b'<title>' + 'Боевая сводка'.encode() + b'</title>', b'<title>EMD.ONE</title>').replace(
            b'<link rel="stylesheet" href="overlay.css">',
            b'<link rel="stylesheet" href="overlay.css">\n<link rel="stylesheet" href="emd.css">')
    return content


def _battle_panel(panel, compatible, package_id):
    if panel is None:
        return None
    current = (WEB_ROOT / 'battle-report-stock-panel.json').read_bytes()
    digest = _source_digest(panel)
    if digest in STOCK_PANEL_DIGESTS or (
            package_id == EMD_ID and digest in STOCK_EMD_PANEL_DIGESTS):
        if package_id == EMD_ID:
            data = json.loads(current)
            for field in data['fields']:
                if field['key'] in ('leftColor', 'rightColor'):
                    field['default'] = {'leftColor': '#8b38d5', 'rightColor': '#fba632'}[field['key']]
            return (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode()
        return current
    if not compatible:
        return panel
    # A compatible layout may still have custom field labels/defaults.
    # Add the controls needed by the current renderer without replacing
    # the operator's own field definitions or exceeding the schema limit.
    data = _parse_json(panel, 'panel.json')
    fields = tuple(_read_fields(panel))
    existing = {field.key for field in fields}
    options = json.loads(current)['fields']
    extra = [field for field in options if field['key'] not in existing]
    if not extra or len(fields) + len(extra) > 64:
        return panel
    return (json.dumps({**data, 'fields': [*data['fields'], *extra]},
                       ensure_ascii=False, indent=2) + '\n').encode()



@dataclass(frozen=True)
class HudField:
    key: str
    label: str
    kind: str
    default: str | bool | int
    minimum: int | None = None
    maximum: int | None = None
    group: str = ''

    def normalize(self, value):
        if self.kind == 'toggle' and type(value) is bool:
            return value
        if self.kind == 'number' and type(value) is int:
            return max(self.minimum, min(self.maximum, value))
        if isinstance(value, str):
            if self.kind == 'text':
                return value[:120]
            if self.kind == 'color' and COLOR.fullmatch(value):
                return value.lower()
        return self.default


@dataclass(frozen=True)
class HudPackage:
    id: str
    name: str
    author: str
    version: str
    variants: tuple[str, ...]
    fields: tuple[HudField, ...]
    files: frozenset[str]
    path: Path
    built_in: bool = False
    stock_center_vitals: bool = False

    @property
    def source_files(self):
        if self.built_in or 'studio.json' in self.files:
            return ()
        names = (name for name in self.files if Path(name).suffix.lower() in SOURCE_EXTENSIONS)
        return tuple(sorted(names, key=lambda name: (name != 'index.html', name)))


def _valid_path(path):
    parts = path.split('/')
    return ('\\' not in path and len(path) <= 240 and
            all(part not in ('', '.', '..') and not part.endswith((' ', '.'))
                and not re.search(r'[<>:"|?*\x00-\x1f]', part) for part in parts))


def _parse_json(data, filename):
    if len(data) > MAX_METADATA:
        raise ValueError(f'{filename} превышает допустимый размер.')
    try:
        value = json.loads(data.decode('utf-8-sig'))
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise ValueError(f'Не удалось прочитать {filename}.') from exc
    if not isinstance(value, dict):
        raise ValueError(f'{filename} должен содержать объект JSON.')
    return value


def _text(data, key):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > 120:
        raise ValueError(f'Некорректное поле {key}.')
    return value.strip()


def _read_fields(data):
    from .hud_parts import OPTIONAL_SWITCHES
    panel = _parse_json(data, 'panel.json')
    fields = panel.get('fields')
    if not isinstance(fields, list) or len(fields) > 64:
        raise ValueError('В panel.json укажите список fields, не более 64 полей.')
    # Fixed, optional controls keep the ZIP readable by older managers
    # without increasing the 64-field limit for user-supplied definitions.
    extras = panel.get('paperSwitches', [])
    if not isinstance(extras, list) or len(extras) > len(OPTIONAL_SWITCHES) or any(
            not isinstance(key, str) or key not in OPTIONAL_SWITCHES for key in extras):
        raise ValueError('Неизвестный переключатель HUD.')
    seen = set()
    for item in fields + [dict(key=key, type='toggle', label=OPTIONAL_SWITCHES[key], default=True)
                          for key in extras]:
        if not isinstance(item, dict):
            raise ValueError('Поле настроек должно быть объектом JSON.')
        key = _text(item, 'key')
        kind = item.get('type')
        if not FIELD_KEY.fullmatch(key) or key in seen or kind not in ('text', 'toggle', 'color', 'number'):
            raise ValueError(f'Некорректное описание поля {key}.')
        seen.add(key)
        group = item.get('group', '')
        if not isinstance(group, str) or len(group) > 120:
            raise ValueError(f'Некорректная группа поля {key}.')
        minimum = maximum = None
        if kind == 'number':
            minimum, maximum = item.get('min', 0), item.get('max', 100)
            if (type(minimum) is not int or type(maximum) is not int or
                    not -2147483648 <= minimum <= maximum <= 2147483647):
                raise ValueError(f'Некорректные границы числового поля {key}.')
            default = max(minimum, min(maximum, 0))
        else:
            default = {'text': '', 'toggle': False, 'color': '#ffffff'}[kind]
        field = HudField(key, _text(item, 'label'), kind, default, minimum, maximum, group.strip())
        yield replace(field, default=field.normalize(item.get('default')))


def _describe(path, read, files, built_in=False):
    if not {'hud.json', 'index.html'}.issubset(files):
        raise ValueError('Положите hud.json и index.html в корень ZIP.')
    data = _parse_json(read('hud.json'), 'hud.json')
    package_id = _text(data, 'id')
    if not SLUG.fullmatch(package_id) or (package_id == DEFAULT_ID and not built_in):
        raise ValueError('Укажите уникальный id из латинских строчных букв, цифр и дефисов.')
    if data.get('game') != 'deadlock':
        raise ValueError('В hud.json укажите "game": "deadlock".')
    stock_center_vitals = _stock_primary(data, read, files)
    if stock_center_vitals:
        data = _parse_json(_current_manifest(package_id), 'hud.json')
    variants = data.get('variants', [])
    if (not isinstance(variants, list) or len(variants) > 12 or
            any(not isinstance(item, str) or not SLUG.fullmatch(item) for item in variants) or
            len(set(variants)) != len(variants)):
        raise ValueError('В variants укажите уникальные имена вариантов HUD.')
    panel = read('panel.json') if 'panel.json' in files else None
    if is_battle_report_id(package_id):
        panel = _battle_panel(panel, stock_center_vitals, package_id)
    fields = tuple(_read_fields(panel)) if panel is not None else ()
    # Manager controls are available on already installed layouts too. Keep
    # their ZIPs and third-party settings schemas untouched.
    if package_id in STOCK_PACKAGES or is_battle_report_id(package_id):
        # Older panels shipped an overlay-only damage toggle. Its saved value
        # must never disable the game's own numbers after an upgrade.
        fields = tuple(field for field in fields if field.key != 'showDamageMeters')
        for key, label in (('showNativeDamageNumbers', 'Цифры урона в игре'), ('showCrosshair', 'Прицел игры')):
            if not any(field.key == key for field in fields):
                fields += (HudField(key, label, 'toggle', True),)
    return HudPackage(package_id, _text(data, 'name'), _text(data, 'author'), _text(data, 'version'),
                      tuple(variants), fields, frozenset(files), path, built_in, stock_center_vitals)


def _read_zip(path, *, verify=False):
    if path.stat().st_size > MAX_ARCHIVE:
        raise ValueError('ZIP превышает 100 МБ.')
    try:
        with ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > 1500 or sum(item.file_size for item in entries) > MAX_EXPANDED:
                raise ValueError('Слишком большой набор файлов HUD.')
            files, names = set(), set()
            for item in entries:
                filename = item.filename.rstrip('/') if item.is_dir() else item.filename
                mode = item.external_attr >> 16
                if (not _valid_path(filename) or filename.casefold() in names or
                        stat.S_ISLNK(mode) or item.flag_bits & 1 or item.file_size > MAX_ASSET or
                        item.compress_type not in (ZIP_STORED, ZIP_DEFLATED)):
                    raise ValueError(f'Недопустимый файл в ZIP: {filename!r}.')
                names.add(filename.casefold())
                if not item.is_dir():
                    files.add(filename)
            for name in files & {'hud.json', 'panel.json'}:
                if archive.getinfo(name).file_size > MAX_METADATA:
                    raise ValueError(f'{name} превышает допустимый размер.')
            package = _describe(path, archive.read, files)
            if verify and archive.testzip() is not None:
                raise ValueError('Архив содержит повреждённый файл.')
            return package
    except (BadZipFile, CompressionError, NotImplementedError, RuntimeError, EOFError) as exc:
        raise ValueError('Не удалось прочитать ZIP-пакет HUD.') from exc


class HudPackages:
    def __init__(self, directory):
        self.directory = Path(directory)
        self._lock = RLock()
        default = WEB_ROOT / 'default'
        built_in = _describe(default, lambda name: (default / name).read_bytes(),
                             {path.name for path in default.iterdir() if path.is_file()}, built_in=True)
        self._packages = {built_in.id: built_in}
        self._revisions = {built_in.id: uuid4().hex}
        self._active = built_in.id
        self._opacity = 100
        self._settings = {}
        self._layouts = {}
        self._preview_settings = {}
        self._variants = {}
        self.unreadable = []
        for path in sorted(self.directory.glob('*.zip')):
            try:
                package = _read_zip(path)
                if path.stem != package.id:
                    raise ValueError('Имя ZIP в библиотеке должно совпадать с id.')
            except (OSError, ValueError):
                self.unreadable.append(path.name)
                continue
            self._register(package)

    def all(self):
        with self._lock:
            return tuple(self._packages.values())

    def get(self, package_id):
        with self._lock:
            return self._packages.get(package_id)

    def _register(self, package):
        if self._variants.get(package.id) not in package.variants:
            self._variants.pop(package.id, None)
        self._packages[package.id] = package
        self._revisions[package.id] = uuid4().hex

    def install(self, source, *, expected_revision=None):
        source = Path(source)
        self.directory.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=self.directory, suffix='.tmp', delete=False) as staged:
            temporary = Path(staged.name)
        try:
            if source.stat().st_size > MAX_ARCHIVE:
                raise ValueError('ZIP превышает 100 МБ.')
            shutil.copyfile(source, temporary)
            package = _read_zip(temporary, verify=True)
            target = self.directory / (package.id + '.zip')
            with self._lock:
                if expected_revision is not None and self._revisions.get(package.id) != expected_revision:
                    raise ValueError('Пакет HUD изменился. Откройте актуальный макет или сохраните копию.')
                temporary.replace(target)
                saved = replace(package, path=target)
                self._register(saved)
                return saved
        finally:
            temporary.unlink(missing_ok=True)

    def install_stock_battle_report(self, source=None):
        """Create a new editable official HUD; never overwrite an operator's archive."""
        self.directory.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=self.directory, suffix='.tmp', delete=False) as staged:
            temporary = Path(staged.name)
        with NamedTemporaryFile(dir=self.directory, suffix='.tmp', delete=False) as staged:
            pristine = Path(staged.name)
        try:
            if source is None:
                if getattr(sys, 'frozen', False):
                    source = Path(sys.executable).parent / 'StockHUDs' / 'battle-report.zip'
                else:
                    pack_script = WEB_ROOT.parents[1] / 'hud-presets' / 'pack.py'
                    run_path(str(pack_script))['pack']('battle-report', pristine)
                    source = pristine
            source = Path(source)
            original = _read_zip(source, verify=True)
            if original.id != 'battle-report' or 'center-vitals' not in original.variants:
                raise ValueError('Актуальный стандартный HUD недоступен.')
            with self._lock:
                sequence = 1
                while True:
                    package_id = 'battle-report-stock' + (f'-{sequence}' if sequence > 1 else '')
                    target = self.directory / (package_id + '.zip')
                    if package_id not in self._packages and not target.exists():
                        break
                    sequence += 1
                with ZipFile(source) as archive, ZipFile(temporary, 'w', compression=ZIP_DEFLATED) as copy_zip:
                    for name in archive.namelist():
                        payload = archive.read(name)
                        if name == 'hud.json':
                            data = _parse_json(payload, name)
                            data.update(id=package_id, name=BATTLE_COPY_NAME)
                            payload = (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode()
                        copy_zip.writestr(name, payload)
                # Exclusive creation is guaranteed by the library lock and the
                # file-existence check; a newly imported copy always has its
                # own unique id, even if a previous copy was customized.
                package = self.install(temporary)
            return package
        finally:
            temporary.unlink(missing_ok=True)
            pristine.unlink(missing_ok=True)

    def update_sources(self, package_id, changes, *, expected_revision):
        with self._lock:
            package = self._packages.get(package_id)
            if package is None or self._revisions[package_id] != expected_revision:
                raise ValueError('Пакет HUD изменился. Откройте его заново.')
            if not changes:
                return expected_revision
            if not changes.keys() <= set(package.source_files):
                raise ValueError('Редактировать можно только существующие файлы HTML, CSS и JavaScript.')
            if any(len(content) > MAX_ASSET for content in changes.values()):
                raise ValueError('Один из исходных файлов превышает 48 МБ.')
            with NamedTemporaryFile(dir=self.directory, suffix='.tmp', delete=False) as staged:
                temporary = Path(staged.name)
            try:
                with ZipFile(package.path) as source, ZipFile(temporary, 'w') as target:
                    target.comment = source.comment
                    for entry in source.infolist():
                        content = changes.get(entry.filename)
                        if content is None and package.stock_center_vitals and entry.filename in STOCK_BATTLE_REFRESH:
                            content = _current_battle_asset(package.id, entry.filename)
                        if content is None and is_battle_report_id(package.id) and entry.filename == 'panel.json':
                            content = _battle_panel(source.read(entry), package.stock_center_vitals, package.id)
                        if content is not None:
                            target.writestr(copy(entry), content)
                        else:
                            with source.open(entry) as original, target.open(copy(entry), 'w') as preserved:
                                shutil.copyfileobj(original, preserved)
                saved = replace(_read_zip(temporary), path=package.path)
                if saved != replace(package, stock_center_vitals=saved.stock_center_vitals if package.id == EMD_ID else False):
                    raise ValueError('Состав пакета HUD изменился. Откройте его заново.')
                temporary.replace(package.path)
                self._register(saved)
                return self._revisions[package_id]
            except (BadZipFile, CompressionError, EOFError, RuntimeError) as exc:
                raise ValueError('Не удалось прочитать ZIP-пакет HUD.') from exc
            finally:
                temporary.unlink(missing_ok=True)

    def export_template(self, destination):
        destination = Path(destination)
        default = self.get(DEFAULT_ID)
        with NamedTemporaryFile(dir=destination.parent, suffix='.tmp', delete=False) as staged:
            temporary = Path(staged.name)
        try:
            with ZipFile(temporary, 'w', compression=ZIP_DEFLATED) as archive:
                manifest = json.loads((default.path / 'hud.json').read_text(encoding='utf-8'))
                manifest.update(id='my-deadlock-hud', name='Мой Deadlock HUD', author='Автор HUD')
                archive.writestr('hud.json', json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
                for name in sorted(default.files - {'hud.json'}):
                    archive.write(default.path / name, name)
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)

    def remove(self, package_id):
        with self._lock:
            package = self._packages.get(package_id)
            if package is None or package.built_in:
                return
            package.path.unlink(missing_ok=True)
            del self._packages[package_id]
            self._revisions.pop(package_id)
            self._settings.pop(package_id, None)
            self._layouts.pop(package_id, None)
            self._variants.pop(package_id, None)
            if self._active == package_id:
                self._active = DEFAULT_ID

    def activate(self, package_id):
        with self._lock:
            self._active = package_id if package_id in self._packages else DEFAULT_ID

    @property
    def opacity(self):
        with self._lock:
            return self._opacity

    @opacity.setter
    def opacity(self, percent):
        with self._lock:
            self._opacity = max(0, min(100, percent))

    def set_variant(self, package_id, variant):
        with self._lock:
            package = self._packages[package_id]
            if variant and variant not in package.variants:
                raise ValueError('Неизвестный вариант HUD.')
            if variant:
                self._variants[package_id] = variant
            else:
                self._variants.pop(package_id, None)

    def active(self, package_id=None):
        with self._lock:
            package_id = self._active if package_id is None else package_id
            if package_id not in self._revisions:
                return None
            state = {'id': package_id, 'revision': self._revisions[package_id], 'opacity': self._opacity}
            if self._layouts.get(package_id):
                state['layout'] = self._layouts[package_id].copy()
            if package_id in self._variants:
                state['variant'] = self._variants[package_id]
            if 'studio.json' in self._packages[package_id].files:
                state['studio'] = True
            return state

    def set_layout(self, package_id, layout):
        """Keep rendering metadata separate from package fields and telemetry."""
        clean = {}
        if isinstance(layout, dict):
            for key, pos in layout.items():
                if (isinstance(key, str) and SLUG.fullmatch(key)
                        and isinstance(pos, (list, tuple)) and len(pos) == 3
                        and all(type(v) is int for v in pos)
                        and abs(pos[0]) <= 3840 and abs(pos[1]) <= 2160 and 10 <= pos[2] <= 400
                        and tuple(pos) != (0, 0, 100)):
                    clean[key] = tuple(pos)
                    if len(clean) >= 256:
                        break
        with self._lock:
            if package_id in self._packages:
                self._layouts[package_id] = clean

    def set_settings(self, package_id, values):
        with self._lock:
            package = self._packages[package_id]
            self._settings[package_id] = {field.key: field.normalize(values.get(field.key)) for field in package.fields}

    def set_preview_settings(self, package_id, values=None):
        """Stage dialog values while keeping the saved configuration intact."""
        with self._lock:
            if values is None:
                self._preview_settings.pop(package_id,None)
            elif package_id in self._packages:
                self._preview_settings[package_id] = dict(values)

    def settings(self, package_id, *, preview=False, live_text=False):
        with self._lock:
            package = self._packages.get(package_id)
            if package is None:
                return None
            saved = self._settings.get(package_id, {})
            draft = self._preview_settings.get(package_id)
            if draft is not None:
                if preview:
                    saved = draft
                elif live_text:
                    saved = {**saved, **{key: draft[key] for key in LIVE_TEXT_SCALE_FIELDS if key in draft}}
            return {field.key: field.normalize(saved.get(field.key)) for field in package.fields}

    def asset(self, package_id, name):
        with self._lock:
            package = self._packages.get(package_id)
            if package is None or name not in package.files:
                return None
            if package.built_in:
                return (package.path / name).read_bytes()
            if package.stock_center_vitals and name in STOCK_BATTLE_REFRESH:
                return _current_battle_asset(package_id, name)
            try:
                with ZipFile(package.path) as archive:
                    payload = archive.read(name)
                    # Upgrade only the known unedited objective renderer in memory.
                    # Saved archives, local source edits and layouts stay intact.
                    if package_id == 'battle-report-stock-8703' and package.version in STOCK_PAPER_EXTRAS:
                        if name == 'match-extras-en.js' and _source_digest(payload) == STOCK_PAPER_EXTRAS[package.version]:
                            from .hud_paper_assets import paper_match_extras
                            return paper_match_extras()
                        if name == 'overlay.js' and _source_digest(payload) == STOCK_PAPER_OVERLAY:
                            return payload.replace("(current.estimated ? '≈ ' : '') + current.seconds".encode(),
                                                   b'current.seconds', 1)
                    if (package_id == EMD_ID and name == 'emd.css'
                            and _source_digest(payload) in STOCK_EMD_CSS_DIGESTS):
                        return (WEB_ROOT / 'battle-report-emd.css').read_bytes()
                    # Existing official Battle Report 1.8.0 archives are shipped
                    # with the same shared renderer. Refresh only unedited stock
                    # files so local customizations and settings stay intact.
                    if is_battle_report_id(package_id):
                        if name == 'panel.json':
                            return _battle_panel(payload, package.stock_center_vitals, package_id)
                        shared = STOCK_SHARED.get(name)
                        if shared and _source_digest(payload) in shared[0]:
                            return (WEB_ROOT / 'default' / shared[1]).read_bytes()
                    return payload
            except (BadZipFile, CompressionError, EOFError, KeyError, RuntimeError):
                return None
