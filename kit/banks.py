"""Install everything Full adds to Core: banks, a native Surge host, stem separation and a runtime for video links."""
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
from tempfile import TemporaryDirectory
from zipfile import ZipFile

BASE = 'https://github.com/vanyashuvalov/one-take-harness/releases/download/v1.0.2/'
BANKS = 'One-Take-Full-macOS-arm64'
SOURCE = 'Surge-Source'
DIGEST = {
    BANKS: 'ac9f2c5ae774559bbd339c5e8d56d8a54a94059a431806f5c880502f16b27201',
    SOURCE: '13b9e968407b5a0282c42f837c3714a8689a227f93fca12c009a14b306a62b15',
}


HOST_BASE = 'https://github.com/vanyashuvalov/one-take-harness/releases/download/surge-hosts-v1/'
HOSTS = {
    'Linux-ARM64': 'c007efba293dc8adee3fa2796a7ff4f67feeb120061655fe2304ede2b881d8a5',
    'Linux-X64': 'b1109bd9492b40e65e9e0cc99615496a8f782d58403aa4b52c77b02cad941ee3',
    'macOS-ARM64': 'b975db293a086944c92c605ebde808969042147e04a7a846f89d5fedaa349aca',
    'macOS-X64': '33423181903d46283fcbeacee1b692da54f8a06fc5ae0428206082eadf0b7c1a',
}


# Estimates drums, bass, vocals and the rest of a studied recording.
STEMS = ('https://huggingface.co/HRSadeghi/demucs-onnx/resolve/9128f6ee0f1b8e333b5b8d12613aefb3bebc249a/htdemucs.onnx',
         'abaac48bc8fd55fa672268c8f13228b9b00f52f0c4cd10945048982eca4643bc')
DENO = 'deno==2.9.8'  # yt-dlp needs a JavaScript runtime for YouTube.


def platform_key():
    arch = {'arm64':'ARM64', 'aarch64':'ARM64', 'x86_64':'X64'}.get(platform.machine().lower())
    if not arch:
        return None
    if sys.platform == 'darwin' and int(platform.mac_ver()[0].split('.')[0]) >= 14:
        return f'macOS-{arch}'
    if sys.platform == 'linux':
        # WSL uses Linux binaries. Older glibc and musl require local linking.
        libc, version = platform.libc_ver()
        if libc == 'glibc' and tuple(map(int,version.split('.')[:2])) >= (2,35):
            return f'Linux-{arch}'


TRIES = 6


def _checked(path, expected):
    with path.open('rb') as stream:
        if hashlib.file_digest(stream,'sha256').hexdigest() != expected:
            raise SystemExit('Archive checksum mismatch: '+path.name)


def _get(archive, url, digest):
    print('Fetching', archive.name, flush=True)
    # A dropped connection goes on where it stopped. A wrong file starts over.
    for attempt in range(TRIES):
        if attempt:
            time.sleep(3*attempt)
        code = subprocess.run(['curl','-q','-fsSL','--proto','=https','--connect-timeout','30','--speed-time','60',
                               '--speed-limit','1000','--max-time','1800','-C','-','-o',archive,url]).returncode
        if not code:
            try:
                return _checked(archive, digest)
            except SystemExit:
                if attempt == TRIES-1:
                    raise
        if code in (0, 22, 33, 36):      # Wrong content, or the server cannot resume.
            Path(archive).unlink(missing_ok=True)
        print(f'{archive.name} did not arrive whole, trying again', flush=True)
    raise SystemExit(f'Could not download {archive.name}. Check the internet connection and run the installation again')


def unpack(folder, name):
    archive = folder/(name+'.zip')
    _get(archive, BASE+archive.name, DIGEST[name])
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


def prebuilt(banks, key):
    import surge
    digest = HOSTS[key]
    name = f'host-{key}.zip'
    archive = banks/(digest+'.zip')
    # Cache the signed-off bytes, never trust an unpacked executable on reinstall.
    with TemporaryDirectory(dir=banks) as tmp:
        folder = Path(tmp)
        if not archive.exists():
            _get(folder/name, HOST_BASE+name, digest)
            os.replace(folder/name,archive)
        _checked(archive,digest)
        with ZipFile(archive) as z:
            for item in ('host','profiles-v1.json'):
                z.extract(item,folder)
        host = folder/'host'
        host.chmod(0o700)
        print('Using prebuilt Surge host and profiles:',key, flush=True)
        surge.install(banks,host=host,profiles=folder/'profiles-v1.json')


def reference_tools():
    model = Path(sys.prefix)/'htdemucs.onnx'
    try:
        _checked(model, STEMS[1])
    except (OSError, SystemExit):  # Missing or incomplete.
        fresh = model.with_suffix('.part')      # Stays after a failure, the next installation goes on with it.
        _get(fresh, *STEMS)
        os.replace(fresh, model)
    subprocess.run([sys.executable,'-m','pip','install','--only-binary=:all:',DENO],check=True)


def install(*, build=False):
    import acoustic, surge
    banks = Path('Banks')
    if banks.is_symlink():
        raise SystemExit('Expected a local Banks folder')
    if not banks.exists():
        with TemporaryDirectory(dir='.') as tmp:
            (unpack(Path(tmp),BANKS)/'Banks').rename(banks)
    key = platform_key()
    if not build and key in HOSTS:
        prebuilt(banks,key)
    elif not shutil.which('c++'):
        raise SystemExit('No compatible binary selected. Source builds need a C++ compiler. See INSTALL.md.')
    elif key == 'macOS-ARM64':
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
    reference_tools()
    print('Full ready: 607 Surge XT presets, 15 acoustic instruments, stem separation and video links')


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--build',action='store_true')
    install(**vars(parser.parse_args()))
