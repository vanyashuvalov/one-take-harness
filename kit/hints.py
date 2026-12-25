"""Turn a wrong call into the right one. Every error says what the caller probably meant."""
from difflib import get_close_matches
from functools import wraps
import inspect
from numbers import Real

# What people and models type in place of a parameter. The first name the method accepts wins.
_PARAMS = dict(
    threshold='threshold_db', makeup='gain_db', makeup_db='gain_db', ceiling='ceiling_db', rate='rate_hz', wet='mix', bit_depth='bits',
    lowcut='low_cut', highpass='low_cut', lowpass='high_cut', peaks='bells', bands='bells', room_size='size',
    length='bars duration beats', num_bars='bars', count='repeats bars', times='repeats', repeat='repeats', n='repeats bars',
    start='bar beat start', at='bar beat', start_bar='bar', from_bar='bar', position='bar beat', index='bar',
    time='beat beats seconds', end_bar='bars', end='bars', dest='to', target='to part', destination='to', to_bar='to',
    volume='gain gain_db', level='gain gain_db', velocity='gain', vel='gain', gain='gain_db gain', db='gain_db depth_db',
    pitch='value', note='value pitch', key='value', notes='notes rows', dur='duration', len='duration bars',
    depth='depth_db', amount='amount depth_db', attack='attack_ms', release='release_ms', hold='hold_ms',
    source='sound source by', sample='sound source', sidechain='by', trigger='by', name='part name',
    instrument='part source', track='part', tracks='parts', part='parts part name', parts='parts part',
    filename='path', file='path', overwrite='replace', force='replace', semitones='semitones transpose',
    reason='said', quote='said', why='said', rev='revision', version='revision')

