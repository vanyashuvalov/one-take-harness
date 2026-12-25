"""Live instrument controls over a Desk score. The score remains a dry snapshot."""
from dataclasses import dataclass, field, replace
from pathlib import Path
import numpy as np
from desk import Clip, fork, onset_ms
from effects import Master
import playing
from music import accepts
from score import ownership
import automation
from multisample import Bank
import hints
from structure import swung

_SETTINGS = 'source','gain_db','pan','mute','align','mode','glide_ms','follow'


@dataclass(frozen=True, eq=False)
class Range:
    """Beats where a part plays another sound, or edited notes, beside its untouched original."""
    start: float
    end: float
    strip: object     # None keeps the part's own sound
    before: tuple     # Notes as they were. A live synth replays them to stay identical elsewhere
    previous: object = None

    def bars(self, unit):
        """Inclusive for whole bars, like the other views."""
        a,b = self.start/unit,self.end/unit
        if b==np.inf:
            return f'bars {a:g} to end'
        return f'bars {a:g}..{b-1:g}' if a==int(a) and b==int(b) else f'bars {a:g} to {b:g}'


@dataclass(repr=False)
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
    ranges: tuple = ()
    automation: dict = field(default_factory=dict)
    ducks: dict = field(default_factory=dict)
    swing: tuple = (.5, .5)
    _kept = frozenset()  # What the listener kept, see project.py

    def __post_init__(self):
        self._ready = True

    def __repr__(self):
        state = 'mute' if self.mute else f'{self.gain_db:+g} dB, pan {self.pan:+g}'
        return f'Strip({self.name!r}, {_label(self)}, {state}). s[{self.name!r}].settings() shows everything'

    def __setattr__(self, name, value):
        # strip.gain_db = -3 is the same as set(gain_db=-3), with the same checks.
        if name in _SETTINGS and '_ready' in self.__dict__:
            self.set(**{name: value})
        elif name.startswith('_') or name in self.__dataclass_fields__:
            object.__setattr__(self, name, value)
        else:
            raise AttributeError(hints.unknown(Strip, name))

    def _hold(self, group):
        if group in self._kept:
            raise ValueError(f'{self.name}: the listener kept its {group}. Leave it, try ideas on s.branch(), or call '
                             f"s.release({self.name!r}, {group!r}, said='their words') if they ask for a change")

    def range(self, event):
        at = ownership(event)
        return next((r for r in self.ranges if r.start<=at<r.end), None)

    def player(self, event):
        """The strip whose source plays this event."""
        r = self.range(event)
        return r.strip if r and r.strip else self

    def clip(self, pattern, **options):
        return Clip(self.name, self.source, pattern, **options)

    def set(self, **changes):
        """Replace a source or set mix controls without rewriting the notes."""
        if changes.keys() - set(_SETTINGS):
            raise hints.setting(changes, _SETTINGS, f's[{self.name!r}]')
        if changes.get('mode', 'legato') != 'legato':
            changes.setdefault('glide_ms', 0.)  # A glide left from legato must not block another mode.
        for name,value in changes.items():
            old = getattr(self,name)
            if self._kept and old is not value and (name=='source' or old!=value) and name!='follow':
                self._hold('mix' if name in ('gain_db','pan','mute') else 'sound')
        updated = replace(self, **changes)
        if updated.source is None or callable(updated.source)!=callable(self.source):
            raise ValueError('Keep the same source type: playable instrument or sample')
        if not -1<=updated.pan<=1:
            raise ValueError(f'{self.name}: pan goes from -1 (left) to 1 (right), got {updated.pan!r}')
        if not -120<=updated.gain_db<=24:
            raise ValueError(f'{self.name}: gain_db is in decibels, 0 is unchanged and -6 is half. '
                             f'Use -120 to 24, got {updated.gain_db!r}')
        if type(updated.mute) is not bool:
            raise ValueError(f'{self.name}: mute is True or False')
        if updated.mode not in ('poly','mono','retrigger','legato') or (
                updated.mode!='poly' and not callable(updated.source)):
            raise ValueError('Use poly, mono/retrigger or legato on a pitched strip')
        for source in [updated.source,*(r.strip.source for r in self.ranges if r.strip)]:
            modes = getattr(source,'modes',None)
            if modes and updated.mode not in modes:
                raise ValueError(f'{self.name}: this instrument supports {"/".join(modes)} only, not {updated.mode}. '
                                 'It controls its own voicing. Keep poly and end each note before the next one starts.')
        if not np.isfinite(updated.glide_ms) or updated.glide_ms<0 or (
                updated.glide_ms and updated.mode!='legato'):
            raise ValueError('A nonnegative glide_ms belongs to legato')
        if updated.align and callable(updated.source):
            raise ValueError('For pitched samples use voice(path, root, align=True)')
        # Cover both first assignment and later swaps from outside the adapters.
        box = getattr(self, '_box', None)
        if box and 'source' in changes:
            from incoming import introduce, silent
            source = updated.source
            uid = None
            if isinstance(source, (str, Path)):
                try:
                    changes['source'] = box.path(source)
                except (FileNotFoundError, KeyError):
                    if isinstance(source, Path) or '/' in source or not source.strip():
                        raise
                    raise hints.sound(source, f's.swap({self.name!r}, sound)') from None
                uid = changes['source'].stem
            elif isinstance(source, np.ndarray):
                # Keep the live array editable. Its revision describes the assignment instant.
                pinned = box.add(source, name=self.name+'.wav', action='generated')
                uid = pinned.stem
            elif isinstance(source, Bank):
                from instruments import remember
                remember(box,source)
            elif getattr(source, 'sample_path', None) is not None:
                pinned = box.path(source.sample_path)
                uid = pinned.stem
                if callable(getattr(source, 'with_sample', None)) and pinned != source.sample_path:
                    with silent():  # The same recording under its stored name.
                        changes['source'] = source.with_sample(pinned)
            self._sound_id = uid
            introduce(box, uid, self.name)
        elif isinstance(updated.source, (str, Path)) and Path(updated.source).is_file():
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

    def fx(self, name, effect=None, *, bypass=False, **options):
        """Named stereo array functions run in insertion order. None removes a slot."""
        if options or (effect is None and not callable(name) and name not in self.effects):
            raise hints.effect(name, options, f's[{self.name!r}]', self.effects)
        if callable(name) and effect is None:
            effect, name = name, f'insert-{len(self.effects)+1}'
            while name in self.effects:
                name += '+'
        if effect is not None and not callable(effect):
            raise ValueError('Use a stereo array function or wrap plugins with desk.chain')
        self._hold('mix')
        self.bypass.discard(name)
        if effect is None:
            self.effects.pop(name)
        else:
            self.effects[name] = effect
            hints.own_code(name, effect, f's[{self.name!r}]')
            if bypass:
                self.bypass.add(name)
        if getattr(self, '_box', None):
            self._box.event('strip.fx', part=self.name, remove=effect is None, bypass=bypass)
        return self

    def automate(self, control, points):
        """Move gain_db, pan, lowpass or highpass through (beat, value) points on the song clock.

        Nothing changes before the first point and the last value holds until the next move.
        None removes the control. gain_db adds to the fader."""
        self._hold('mix')
        if points is None:
            line = None
            moves = {k:v for k,v in self.automation.items() if k!=control}
        else:
            line = automation.line(control,points)
            moves = {**self.automation, control:automation.add(self.automation.get(control,()),line)}
        self.automation = moves
        if getattr(self, '_box', None):
            self._box.event('strip.automate', part=self.name, control=control, points=len(line or ()))
        return self

    def _moves(self):
        """Short text for views."""
        out = [f'{k} beat {m[0][0]:g}-{m[-1][0]:g}: {m[0][1]:g}>{m[-1][1]:g}'
               for k,moves in self.automation.items() for m in moves]
        if self.swing[0]!=.5:
            out.append(f'swing {self.swing[0]:g}'+(' on sixteenths' if self.swing[1]==.25 else ''))
        return out+[f'duck {by} -{d.depth_db:g}dB' for by,d in self.ducks.items()]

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
                    ranges=[(r.start,r.end,_label(r.strip or self)) for r in self.ranges],
                    automation=dict(self.automation), ducks=dict(self.ducks), swing=self.swing,
                    effects=[(k,'off' if k in self.bypass else 'on') for k in self.effects])

    def process(self, audio, song=None):
        # Track controls follow inserts, preserving individual hit dynamics and pan.
        for slot, effect in self.effects.items():
            if slot not in self.bypass:
                audio = effect(audio)
                if not np.isfinite(audio).all():
                    raise ValueError(f'The effect {slot!r} blew up: its output is not a finite sound. Check its settings by name, '
                                     'most often feedback of 1 or more, then set it again with .fx')
        moves = self.automation
        if (moves or self.ducks) and song is None:
            raise ValueError('Automation needs the song clock. Use render.')
        for kind in ('highpass','lowpass'):
            if kind in moves:
                rest = automation.CONTROLS[kind][2]
                before,audio = audio,automation.sweep(audio,automation.curve(moves[kind],song,len(audio),rest,log=True),kind)
                self._swept = {**getattr(self,'_swept',{}), kind:automation.swept(before,audio,kind)}
        if 'pan' in moves:
            pan = automation.curve(moves['pan'],song,len(audio),self.pan)[:,None]
            level = np.float32(10**(self.gain_db/20))*np.minimum(1,np.concatenate([1-pan,1+pan],axis=1))
        else:
            balance = [min(1.,1-self.pan),min(1.,1+self.pan)]
            level = 10**(self.gain_db/20)*np.array(balance,dtype='float32')
        audio = audio*level
        if 'gain_db' in moves:
            audio = audio*10**(automation.curve(moves['gain_db'],song,len(audio),0.)[:,None]/20)
        for by,duck in self.ducks.items():
            audio = audio*duck.gain(song,by,len(audio))[:,None]
        return audio


