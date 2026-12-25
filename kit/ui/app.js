// A micro sequencer. Every track is its own recording, so level, pan, mute and solo answer at once.
const $ = id => document.getElementById(id)
const icon = (d, solid) => `<svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" ${solid ? 'fill="currentColor"' : 'fill="none" stroke="currentColor" stroke-width="1.7"'}><path d="${d}"/></svg>`
const icons = {
  Play: icon('M5 2L22 12L5 22Z', 1), Pause: icon('M5 3H10V21H5ZM14 3H19V21H14Z', 1), Back: icon('M2 3H5V21H2ZM21 3L6 12L21 21Z', 1),
  Close: icon('M5 5L19 19M19 5L5 19'), Lock: icon('M6 11h12v9H6ZM8.5 11V8a3.5 3.5 0 0 1 7 0v3'),
  Speaker: icon('M3 9v6h4l5 4V5L7 9ZM16 8.5a5 5 0 0 1 0 7M18.5 6a8.5 8.5 0 0 1 0 12')
}
const RATE = 44100, CHUNK = 2, LOW = -40, HIGH = 12
let song, trial = null                    // trial: a sound that is heard but not chosen yet
const solo = new Set(), rows = new Map()  // name → the live parts of one track row
let bar = 0                               // width of a bar in pixels, 0 fits the window
let playing = false, head = 0, from = 0, started = 0, last = 0, request = 0

// Server

async function api(path, body, raw) {
  const reply = await fetch('/api/' + path, body && {method: 'POST', headers: {'X-One-Take': '1'}, body: raw ? body : JSON.stringify(body)})
  const answer = await reply.json()
  if (!reply.ok) throw Error(answer.error.replace(/^\w+Error: /, ''))
  return answer
}
let hush
function say(text, stay) {
  clearTimeout(hush)
  $('notice').textContent = text
  $('notice').hidden = !text
  if (text && !stay) hush = setTimeout(() => { $('notice').hidden = true }, 4000)
}
let queue = Promise.resolve(), waiting = 0
/** Save in order. The page never waits for it, because the change is already heard. */
function save(action, data, done) {
  waiting++
  return queue = queue.then(async () => {
    try {
      const next = await api(action, {...data, revision: song.revision})
      if (waiting === 1) await show(next)
      else song.revision = next.revision
      if (done) say(done)
      return true
    } catch (error) {
      say(error.message)
      // The page may show a change that was not saved.
      if (waiting === 1) await api('song').then(show, () => {})
      return false
    } finally {
      waiting--
    }
  })
}

// Sound