# What they type in place of a method or attribute, by class.
_NAMES = dict(
    Session=dict(
        tempo='s.bpm', time_signature='s.beats_per_bar', length='s.bars',
        parts='s.strips, or print(s)', tracks='s.strips, or print(s)', instruments='s.strips, or print(s)',
        channels='s.strips, or print(s)', summary='print(s)', info='print(s)', history='print(s)', revisions='print(s)',
        note="s.bar(i).note(part, beat, 'A3', length)", notes='s.bar(i).phrase(part, [(beat, pitch, length)])',
        phrase='s.bar(i).phrase(part, [(beat, pitch, length)])', hit='s.bar(i).hit(part, beat)',
        hits='s.bar(i).hits(part, [0, 1, 2, 3])', chord="s.bar(i).note(part, beat, chord('Am7'), length)",
        set='s[part].set(gain_db=-3, pan=.2)', volume='s[part].set(gain_db=-3)', gain='s[part].set(gain_db=-3)',
        pan='s[part].set(pan=.2)', mute='s[part].set(mute=True)', solo='s.listen(part)',
        fx="s[part].fx('space', reverb(size=.4, mix=.2))", effect="s[part].fx('space', reverb(size=.4, mix=.2))",
        automate="s.bar(i).automate(part, 'gain_db', [(0, -6), (4, 0)])",
        sidechain='s.duck(part, by)', compress="s[part].fx('glue', compress(threshold_db=-18, ratio=4))", eq="s[part].fx('eq', eq(low_cut=35, bells=[(300, -3)]))",
        repeat='s.copy(bar, bars=n, to=bar)', loop="s.copy(bar, bars=n, to=bar) repeats bars. A recording: s.add('break', loop(path, bars=4)), then s.bar(0).phrase('break', [(0, 0, 16)])", duplicate='s.copy(bar, bars=n, to=bar)',
        extend='s.copy(bar, bars=n, to=bar)', delete='s.cut(bar, bars=n) for bars, s.remove(part) for a part',
        clear='s.bar(i).remove(part, bars=n)', delete_bars='s.cut(bar, bars=n)', insert_bars='s.insert(bar, bars=n)',
        revert='s.undo(), or s.undo(part)', restore='s.undo(), s.undo(part) or Session.open(revision=n)', rollback='s.undo()', redo='Session.open(revision=n)',
        replace='s.swap(part, sound)', change='s.swap(part, sound)', change_sound='s.swap(part, sound)',
        trim='s.shorten(part, ms)', decay='s.shorten(part, ms)', cut_hit='s.shorten(part, ms)',
        track='s.add(part, sound)', add_part='s.add(part, sound)', add_track='s.add(part, sound)',
        play='s.listen(bar=i, bars=n)', bounce="s.export('take.mp3')", mixdown="s.export('take.mp3')",
        write="s.export('take.mp3')", export_mp3="s.export('take.mp3')", check='s.scope(), then s.status()',
        analyze='s.scope()', inspect='s.scope()', find='s.box.find(text)', pick='s.box.pick(id)', search='s.box.find(text)',
        variant="s.branch('A')", variants="print(s), then s.choose('A')", version="s.branch('A')", fork="s.branch('A')",
        merge="s.choose('A')", apply="s.choose('A')", lock='s.keep(part, said=...)', protect='s.keep(part, said=...)',
        unlock='s.release(part, said=...)', allow='s.release(part, said=...)', quantize='with s.edit(part, bar=i, bars=n) as p: change p[j].beat',
        humanize='with s.edit(part, bar=i, bars=n) as p: change p[j].ms', groove='s.swing(.58)', shuffle='s.swing(.58)',
        modulate='s.transpose(semitones)', pitch_shift='s.transpose(semitones)', fade_out='s.master.fade_out(seconds)',
        load='Session.open()', close='nothing. An opened song saves itself when the script ends',
        rename='s.layer(old, new, s[old].source), then s.remove(old)'),
    Strip=dict(
        volume='gain_db', volume_db='gain_db', gain='gain_db', level='gain_db', db='gain_db', muted='mute', panning='pan',
        sound='source', sample='source', instrument='source', solo='s.listen(part)', reverb="fx('space', reverb(...))",
        lowpass="automate('lowpass', [(beat, hz)]), or fx('tone', lowpass(hz))",
        highpass="automate('highpass', [(beat, hz)]), or fx('tone', highpass(hz))",
        note='s.bar(i).note(part, beat, pitch, length)', hit='s.bar(i).hit(part, beat)', notes='s.pattern(part, bar=i, bars=n)',
        duck='s.duck(part, by)', sidechain='s.duck(part, by)', swap='s.swap(part, sound)', effect='fx(name, effect)',
        add_effect='fx(name, effect)', eq="fx('eq', eq(low_cut=35, bells=[(300, -3)]))", compress="fx('glue', compress(threshold_db=-18, ratio=4))",
        saturate="fx('dirt', saturate(2))", chorus="fx('chorus', chorus())", delay="fx('echo', delay(beats=.5, bpm=s.bpm, mix=.2))"),
    Bar=dict(
        clear='b.remove(part)', delete='b.remove(part)', add='b.note(part, beat, pitch, length) or b.hit(part, beat)',
        notes='b.phrase(part, [(beat, pitch, length)])', chord="b.note(part, beat, chord('Am7'), length)",
        chords="b.phrase(part, [(0, chord('Am7'), 4)])", play='b.note or b.hit', pattern='b.place(part, pattern)',
        repeat='s.copy(bar, bars=n, to=bar)', edit='with s.edit(part, bar=i, bars=n) as p:', set='s[part].set(...)'),
    Pattern=dict(add='p.note(beat, pitch, length) or p.hit(beat)', transpose='p.vary(transpose=n)', swing='s.swing(.58)',
                 gain='p.velocity([1, .7])', length='p.beats', repeat='b.place(part, p, repeats=n)'),
    Point=dict(velocity='gain', volume='gain', length='duration', time='beat', position='beat', key='pitch', note='pitch',
               timing='ms', start='beat'),
    SoundBox=dict(search='box.find(text)', load='box.pick(id)', get='box.pick(id)', open='box.pick(id)',
                  play='box.listen(id)', hear='box.listen(id)', download='box.pick(id)', card='box.listen(id)'),
    Master=dict(volume='gain_db', gain='gain_db', level='gain_db', volume_db='gain_db',
                fade='fade_out(seconds)', limiter="fx('limit', limit(ceiling_db=-1))", eq="fx('eq', eq(low_cut=30))",
                compress="fx('glue', compress(threshold_db=-12, ratio=2))", clipper='clip', softclip='clip', soft_clip='clip'))
_LETTER = dict(Session='s.', Strip='s[part].', Bar='b.', Pattern='p.', Point='p[i].', SoundBox='box.', Master='s.master.')


