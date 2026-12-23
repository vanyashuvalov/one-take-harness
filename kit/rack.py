"""Live instrument controls over a Desk score. The score remains a dry snapshot."""
from dataclasses import dataclass, field, replace
from pathlib import Path
import numpy as np
from desk import Clip, fork, onset_ms
from effects import Master
import playing
from music import accepts
from multisample import Bank


@dataclass
class Strip:
    name: str
    source: object
    gain_db: float = 0.
    pan: float = 0.
    mute: bool = False
    align: bool = False
    effects: dict = field(default_factory=dict)
    bypass: set = field(default_factory=set)

    follow: bool = True
    mode: str = 'poly'
    glide_ms: float = 0.

    def clip(self, pattern, **options):
        return Clip(self.name, self.source, pattern, **options)

    def set(self, **changes):
        """Replace a source or set mix controls without rewriting the notes."""
        if changes.keys() - {'source','gain_db','pan','mute','align','mode','glide_ms','follow'}:
            raise ValueError('Use source, gain_db, pan, mute, align, follow, mode or glide_ms')
        updated = replace(self, **changes)
        if updated.source is None or callable(updated.source)!=callable(self.source):
            raise ValueError('Keep the same source type: playable instrument or sample')
        if not -1<=updated.pan<=1 or not np.isfinite(updated.gain_db):
            raise ValueError('Use pan in [-1,1] and finite gain_db')
        if updated.mode not in ('poly','mono','retrigger','legato') or (
                updated.mode!='poly' and not callable(updated.source)):
            raise ValueError('Use poly, mono/retrigger or legato on a pitched strip')
        modes = getattr(updated.source,'modes',None)
        if modes and updated.mode not in modes:
            raise ValueError(f'{self.name}: this instrument supports {"/".join(modes)} only, not {updated.mode}. '
                             'It controls its own voicing and portamento.')
        if not np.isfinite(updated.glide_ms) or updated.glide_ms<0 or (
                updated.glide_ms and updated.mode!='legato'):
            raise ValueError('A nonnegative glide_ms belongs to legato')
        if updated.align and callable(updated.source):
            raise ValueError('For pitched samples use voice(path, root, align=True)')
        # Cover both first assignment and later swaps from outside the adapters.
        box = getattr(self, '_box', None)
        if box and 'source' in changes:
            source = updated.source
            uid = None
            if isinstance(source, (str, Path)):
                changes['source'] = box.path(source)
                uid = changes['source'].stem
            elif isinstance(source, np.ndarray):
                # Keep the live array editable. Its revision describes the assignment instant.
                pinned = box.add(source, name=self.name+'.wav', action='generated')
                uid = pinned.stem
                from incoming import announce
                announce(pinned, self.name)
            elif isinstance(source, Bank):
                from instruments import remember
                remember(box,source)
            elif getattr(source, 'sample_path', None) is not None:
                pinned = box.path(source.sample_path)
                uid = pinned.stem
                if callable(getattr(source, 'with_sample', None)) and pinned != source.sample_path:
                    changes['source'] = source.with_sample(pinned)
            self._sound_id = uid
        if isinstance(updated.source, (str, Path)) and Path(updated.source).is_file():
            from incoming import announce
            announce(updated.source)
        if 'source' in changes:
            self.__dict__.pop('_patch',None)
        self.__dict__.update(changes)
        if box and changes:
            bank = self.source if isinstance(self.source,Bank) else None
            box.event('strip.set', part=self.name, fields=list(changes), id=getattr(self, '_sound_id', None),
                      bank=bank.ref if bank else None, ids=bank.ids if bank else [])
        return self

    def patch(self, factory, **parameters):
        """Rebuild a voice from named parameters, retaining the lane and its effects."""
        self.set(source=factory(**parameters))
        self._patch = (factory,parameters)
        return self

    def tweak(self, **changes):
        if not hasattr(self,'_patch'):
            raise ValueError('Initialize a voice with strip.patch(factory, ...) first')
        factory,params = self._patch
        return self.patch(factory, **{**params,**changes})

    def fx(self, name, effect=None, *, bypass=False):
        """Named stereo array functions run in insertion order. None removes a slot."""
        if callable(name) and effect is None:
            effect, name = name, f'insert-{len(self.effects)+1}'
            while name in self.effects:
                name += '+'
        if effect is not None and not callable(effect):
            raise ValueError('Use a stereo array function or wrap plugins with desk.chain')
        self.bypass.discard(name)
        if effect is None:
            self.effects.pop(name)
        else:
            self.effects[name] = effect
            if bypass:
                self.bypass.add(name)
        if getattr(self, '_box', None):
            self._box.event('strip.fx', part=self.name, remove=effect is None, bypass=bypass)
        return self

    def settings(self):
        source = self.source
        label = (str(source) if isinstance(source,(str,Path)) else
                 getattr(source,'__name__',type(source).__name__))
        params = dict(self._patch[1]) if hasattr(self,'_patch') else {}
        # Looking at a strip should carry the same measurements as browsing
        # the original, even for generated hits and sampled voices.
        extra = {}
        uid = getattr(self, '_sound_id', None)
        if uid:
            from soundview import card
            extra = dict(sound_id=uid[:12], profile=card(self._box.info(uid)['analysis']))
        if isinstance(source, Bank):
            extra = dict(bank=source.describe(), recall=getattr(source,'ref',None))
            label = source.title
        return dict(name=self.name, source=label, parameters=params, gain_db=self.gain_db, pan=self.pan,
                    **extra,
                    mute=self.mute, align=self.align, mode=self.mode, glide_ms=self.glide_ms, follow=self.follow,
                    effects=[(k,'off' if k in self.bypass else 'on') for k in self.effects])

    def process(self, audio):
        # Track controls follow inserts, preserving individual hit dynamics and pan.
        for slot, effect in self.effects.items():
            if slot not in self.bypass:
                audio = effect(audio)
        balance = [min(1.,1-self.pan),min(1.,1+self.pan)]
        return audio * (10**(self.gain_db/20)*np.array(balance,dtype='float32'))


