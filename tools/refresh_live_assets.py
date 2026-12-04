"""Refresh verified release assets without touching the live game or its files."""
from argparse import ArgumentParser
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from zipfile import ZipFile,ZIP_DEFLATED
from observer_assist.build_panorama_health import ADDON_SCRIPT,compose_sampler,read_resource,read_vpk,write_resource,write_vpk

ROOT=Path(__file__).resolve().parents[1]

def refresh(source,destination):
    source,destination=Path(source),Path(destination)
    if destination.exists() or source.resolve()==destination.resolve():
        raise ValueError('Use a new release asset directory.')
    shutil.copytree(source,destination)
    count=0
    with TemporaryDirectory(dir=destination,prefix='.verify-') as temp:
        temp=Path(temp)
        for pack in sorted((destination/'Panorama').glob('*.vpk')):
            files=read_vpk(pack,None)
            kind,blocks=read_resource(files[ADDON_SCRIPT])
            old=blocks[b'DATA']
            mode=re.findall(rb'const wantsMinimapOnly = (true|false);',old)
            numbers=re.findall(rb"const mode = '(off|overlay|replace|local)';",old)
            if len(mode)!=1 or len(numbers)>1:raise ValueError(f'Unknown pack variant {pack.name}')
            fresh=compose_sampler(mode[0]==b'true',numbers[0].decode() if numbers else 'off')
            files[ADDON_SCRIPT]=write_resource(kind,{**blocks,b'DATA':fresh})
            target=temp/pack.name
            write_vpk(target,files)
            if read_vpk(target,None)!=files:raise ValueError(f'Invalid refreshed pack {pack.name}')
            target.replace(pack);count+=1
        if not count:raise ValueError('No Panorama packs.')
        for name in ('battle-report.zip','battle-report-emd.zip'):
            pack=destination/'HUDs'/name
            target=temp/name
            with ZipFile(pack) as original,ZipFile(target,'w',compression=ZIP_DEFLATED,compresslevel=9) as output:
                if 'broadcast.css' not in original.namelist():raise ValueError(f'Missing shared stylesheet {name}')
                for filename in original.namelist():
                    content=(ROOT/'observer_assist/hud_web/default/overlay.css').read_bytes() if filename=='broadcast.css' else original.read(filename)
                    output.writestr(filename,content)
            with ZipFile(target) as verified:
                if verified.testzip() is not None:raise ValueError(f'Invalid archive {name}')
            target.replace(pack)
    return count

if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path);parser.add_argument('destination',type=Path)
    args=parser.parse_args()
    print(f'Refreshed and verified {refresh(args.source,args.destination)} Panorama packs and both broadcast HUDs')