def _label(strip):
    source = strip.source
    uid = getattr(strip,'_sound_id',None)
    if isinstance(source,Bank):
        return source.title
    if uid and getattr(strip,'_box',None):
        return f'{strip._box.title(uid)} ({uid[:12]})'
    row = getattr(source,'row',None)  # Surge
    return (row['name']+' (Surge)' if row else Path(source).name if isinstance(source,(str,Path)) else
            uid[:12] if uid else getattr(source,'__name__',type(source).__name__))


class Rack:
    def __init__(self, song):
        self.song = song
        self.strips = {}
        self.removed = set()
        self.master = Master()
        self._dry = playing.DryCache()

    def __getitem__(self, name):
        try:
            return self.strips[name]
        except (KeyError, TypeError):
            raise hints.part(name, self.strips) from None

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
        users = [k for k,v in self.strips.items() if name in v.ducks]
        if users:
            raise ValueError(f'{name} still ducks {", ".join(users)}. Mute it, or first call '
                             f'duck(part, {name!r}, depth_db=0)')
        # Keep a tombstone so a removed part cannot reappear as a dry passthrough.
        strip = self[name]
        del self.strips[name]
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
                unit = self.song.beats_per_bar
                extra = [f'{r.bars(unit)}: {_label(r.strip or strip)}' for r in strip.ranges]
                if extra+strip._moves():
                    info += ' | '+'; '.join(extra+strip._moves())
            lines.append(name+' | '+' '.join(str(n or '.') for n in cells)+' | '+info)
        return '\n'.join(lines)

    def score(self):
        """Resolve the current instruments for inspection or timing checks."""
        current = fork(self.song)
        current.events = [e for e in current.events if e.part not in self.removed]
        for name,strip in self.strips.items():
            players = {id(p):p for p in [strip,*(r.strip for r in strip.ranges if r.strip)]}
            offsets = {k:onset_ms(p.source)/1000 if p.align else None for k,p in players.items()}
            selected = [e for e in current.events if e.part==name]
            if any((e.key is not None)!=callable(strip.source) for e in selected):
                raise ValueError(f'{name}: separate pitched and unpitched events')
            def resolve(e, strip=strip, offsets=offsets):
                player = strip.player(e)
                offset = offsets[id(player)]
                return replace(e, source=player.source, offset=e.offset if offset is None else offset)
            current.edit(selected, resolve)
            if strip.swing[0]!=.5:
                chosen = iter(swung([e for e in current.events if e.part==name], strip, current.beats_per_bar))
                current.events = [next(chosen) if e.part==name else e for e in current.events]
        return current

    def render(self, end, start=0, *, solo=(), mute=(), master=True, final=False, _stems=None):
        solo = (solo,) if isinstance(solo,str) else tuple(solo)
        mute = (mute,) if isinstance(mute,str) else tuple(mute)
        return playing.render(self,end,start,solo,mute,stems=_stems,master=master,final=final)


hints.guard(Strip)