let audio, bus, bend, output, voices = new Map()  // stem key → playing voice
const chunks = new Map()
function context() {
  if (!audio) {
    audio = new AudioContext({sampleRate: RATE})
    output = audio.createGain()
    output.gain.value = $('volume').value ** 2
    output.connect(audio.destination)
    // The soft clipper of kit/dsp.py, on the sum. A shaper reads -1..1, so the mix passes it at an eighth.
    bus = audio.createGain()
    bend = audio.createWaveShaper()
    const back = audio.createGain()
    bus.gain.value = 1 / 8
    back.gain.value = 8
    bend.oversample = '4x'
    bus.connect(bend)
    bend.connect(back)
    back.connect(output)
  }
  return audio
}
function chunk(key, i) {
  const id = key + '/' + i, known = chunks.get(id)
  if (known) return known
  const job = fetch(`/api/audio?key=${key}&chunk=${i}`).then(async reply => {
    if (reply.status === 204) return null
    if (!reply.ok) throw Error((await reply.json()).error)
    const data = new Float32Array(await reply.arrayBuffer()), length = data.length / 2
    const buffer = context().createBuffer(2, length, RATE)
    for (const side of [0, 1]) {
      const channel = buffer.getChannelData(side)
      for (let j = 0; j < length; j++) channel[j] = data[2 * j + side]
    }
    return buffer
  })
  job.catch(() => chunks.delete(id))
  chunks.set(id, job)
  for (const old of chunks.keys()) if (chunks.size > 240) chunks.delete(old)
  return job
}
const CLIP = Float32Array.from({length: 65537}, (_, i) => {
  const x = (i / 32768 - 1) * 8, over = Math.abs(x) - .5
  return (over <= 0 ? x : Math.sign(x) * (.5 + .4 * Math.tanh(over * (1 + 3 * over ** 2 / (over ** 2 + .09)) / .4))) / 8
})
/** What should be heard now: stem key → [left, right]. */
function wanted(song) {
  const out = new Map(), all = 10 ** (song.master_db / 20)
  let exact = !solo.size && !trial
  for (const t of song.tracks) {
    const on = trial?.part === t.name || (solo.size ? solo.has(t.name) : !t.mute), level = on ? all * 10 ** (t.gain_db / 20) : 0
    const pan = t.moving.includes('pan') ? 0 : t.pan
    out.set(trial?.part === t.name ? trial.stem : t.stem, [level * Math.min(1, 1 - pan), level * Math.min(1, 1 + pan)])
  }
  if (song.rest) out.set(song.rest, exact ? [all, all] : [0, 0])
  return out
}
function voice(key) {
  const split = audio.createChannelSplitter(2), merge = audio.createChannelMerger(2), sides = [audio.createGain(), audio.createGain()]
  const input = audio.createGain()
  input.channelCount = 2
  input.channelCountMode = 'explicit'
  input.connect(split)
  sides.forEach((side, i) => { side.gain.value = 0; split.connect(side, i); side.connect(merge, 0, i) })
  merge.connect(bus)
  return {key, input, sides, merge, sources: new Set(), next: 0, live: true}
}
function level(v, target, slow = .012) {
  v.sides.forEach((side, i) => side.gain.setTargetAtTime(target[i], audio.currentTime, slow))
}
function drop(v) {
  v.live = false
  level(v, [0, 0], .008)
  setTimeout(() => { v.sources.forEach(s => s.stop()); v.merge.disconnect() }, 80)
}
const heardAt = time => from + time - started
function pump(v) {
  const until = Math.min(song.seconds, heardAt(audio.currentTime) + 3)
  while (v.live && v.next * CHUNK < until) {
    const i = v.next++
    chunk(v.key, i).then(buffer => {
      if (!v.live || !buffer) return
      const at = started + i * CHUNK - from, late = audio.currentTime + .005 - at
      if (late >= buffer.duration) return
      const source = audio.createBufferSource()
      source.buffer = buffer
      source.connect(v.input)
      late > 0 ? source.start(at + late, late) : source.start(at)
      v.sources.add(source)
      source.onended = () => v.sources.delete(source)
    }, error => v.live && say(error.message))
  }
}
/** Bring what is heard in line with the page. New recordings join at the same moment. */
function mix() {
  if (!playing) return
  const want = wanted(song)
  if (Boolean(bend.curve) !== song.clip) bend.curve = song.clip ? CLIP : null
  for (const [key, target] of want) {
    let v = voices.get(key)
    if (!v) {
      v = voice(key)
      v.next = Math.floor(heardAt(audio.currentTime) / CHUNK)
      voices.set(key, v)
      pump(v)
    }
    level(v, target)
  }
  for (const [key, v] of voices) if (!want.has(key)) {
    voices.delete(key)
    drop(v)
  }
}
async function play(at = head) {
  const mine = ++request
  context().resume()  // Safari accepts this only inside the click.
  at = head = Math.max(0, Math.min(at, song.seconds - .05))
  $('play').setAttribute('aria-busy', true)
  try {
    // Start together, once every track has its first two seconds.
    const i = Math.floor(at / CHUNK)
    await Promise.all([...wanted(song).keys()].map(key => chunk(key, i)))
    if (mine !== request) return
    voices.forEach(drop)
    voices = new Map()
    from = head = at  // The old playback moved the line while this one was loading.
    started = Math.ceil((audio.currentTime + .04) * RATE) / RATE
    playing = true
    mix()
  } catch (error) {
    if (mine === request) { stop(); say(error.message) }
  }
  if (mine === request) $('play').removeAttribute('aria-busy')
  paint()
}
function stop() {
  request++
  playing = false
  voices.forEach(drop)
  voices = new Map()
  $('play').removeAttribute('aria-busy')
  paint()
}
function seek(at) {
  if (playing) return play(at)
  head = Math.max(0, Math.min(at, song.seconds - .05))
  place()
}
setInterval(() => { if (playing) voices.forEach(pump) }, 250)

