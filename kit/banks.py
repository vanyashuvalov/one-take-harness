"""Install the same factory data on each platform, with a native Surge host."""
import hashlib
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

BASE = 'https://github.com/vanyashuvalov/one-take-harness/releases/download/v1.0.2/'
BANKS = 'One-Take-Full-macOS-arm64'
SOURCE = 'Surge-Source'
DIGEST = {
    BANKS: 'ac9f2c5ae774559bbd339c5e8d56d8a54a94059a431806f5c880502f16b27201',
    SOURCE: '13b9e968407b5a0282c42f837c3714a8689a227f93fca12c009a14b306a62b15',
}


def unpack(folder, name):
    archive = folder/(name+'.zip')
    print('Fetching', archive.name, flush=True)
    subprocess.run(['curl','-q','-fsSL','--proto','=https','--retry','2','--max-time','600',
                    '-o',archive,BASE+archive.name], check=True)
    with archive.open('rb') as stream:
        if hashlib.file_digest(stream,'sha256').hexdigest() != DIGEST[name]:
            raise SystemExit('Archive checksum mismatch: '+archive.name)
    # The release also includes older code. Only import its bank subtree.
    prefix = name+('/Banks/' if name == BANKS else '/')
    with ZipFile(archive) as z:
        z.extractall(folder,[p for p in z.namelist() if p.startswith(prefix)])
    return folder/name


def compile_host(source):
    bridge = source/'SurgeBridge'
    shutil.copyfile(Path(__file__).with_name('surge_host.cpp'),bridge/'host.cpp')
    with (bridge/'CMakeLists.txt').open('a') as out:
        out.write('\nadd_executable(oth-host host.cpp)\ntarget_link_libraries(oth-host PRIVATE TaktSurgeBridge)\n')
    tools = Path(sys.executable).parent
    build = source/'build'
    options = ('ENABLE_LTO=OFF SURGE_SKIP_JUCE_FOR_RACK=ON SURGE_BUILD_CLAP=OFF '
               'SURGE_BUILD_XT=OFF SURGE_BUILD_FX=OFF SURGE_BUILD_TESTRUNNER=OFF '
               'SURGE_SKIP_LUA=ON SURGE_SKIP_ODDSOUND_MTS=ON SURGE_SKIP_WERROR=ON '
               'SURGE_RELIABLE_VERSION_INFO=OFF SST_PLUGININFRA_FILESYSTEM_FORCE_PLATFORM=ON '
               'ZSTD_BUILD_PROGRAMS=OFF SURGE_SKIP_ALSA=ON SURGE_SKIP_JACK=ON')
    subprocess.run([tools/'cmake','-S',source/'Vendor/Surge','-B',build,'-G','Ninja',
                    f'-DCMAKE_MAKE_PROGRAM={tools}/ninja',f'-DTAKT_BRIDGE_DIR={bridge}',
                    '-DCMAKE_BUILD_TYPE=Release','-DCMAKE_POLICY_VERSION_MINIMUM=3.5',
                    *['-D'+flag for flag in options.split()]],check=True)
    subprocess.run([tools/'cmake','--build',build,'--target','oth-host','--parallel','2'],check=True)
    return build/'takt-bridge/oth-host'


def install():
    import acoustic, surge
    banks = Path('Banks')
    if banks.is_symlink():
        raise SystemExit('Expected a local Banks folder')
    if not banks.exists():
        with TemporaryDirectory(dir='.') as tmp:
            (unpack(Path(tmp),BANKS)/'Banks').rename(banks)
    # Only Apple Silicon can link the static library from the Full release.
    if sys.platform == 'darwin' and platform.machine() == 'arm64' and int(platform.mac_ver()[0].split('.')[0]) >= 14:
        surge.install(banks)
    else:
        subprocess.run([sys.executable,'-m','pip','install','cmake==4.4.3','ninja==1.13.2'],check=True)
        with TemporaryDirectory() as tmp:
            surge.install(banks, host=compile_host(unpack(Path(tmp),SOURCE)))
    folder, instruments = acoustic.catalog()
    if (sum(bool(p['tags']) for p in surge.find()),len(instruments)) != (607,15):
        raise SystemExit('Incomplete Full installation. Check Banks.')
    for instrument in instruments:
        for zone in instrument['zones']:
            path = (folder/zone['file']).resolve(strict=True)
            if path.parent != folder or hashlib.sha256(path.read_bytes()).hexdigest() != zone['outputSHA256']:
                raise SystemExit('Invalid acoustic sample: '+zone['file'])
    print('Full ready: 607 Surge XT presets and 15 acoustic instruments')


if __name__ == '__main__':
    install()