def closest(word, options):
    """The likeliest intended name, or None."""
    options = list(options)
    low = {str(x).casefold(): x for x in options}
    word = str(word).casefold()
    if word in low:
        return low[word]
    found = get_close_matches(word, low, 1, .6)
    return low[found[0]] if found else next((v for k, v in low.items() if len(word) > 2 and (word in k or k in word)), None)


def _public(cls):
    names = {n for n in dir(cls) if not n.startswith('_')}
    return names | {n for n in getattr(cls, '__dataclass_fields__', ()) if not n.startswith('_')}


def unknown(cls, name):
    """What to write instead of a name the class does not have."""
    kind = cls.__name__
    front = _LETTER.get(kind, '')
    told = _NAMES.get(kind, {}).get(name.casefold())
    if told is None:
        near = closest(name, _public(cls))
        return f'{front}{name} does not exist. ' + (f'Did you mean {front}{near}?' if near else
                                                   'print(s) shows the song, AGENTS.md lists the commands')
    if told in _public(cls):
        told = front+told
    return f'{front}{name} does not exist. Use {told}'


def _call(cls, name, sig):
    shown = [str(p.replace(annotation=inspect.Parameter.empty)) for n, p in sig.parameters.items()
             if n not in ('self', 'cls') and not n.startswith('_')]
    first = next((i for i, p in enumerate([p for n, p in sig.parameters.items() if n not in ('self', 'cls') and not n.startswith('_')])
                  if p.kind is p.KEYWORD_ONLY), None)
    if first is not None and not any(x.startswith('*') for x in shown):
        shown.insert(first, '*')
    return f"{_LETTER.get(cls.__name__, '')}{name}({', '.join(shown)})"


def _explain(cls, name, sig, args, kwargs):
    """A call that does not fit its signature: name the wrong or the missing argument."""
    params = {n: p for n, p in sig.parameters.items() if n not in ('self', 'cls') and not n.startswith('_')}
    text = []
    for word in kwargs:
        if word in params:
            continue
        near = next((n for n in _PARAMS.get(word, '').split() if n in params and n not in kwargs), None) or \
            closest(word, [n for n in params if n not in kwargs])
        text.append(f'no {word}='+(f', did you mean {near}={kwargs[word]!r}?' if near else ''))
    try:
        given = sig.bind_partial(*args, **{k: v for k, v in kwargs.items() if k in sig.parameters}).arguments
        need = [n for n, p in params.items() if p.default is p.empty and n not in given
                and p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD)]
        if need:
            text.append('still needs '+', '.join(need))
    except TypeError:
        text.append('too many positional values. Name those after the *' )
    return f"{_call(cls, name, sig)}: {'; '.join(text)}"


def _wrapped(cls, name, method):
    sig = inspect.signature(method)

    @wraps(method)
    def call(*args, **kwargs):
        try:
            return method(*args, **kwargs)
        except TypeError:
            try:
                sig.bind(*args, **kwargs)
            except TypeError:
                pass
            else:
                raise  # The call was fine, the problem is inside.
        raise TypeError(_explain(cls, name, sig, args, kwargs)) from None
    return call


def explained(function):
    """The same help for a plain function."""
    return _wrapped(type('', (), {}), function.__name__, function)


def guard(cls, *, settable=None):
    """Explain unknown names and bad arguments. With settable, refuse to assign anything else."""
    for name in _public(cls):
        method = inspect.getattr_static(cls, name, None)
        if inspect.isfunction(method):
            setattr(cls, name, _wrapped(cls, name, method))
        elif isinstance(method, classmethod):
            setattr(cls, name, classmethod(_wrapped(cls, name, method.__func__)))

    def missing(self, name):
        if name.startswith('_'):
            raise AttributeError(name)
        raise AttributeError(unknown(cls, name))
    cls.__getattr__ = missing
    if settable is not None:
        plain = cls.__setattr__

        def assign(self, name, value):
            if name.startswith('_') or name in settable or isinstance(inspect.getattr_static(cls, name, None), property):
                return plain(self, name, value)
            if name in _public(cls):
                raise AttributeError(f'{_LETTER.get(cls.__name__, "")}{name} is a command. Call it instead of assigning')
            raise AttributeError(unknown(cls, name))
        cls.__setattr__ = assign
    return cls


class UnknownPart(KeyError):
    def __str__(self):
        return self.args[0]