// Drawing

function make(tag, className, text) {
  const node = document.createElement(tag)
  if (className) node.className = className
  if (text != null) node.textContent = text
  return node
}
const put = (node, text) => { if (node.textContent !== text) node.textContent = text }
const beatSeconds = () => 60 / song.bpm
const short = name => name.split('/').pop().replace(/\.(wav|aiff?|flac|mp3|ogg)$/i, '')
const decibels = x => (x > 0 ? '+' : '') + Math.round(x * 10) / 10 + ' dB'
const side = x => Math.abs(x) < .005 ? 'Center' : Math.round(Math.abs(x) * 100) + (x < 0 ? ' left' : ' right')
const HEIGHT = 56, PAD = 6
/** Vertical place of the notes: top edge of a pitch, its thickness and the pitch under a point. */
function staff(notes, pitched) {
  if (!pitched) return {top: () => PAD, thick: HEIGHT - 2 * PAD, at: () => null}
  const pitches = notes.map(n => n[2]), low = notes.length ? Math.min(...pitches) : 57, high = notes.length ? Math.max(...pitches) : 69
  const span = high - low, thick = Math.max(3, Math.min(8, (HEIGHT - 2 * PAD) / (span + 1))), room = HEIGHT - 2 * PAD - thick
  const step = span ? room / span : thick, base = span ? HEIGHT - PAD - thick : HEIGHT / 2 - thick / 2
  return {top: pitch => base - (pitch - low) * step, thick, at: y => Math.round(low + (base + thick / 2 - y) / step), step}
}
/** Blocks where samples and notes start, as long as they sound. */
function lane(svg, notes, pitched) {
  const unit = bar / song.beats, groups = {}, {top, thick} = staff(notes, pitched)
  if (drag?.moved && svg === drag.svg) notes = notes.map(n => n === drag.note ? drag.now : n).sort((a, b) => a[0] - b[0])
  notes.forEach(([beat, length, pitch, gain], i) => {
    const next = pitched ? Infinity : notes[i + 1]?.[0] ?? Infinity
    const x = beat * unit, w = Math.max(3, Math.min(length, next - beat) * unit - 1), y = top(pitch)
    const loud = Math.max(1, Math.min(4, Math.ceil(gain * 4)))
    const group = groups[loud] ??= {body: '', edge: ''}
    group.body += `M${x.toFixed(1)} ${y.toFixed(1)}h${w.toFixed(1)}v${thick.toFixed(1)}h${-w.toFixed(1)}Z`
    group.edge += `M${x.toFixed(1)} ${y.toFixed(1)}h${Math.min(2, w)}v${thick.toFixed(1)}h${-Math.min(2, w)}Z`
  })
  svg.innerHTML = Object.entries(groups).map(([loud, g]) => `<g style="--loud:${36 + 14 * loud}%"><path class="body" d="${g.body}"/><path d="${g.edge}"/></g>`).join('')
}
function slider(name, min, max, step, rest, text, input, commit) {
  const box = make('label', 'fader'), range = make('input'), value = make('span')
  Object.assign(range, {type: 'range', min, max, step, ariaLabel: name})
  const set = x => {
    range.value = x
    range.style.setProperty('--filled', (range.value - min) / (max - min))
    put(value, text(+x))
  }
  range.oninput = () => { set(range.value); input(+range.value) }
  range.onchange = () => commit(+range.value)
  range.ondblclick = () => { set(rest); input(rest); commit(rest) }
  range.title = 'Double-click to reset'
  box.append(range, value)
  return {box, range, set}
}
const track = name => song.tracks.find(t => t.name === name)
function row(name) {
  const box = make('div', 'track'), top = make('div', 'head'), title = make('strong', '', name)
  const lock = make('button', 'lock'), mute = make('button', 'key mute', 'M'), alone = make('button', 'key solo', 'S')
  const sound = make('button', 'sound'), strip = make('div', 'lane')
  const live = (field, x) => { track(name)[field] = x; mix() }
  const send = (field, x) => save('mix', {part: name, [field]: x})
  const gain = slider(`${name} level`, LOW, HIGH, .5, 0, x => x <= LOW ? 'Off' : decibels(x), x => live('gain_db', x <= LOW ? -120 : x), x => send('gain_db', x <= LOW ? -120 : x))
  const pan = slider(`${name} pan`, -1, 1, .05, 0, side, x => live('pan', x), x => send('pan', x))
  pan.box.classList.add('pan')
  lock.innerHTML = icons.Lock
  lock.title = 'The agent leaves this track as it is. Click to allow changes'
  lock.ariaLabel = `Allow the agent to change ${name}`
  lock.onclick = () => save('keep', {part: name, on: false}, `The agent may change ${name} again`)
  mute.ariaLabel = `Mute ${name}`
  alone.ariaLabel = `Solo ${name}`
  mute.onclick = () => { live('mute', !track(name).mute); paint(); send('mute', track(name).mute) }
  alone.onclick = () => { solo.has(name) ? solo.delete(name) : solo.add(name); mix(); paint() }
  sound.onclick = () => choose(name)
  strip.innerHTML = '<svg aria-hidden="true"></svg><i class="ghost" hidden></i>'
  editing(name, strip)
  const line = make('div', 'name')
  line.append(title, lock, mute, alone)
  top.append(line, sound, gain.box, pan.box)
  box.append(top, strip)
  box.ondragover = e => { e.preventDefault(); box.classList.add('over') }
  box.ondragleave = () => box.classList.remove('over')
  box.ondrop = e => { e.preventDefault(); box.classList.remove('over'); if (e.dataTransfer.files[0]) upload(name, e.dataTransfer.files[0]) }
  return {box, lock, mute, alone, sound, gain, pan, svg: strip.firstChild}
}
// Editing hits and notes