class Rack:
    def __init__(self, song):
        self.song = song
        self.strips = {}
        self.removed = set()
        self.master = Master()
        self._dry = playing.DryCache()

    def __getitem__(self, name):
        return self.strips[name]

    def add(self, name, source, **settings):
        if name in self.strips:
            raise ValueError(f'{name} already exists. Use rack[name].set(...)')
        if any((e.key is not None)!=callable(source) for e in self.song.events if e.part==name):
            raise ValueError(f'{name}: source type does not match existing events')
        for e in self.song.events:
            if e.part==name and e.key is not None:
                accepts(source,name,e.beat,e.key,e.gain)
        strip = Strip(name,source)
        strip._box = getattr(self, '_box', None)
        strip.set(source=source, **settings)
        self.removed.discard(name)
        self.strips[name] = strip
        return strip

    def remove(self, name):
        # Keep a tombstone so a removed part cannot reappear as a dry passthrough.
        strip = self.strips.pop(name)
        self.removed.add(name)
        return strip

    def view(self, bar=0, bars=8):
        """Per-bar onset counts. Dots denote no new attacks, not necessarily silence."""
        parts = dict.fromkeys([*self.strips, *(e.part for e in self.song.events)])
        lines = [f'bar {bar}..{bar+bars-1} | attacks | level | pan | inserts']
        for name in parts:
            if name in self.removed:
                continue
            cells = [len(self.song.region(self.song.bar(i), self.song.bar(i+1),name))
                     for i in range(bar,bar+bars)]
            strip = self.strips.get(name)
            info = 'score only'
            if strip:
                state = 'mute' if strip.mute else f'{strip.gain_db:+g}dB'
                fx = ' > '.join(k+(' (off)' if k in strip.bypass else '') for k in strip.effects)
                info = f'{state} | {strip.pan:+g} | {fx or "-"}'
            lines.append(name+' | '+' '.join(str(n or '.') for n in cells)+' | '+info)
        return '\n'.join(lines)

    def score(self):
        """Resolve the current instruments for inspection or timing checks."""
        current = fork(self.song)
        current.events = [e for e in current.events if e.part not in self.removed]
        for name,strip in self.strips.items():
            offset = onset_ms(strip.source)/1000 if strip.align else None
            selected = [e for e in current.events if e.part==name]
            if any((e.key is not None)!=callable(strip.source) for e in selected):
                raise ValueError(f'{name}: separate pitched and unpitched events')
            current.edit(selected, lambda e: replace(e, source=strip.source,
                         offset=e.offset if offset is None else offset))
        return current

    def render(self, end, start=0, *, solo=(), mute=(), master=True, final=False, _stems=None):
        solo = (solo,) if isinstance(solo,str) else tuple(solo)
        mute = (mute,) if isinstance(mute,str) else tuple(mute)
        return playing.render(self,end,start,solo,mute,stems=_stems,master=master,final=final)