def part(name, strips):
    near = closest(name, strips) if isinstance(name, str) else None
    have = ', '.join(strips) or 'none yet'
    return UnknownPart(f'No part {name!r}. '+(f'Did you mean {near!r}? ' if near else '') +
                       f'Parts: {have}. Create one with s.add({name!r}, sound)')


def setting(changes, allowed, where):
    """set(volume=-3) and similar."""
    text = []
    for word, value in changes.items():
        if word in allowed:
            continue
        near = next((n for n in (*_PARAMS.get(word, '').split(), _NAMES['Strip'].get(word, '')) if n in allowed), None) or \
            closest(word, allowed)
        text.append(f'no {word!r}'+(f', did you mean {near}={value!r}?' if near and not callable(value) else ''))
    return ValueError(f"{where}.set: {'; '.join(text)} Settings: {', '.join(allowed)}")


def rows(beats, gains):
    """hits(part, beats, gain=[...]) as rows."""
    cells = ', '.join(f'({b}, {g})' for b, g in list(zip(beats, gains))[:8])
    return ValueError(f'gain is one number for all hits. For accents write rows of (beat, gain): b.hits(part, [{cells}])')


def gain(value, where):
    """Note gain is linear. Catch MIDI velocities and decibels before they reach the speakers."""
    if isinstance(value, bool) or not isinstance(value, Real) or value != value:
        raise ValueError(f'{where}: gain must be one number, got {value!r}. 1 is full level, .5 is 6 dB lower')
    if value < 0:
        raise ValueError(f'{where}: gain {value:g} looks like decibels. Here 1 is full level: write {10**(value/20):.2g}, '
                         f'or move the whole part with s[part].set(gain_db={value:g})')
    if value > 8:
        guess = f'a MIDI velocity: write {value/127:.2g}' if value <= 127 else 'too loud'
        raise ValueError(f'{where}: gain {value:g} looks like {guess}. Here 1 is full level')
    return value


def effect(name, options, where, have):
    """fx('reverb', mix=.2) names an effect instead of passing one."""
    import effects
    if name in effects.READY:
        sample = dict(lowpass='1200', highpass='200', saturate='2', tape='.4', reverb='size=.4, mix=.2',
                      delay='beats=.5, bpm=s.bpm, mix=.2', eq='low_cut=35, bells=[(300, -3)]', width='.5').get(name, '')
        known = inspect.signature(getattr(effects, name)).parameters
        if options and options.keys() <= known.keys():
            sample = ', '.join(f'{k}={v!r}' for k, v in options.items())
            left = [k for k, p in known.items() if p.default is p.empty and k not in options]
            sample += ''.join(f', {k}=.4' for k in left)
        return ValueError(f"Pass the effect itself: from effects import {name}, then {where}.fx({name!r}, {name}({sample}))")
    return ValueError(f'{where} has no effect {name!r} to remove (it has: {", ".join(have) or "none"}). '
                      f'To add one pass it: {where}.fx({name!r}, effect). Ready ones in effects: {", ".join(effects.READY)}')


def own_code(name, effect, where):
    """Say at once that song.json cannot rebuild a hand-written effect. Later it would only be missing."""
    import effects
    import project
    if 'custom' in project.effect_state(effect):
        project.say(f'{where} effect {name!r} is custom code. song.json cannot store it, so every later script must add it again. '
                    f'These are stored: {", ".join(effects.READY)} from effects, and desk.chain of Pedalboard effects')


def control(name, controls):
    """volume, cutoff and similar words for an automated control."""
    words = dict(volume='gain_db', gain='gain_db', level='gain_db', vol='gain_db', db='gain_db', cutoff='lowpass',
                 filter='lowpass', brightness='lowpass', lpf='lowpass', tone='lowpass', hpf='highpass', panning='pan')
    near = words.get(str(name).casefold()) or closest(name, controls)
    return ValueError(f'Cannot automate {name!r}. '+(f'Did you mean {near!r}? ' if near else '') +
                      f'Controls: {", ".join(controls)}')


def sound(text, command):
    """A sound given by its description instead of a file or pick."""
    return FileNotFoundError(f'{text!r} is not a file here. To choose a sound by name: print(s.box.find({text!r})), '
                             f'then {command} with s.box.pick(id)')