let drag = null
/** The finest grid that is still easy to hit at this zoom. The page draws the same one. */
const grid = () => [.125, .25, .5].find(step => step * bar / song.beats >= 8) ?? 1
const pitchName = key => ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'][(key % 12 + 12) % 12] + (Math.floor(key / 12) - 1)
function editing(name, strip) {
  const svg = strip.firstChild, ghost = strip.lastChild
  const point = e => {
    const box = svg.getBoundingClientRect()
    return {x: e.clientX - box.left, y: e.clientY - box.top, unit: bar / song.beats}
  }
  /** The block under the pointer. Thin ones get a little more room. */
  const under = ({x, y, unit}) => {
    const {notes, pitched} = track(name), {top, thick} = staff(notes, pitched)
    let best = null, near = 4
    notes.forEach((n, i) => {
      const end = pitched ? n[0] + n[1] : Math.min(n[0] + n[1], notes[i + 1]?.[0] ?? Infinity)
      const away = Math.max(n[0] * unit - x, x - Math.max(end * unit, n[0] * unit + 3), 0)
      const off = pitched ? Math.max(top(n[2]) - y, y - top(n[2]) - thick, 0) : 0
      if (Math.max(away, off) < near) { near = Math.max(away, off); best = n }
    })
    return best
  }
  /** Where a click would put a new one. */
  const cell = ({x, y, unit}) => {
    const t = track(name), step = grid(), last = (song.bars + 1) * song.beats - step
    const beat = Math.max(0, Math.min(last, Math.floor(x / unit / step + 1e-6) * step))
    return [beat, t.pitched ? Math.max(0, Math.min(127, staff(t.notes, true).at(y))) : null]
  }
  const hint = (beat, pitch, width) => {
    const t = track(name), {top, thick} = staff(t.notes, t.pitched), unit = bar / song.beats
    ghost.style.cssText = `left:${beat * unit}px;width:${width * unit}px;height:${thick}px;top:${svg.getBoundingClientRect().top - strip.getBoundingClientRect().top + top(pitch)}px`
    ghost.dataset.note = pitch == null ? '' : t.loop ? 'From beat ' + Math.round(pitch) : pitchName(Math.round(pitch))
    ghost.hidden = false
  }
  const busy = () => track(name).fixed || trial?.part === name
  strip.onpointerdown = e => {
    if (e.button || busy()) return
    const at = point(e)
    drag = {svg, at, note: under(at), moved: false}
    strip.setPointerCapture(e.pointerId)
  }
  strip.onpointermove = e => {
    if (busy()) return
    const at = point(e), t = track(name)
    if (drag?.svg === svg && drag.note) {
      if (!drag.moved && Math.hypot(at.x - drag.at.x, at.y - drag.at.y) < 4) return
      // Move in whole grid steps, so a hit played a little early or late keeps its feel.
      const n = drag.note, step = grid(), last = (song.bars + 1) * song.beats - step
      const by = Math.max(-n[4], Math.min(last - n[4], Math.round((at.x - drag.at.x) / at.unit / step) * step))
      const up = t.pitched ? Math.round((drag.at.y - at.y) / staff(t.notes, true).step) : 0
      drag.moved = true
      drag.now = [n[0] + by, n[1], t.pitched ? Math.max(0, Math.min(127, n[2] + up)) : null, n[3], n[4] + by]
      lane(svg, t.notes, t.pitched)
      t.pitched ? hint(drag.now[0], drag.now[2], 0) : ghost.hidden = true
    } else if (!drag) {
      const over = under(at)
      strip.style.cursor = over ? 'grab' : 'copy'
      over || e.pointerType === 'touch' ? ghost.hidden = true : hint(...cell(at), grid())
    }
  }
  strip.onpointerleave = () => { if (!drag) ghost.hidden = true }
  strip.onpointercancel = () => { drag = null; ghost.hidden = true; draw() }
  strip.onpointerup = e => {
    if (drag?.svg !== svg) return
    const {note, now, moved, at} = drag, t = track(name), end = point(e)
    drag = null
    ghost.hidden = true
    if (!note && Math.hypot(end.x - at.x, end.y - at.y) > 6) return
    const put = row => { t.notes = [...t.notes.filter(n => n !== note && !(row && Math.abs(n[4] - row[4]) < .001 && n[2] === row[2])), ...(row ? [row] : [])].sort((a, b) => a[0] - b[0]) }
    if (!note) {
      const [beat, pitch] = cell(at), near = t.notes.reduce((a, n) => !a || Math.abs(n[0] - beat) < Math.abs(a[0] - beat) ? n : a, null)
      put([beat, near?.[1] ?? 1, pitch, near?.[3] ?? 1, beat])
      save('note', {part: name, to: beat, pitch})
    } else if (!moved) {
      put(null)
      save('note', {part: name, at: note[4], key: note[2]})
    } else if (now[4] !== note[4] || now[2] !== note[2]) {
      put(now)
      save('note', {part: name, at: note[4], key: note[2], to: now[4], pitch: now[2]})
    }
    lane(svg, t.notes, t.pitched)
  }
}
/** Width of the bars. By default the whole song fits, but never too tight to read. */
function scale(next) {
  const room = $('seq').clientWidth - (innerWidth > 700 ? $('ruler').firstElementChild.offsetWidth : 0)
  const fit = Math.max(44, room / (song.bars + 1))
  if (next) {
    // Zoom around the line.
    const x = head / beatSeconds() / song.beats, left = x * bar - $('seq').scrollLeft
    bar = Math.max(fit, Math.min(640, bar * next))
    zoomed = bar > fit + 1
    draw()
    $('seq').scrollLeft = x * bar - Math.max(0, Math.min(left, room / 2))
  } else if (!zoomed) bar = fit
}
let zoomed = false
function draw() {
  const unit = bar / song.beats
  $('inner').style.setProperty('--bar', bar + 'px')
  $('inner').style.setProperty('--unit', unit * grid() + 'px')
  $('inner').style.setProperty('--long', bar * (song.bars + 1) + 'px')
  const every = [1, 2, 4, 8, 16].find(n => n * bar >= 30) ?? 32
  $('bars').replaceChildren(...Array.from({length: Math.ceil(song.bars / every)}, (_, i) => {
    const mark = make('span', '', i * every)
    mark.style.left = i * every * bar + 'px'
    return mark
  }))
  for (const t of song.tracks) lane(rows.get(t.name).svg, trial?.part === t.name ? trial.notes : t.notes, t.pitched)
  place()
}
/** Everything that moves with time. */
function place() {
  const beat = head / beatSeconds(), x = beat / song.beats * bar
  $('line').style.transform = `translate3d(${x}px,0,0)`
  const at = Math.floor(beat / song.beats + 1e-6)
  put($('now'), at + '.' + (Math.floor(beat - at * song.beats + 1e-6) + 1))
  put($('clock'), Math.floor(head / 60) + ':' + String(Math.floor(head % 60)).padStart(2, '0'))
  if (playing && zoomed) {
    const room = $('seq').clientWidth - (innerWidth > 700 ? $('ruler').firstElementChild.offsetWidth : 0), left = $('seq').scrollLeft
    if (x > left + room - 20 || x < left) $('seq').scrollLeft = x - 40
  }
}
function heard() {
  // The clock of the speakers, not of the buffer that is being filled.
  const stamp = audio.getOutputTimestamp?.()
  return Math.max(from, heardAt(stamp?.performanceTime ? stamp.contextTime + (performance.now() - stamp.performanceTime) / 1000 : audio.currentTime))
}
function frame(time) {
  if (playing) {
    // Follow the speakers softly. Their clock advances in blocks and would shake the line.
    const real = heard()
    head += Math.min(.1, (time - last) / 1000)
    head = Math.abs(real - head) > .12 ? real : head + (real - head) * .04
    if (real >= song.seconds) { stop(); head = $('seq').scrollLeft = 0 }
    place()
  }
  last = time
  requestAnimationFrame(frame)
}
/** Everything that changes with a click. */
function paint() {
  if (!song) return
  $('play').disabled = false
  $('play').innerHTML = playing ? icons.Pause : icons.Play
  $('play').ariaLabel = playing ? 'Pause' : 'Play'
  for (const t of song.tracks) {
    const r = rows.get(t.name)
    r.mute.setAttribute('aria-pressed', t.mute)
    r.alone.setAttribute('aria-pressed', solo.has(t.name))
    r.lock.hidden = !t.kept
    r.box.classList.toggle('silent', solo.size ? !solo.has(t.name) : t.mute)
    put(r.sound, short(trial?.part === t.name ? trial.sound : t.sound))
    r.sound.disabled = t.fixed || t.loop
    r.sound.title = t.fixed || t.loop ? '' : 'Replace the sound'
    r.box.classList.toggle('open', picking === t.name)
    r.mute.disabled = r.gain.range.disabled = r.pan.range.disabled = t.fixed
    if (t.moving.includes('pan')) r.pan.range.disabled = true
    if (!r.box.contains(document.activeElement) || document.activeElement.type !== 'range') {
      r.gain.set(Math.max(LOW, t.gain_db))
      r.pan.set(t.pan)
    }
  }
  place()
}
async function show(next) {
  if (song?.revision === next.revision && song.tracks.every((t, i) => t.stem === next.tracks[i]?.stem)) { song = next; draw(); return paint() }
  const speed = song ? song.bpm / next.bpm : 1
  if (song && playing) {
    // Keep playing the old recordings until the new ones are ready.
    const i = Math.floor(head * speed / CHUNK), fresh = [...wanted(next).keys()].filter(key => speed !== 1 || !voices.has(key))
    await Promise.allSettled(fresh.flatMap(key => [chunk(key, i), chunk(key, i + 1)]))
  }
  song = next
  document.title = song.title + ' · One Take'
  put($('title'), song.title)
  put($('facts'), song.key || '')
  if (document.activeElement !== $('bpm') && !tempoTimer) $('bpm').value = song.bpm
  $('undo').disabled = !song.undo
  for (const name of rows.keys()) if (!track(name)) { rows.delete(name); solo.delete(name) }
  for (const t of song.tracks) if (!rows.has(t.name)) rows.set(t.name, row(t.name))
  const order = song.tracks.map(t => rows.get(t.name).box)
  if (order.length !== $('tracks').children.length || order.some((x, i) => x !== $('tracks').children[i])) $('tracks').replaceChildren(...order)
  if (picking && !track(picking)) closePicker()
  scale()
  if (speed !== 1) head *= speed  // The same beat in the new tempo
  draw()
  if (speed !== 1 && playing) play(head)
  else mix()
  paint()
}
let failed = false
async function refresh() {
  if (waiting || drag || document.activeElement?.matches('.fader input:active')) return
  try {
    const next = await api('song')
    if (waiting || drag) return
    const changed = song && next.revision !== song.revision
    if (!song || changed) await show(next)
    if (changed) say('The agent changed the song')
    else if (failed) say('')
    failed = false
  } catch (error) {
    failed = true
    say(error instanceof TypeError ? 'The sequencer has stopped. Ask the agent for a new link.' : error.message, true)
  }
}

