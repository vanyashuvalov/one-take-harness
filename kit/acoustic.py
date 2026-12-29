"""Local CC0 multi-root instruments from One Take Composer."""
from hashlib import sha256
import json
from pathlib import Path

import license_policy
import surge


def catalog():
    pointer = surge.location()/'acoustic'
    if not pointer.is_file():
        return None, []
    folder = Path(pointer.read_text()).resolve(strict=True)
    manifest = json.loads((folder/'acoustic-bank.json').read_bytes())
    if not license_policy.composer(manifest['license']) or manifest['version'] != 1:
        raise ValueError('Unsupported Composer acoustic bank')
    return folder, manifest['presets']


def signature(row):
    return sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()


def load(box, data):
    folder, rows = catalog()
    row = next((p for p in rows if p['id']==data['id']), None)
    if not row or signature(row)!=data['sha256']:
        raise ValueError('Acoustic map changed. Search again.')
    roots, cents = {}, {}
    for z in row['zones']:
        path = (folder/z['file']).resolve(strict=True)
        if path.parent != folder or sha256(path.read_bytes()).hexdigest()!=z['outputSHA256']:
            raise ValueError('Changed acoustic recording')
        roots[z['root']] = box.add(path, credit=dict(title=row['name'],provider=row['repo'],
                                   license=license_policy.COMPOSER_TERMS,url=z['sourceURL']))
        # Composer stores the measured deviation, opposite to SFZ playback tuning.
        cents[z['root']] = z['tuningCents']
    return box.instrument(roots, title=row['name'], cents=cents)