// Replacing a sound

let picking = null, looking = 0
async function choose(name) {
  if (picking === name) return closePicker()
  closePicker()
  picking = name
  $('picker-title').textContent = name
  $('query').value = ''
  $('query').placeholder = track(name).pitched ? 'Search instruments' : 'Search samples'
  $('upload').hidden = track(name).pitched
  $('picker').hidden = false
  paint()
  list()
}
function closePicker() {
  picking = null
  looking++
  $('picker').hidden = true
  $('use').disabled = true
  if (trial) {
    trial = null
    mix()
    draw()
  }
  paint()
}
async function list() {
  const mine = ++looking, name = picking, query = $('query').value.trim()
  $('sounds').replaceChildren(make('li', 'hint', 'Searching…'))
  try {
    const {sounds} = await api(`sounds?part=${encodeURIComponent(name)}&q=${encodeURIComponent(query)}`)
    if (mine !== looking) return
    const items = sounds.map(s => {
      const item = make('li'), button = make('button', 'choice', short(s.name))
      button.append(make('small', '', s.note))
      button.onclick = () => hear(name, s.id, button)
      item.append(button)
      return item
    })
    const drum = name.match(/kick|snare|clap|hat|tom|ride|crash|perc|shaker|rim|cymbal|808/i)?.[0].toLowerCase()
    if (!query && !track(name).pitched && drum) {
      const more = make('button', 'choice more', `Find more: ${drum}`)
      more.onclick = () => { $('query').value = drum; list() }
      const item = make('li')
      item.append(more)
      items.push(item)
    }
    $('sounds').replaceChildren(...(items.length ? items : [make('li', 'hint', query ? 'Nothing found. Try one shorter word.' : 'Type what you are looking for.')]))
  } catch (error) {
    if (mine === looking) $('sounds').replaceChildren(make('li', 'hint', error.message))
  }
}
async function hear(name, sound, button) {
  const mine = ++looking
  document.querySelectorAll('.choice').forEach(x => x.setAttribute('aria-pressed', x === button))
  button?.setAttribute('aria-busy', true)
  try {
    const next = await api('try', {part: name, sound})
    if (mine !== looking || picking !== name) return
    trial = {...next, part: name, id: sound}
    $('use').disabled = false
    draw()
    paint()
    if (playing) mix()
    else {
      // Start where this track plays.
      const beat = head / beatSeconds(), first = trial.notes.find(n => n[0] >= beat - .01) ?? trial.notes[0]
      if (first && !trial.notes.some(n => n[0] <= beat && n[0] + n[1] > beat)) head = Math.max(0, first[0] * beatSeconds())
      play()
    }
  } catch (error) {
    if (mine === looking) say(error.message)
  }
  button?.removeAttribute('aria-busy')
}
async function upload(name, file) {
  if (track(name).pitched) return say(`${name} plays notes. Choose an instrument from the list`)
  if (picking !== name) await choose(name)
  say(`Adding ${file.name}…`, true)
  try {
    const added = await api('upload?name=' + encodeURIComponent(file.name), file, true)
    say('')
    await hear(name, added.id)
  } catch (error) {
    say(error.message)
  }
}
$('search').onsubmit = e => { e.preventDefault(); list() }
$('file').onchange = () => { if ($('file').files[0]) upload(picking, $('file').files[0]); $('file').value = '' }
$('close').innerHTML = icons.Close
$('close').onclick = $('cancel').onclick = closePicker
$('use').onclick = async () => {
  const {part, id, sound} = trial
  $('use').disabled = true
  // Keep hearing the trial until the song holds the same recording.
  if (await save('sound', {part, sound: id}, `${part} now plays ${short(sound)}`)) closePicker()
  else $('use').disabled = false
}

// Controls

$('back').innerHTML = icons.Back
$('speaker').innerHTML = icons.Speaker
$('back').onclick = () => { $('seq').scrollLeft = 0; seek(0) }
$('play').onclick = () => playing ? stop() : play()
$('in').onclick = () => scale(1.6)
$('out').onclick = () => scale(1 / 1.6)
$('undo').onclick = () => { closePicker(); save('undo', {}, 'The last change is taken back') }
$('bars').onclick = e => seek((e.clientX - $('bars').getBoundingClientRect().left) / bar * song.beats * beatSeconds())
$('volume').value = localStorage.getItem('volume') ?? 1
$('volume').oninput = () => {
  localStorage.setItem('volume', $('volume').value)
  output?.gain.setTargetAtTime($('volume').value ** 2, audio.currentTime, .01)
  $('volume').style.setProperty('--filled', $('volume').value)
}
$('volume').oninput()
let tempoTimer
function tempo(value, delay = 0) {
  value = Math.round(Math.max(10, Math.min(400, value)) * 10) / 10
  clearTimeout(tempoTimer)
  tempoTimer = null
  $('bpm').value = Number.isFinite(value) ? value : song.bpm
  if (Number.isFinite(value) && value !== song.bpm) tempoTimer = setTimeout(async () => {
    const mine = tempoTimer
    if (!await save('tempo', {bpm: value}) || tempoTimer === mine) { tempoTimer = null; $('bpm').value = song.bpm }
  }, delay)
}
const typed = () => parseFloat($('bpm').value.replace(',', '.'))
$('slower').onclick = () => tempo(typed() - 1, 350)
$('faster').onclick = () => tempo(typed() + 1, 350)
$('bpm').onchange = () => tempo(typed())
$('bpm').onfocus = () => $('bpm').select()
// The browser would put its caret into the number and drop that selection.
$('bpm').onmousedown = e => { if (!e.button && document.activeElement !== $('bpm')) { e.preventDefault(); $('bpm').focus() } }
$('bpm').onkeydown = e => {
  const step = {ArrowUp: 1, ArrowDown: -1}[e.key]
  if (step) { e.preventDefault(); tempo(typed() + step * (e.shiftKey ? 10 : 1), 350) }
  else if (e.key === 'Enter') $('bpm').blur()
  else if (e.key === 'Escape') { $('bpm').value = song.bpm; $('bpm').blur() }
}
// After a mouse click the space bar belongs to playback again.
addEventListener('click', e => { if (e.detail) e.target.closest('button,input[type=range]')?.blur() })
addEventListener('keydown', e => {
  if (!song || e.target.matches('input[type=search],#bpm')) return
  if ((e.metaKey || e.ctrlKey) && e.key === 'z' && !e.shiftKey) { e.preventDefault(); if (song.undo) $('undo').click() }
  else if (e.metaKey || e.ctrlKey || e.altKey) return
  else if (e.code === 'Space' && e.target.tagName !== 'BUTTON') { e.preventDefault(); $('play').click() }
  else if (e.key === 'Escape') closePicker()
  else if (e.target.type !== 'range' && /^Arrow(Left|Right)$/.test(e.key)) seek(head + (e.key === 'ArrowLeft' ? -1 : 1) * song.beats * beatSeconds())
})
addEventListener('dragover', e => e.preventDefault())
addEventListener('drop', e => e.preventDefault())
new ResizeObserver(() => { if (song) { scale(); draw() } }).observe($('seq'))
refresh()
setInterval(refresh, 2000)
requestAnimationFrame(frame)
