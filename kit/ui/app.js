// One clock for every take: switching between versions keeps the position and the loop.
const $ = id => document.getElementById(id)
const icon = (d, solid) => `<svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" ${solid ? 'fill="currentColor"' : 'fill="none" stroke="currentColor" stroke-width="1.7"'}><path d="${d}"/></svg>`
const icons = {
  Play: icon('M5 2L22 12L5 22Z', 1), Pause: icon('M5 3H10V21H5ZM14 3H19V21H14Z', 1), Back: icon('M2 3H5V21H2ZM21 3L6 12L21 21Z', 1),
  Loop: icon('M3 11V9a3 3 0 0 1 3-3h14l-4-4m4 4-4 4M21 13v2a3 3 0 0 1-3 3H4l4 4m-4-4 4-4'),
  Heart: icon('M12 21 3.8 12.8A5.6 5.6 0 0 1 11.7 4.9L12 5.2l.3-.3a5.6 5.6 0 0 1 7.9 7.9Z'),
  Sun: icon('M17 12a5 5 0 1 1-10 0a5 5 0 1 1 10 0ZM12 1v3m0 16v3M1 12h3m16 0h3M4 4l2.3 2.3m11.4 11.4L20 20M4 20l2.3-2.3M17.7 6.3L20 4'),
  Moon: icon('M10 2.5A9.6 9.6 0 1 0 21.5 14 9 9 0 0 1 10 2.5Z')
}
let song, audio, source, gain, current = 'song'
let playing = false, startedAt = 0, offset = 0, loop = null, looping = false, request = 0
const buffers = new Map()  // take → Promise of an AudioBuffer
const ready = new Map()

// Data

async function api(path, data) {
  const reply = await fetch('/api/' + path, data && {method: 'POST', headers: {'X-One-Take': '1'}, body: JSON.stringify(data)})
  const body = await reply.json()
  if (!reply.ok) throw Error(body.error)
  return body
}
function say(text) {
  $('notice').hidden = !text
  $('notice').textContent = text || ''
}
// Older revisions never change, the song itself does.
const id = take => take === 'song' || take.startsWith('part:') ? take + '@' + song.revision : take
function load(take) {
  const key = id(take)
  if (!buffers.has(key)) {
    audio ??= new AudioContext()
    const job = fetch(`/api/audio?take=${encodeURIComponent(take)}&revision=${song.revision}`).then(async reply => {
      if (!reply.ok) throw Error((await reply.json()).error)
      const buffer = await audio.decodeAudioData(await reply.arrayBuffer())
      ready.set(key, buffer)
      return buffer
    })
    job.catch(() => buffers.delete(key))
    buffers.set(key, job)
  }
  return buffers.get(key)
}
const bufferOf = take => ready.get(id(take))

// Playback

const barSeconds = () => song.beats * 60 / song.bpm
function position() {
  if (!playing) return offset
  const at = offset + audio.currentTime - startedAt
  if (looping && loop && at >= loop[1]) return loop[0] + (at - loop[0]) % (loop[1] - loop[0])
  return at
}
function silence() {
  if (!source) return
  const [old, level] = [source, gain]
  level.gain.setTargetAtTime(0, audio.currentTime, .004)
  old.onended = null
  old.stop(audio.currentTime + .03)
  source = null
}
function sound(at) {
  const buffer = bufferOf(current)
  silence()
  at = Math.max(0, Math.min(at, buffer.duration - .01))
  source = audio.createBufferSource()
  gain = audio.createGain()
  source.buffer = buffer
  if (looping && loop) {
    source.loop = true
    ;[source.loopStart, source.loopEnd] = loop
    if (at >= loop[1] || at < loop[0]) at = loop[0]
  }
  gain.gain.setValueAtTime(0, audio.currentTime)
  gain.gain.linearRampToValueAtTime(1, audio.currentTime + .006)
  source.connect(gain).connect(audio.destination)
  source.onended = () => { playing = false; offset = 0; paint() }
  source.start(0, at)
  offset = at
  startedAt = audio.currentTime
  playing = true
}
async function play(take = current, at) {
  const mine = ++request
  $('play').setAttribute('aria-busy', true)
  try {
    const buffer = await load(take)
    await audio.resume()
    if (mine !== request) return
    const from = at ?? position()
    current = take
    sound(from >= buffer.duration ? 0 : from)
    say('')
  } catch (error) {
    say(error.message)
  }
  if (mine === request) $('play').removeAttribute('aria-busy')
  paint()
}
function pause() {
  request++
  offset = position()
  playing = false
  silence()
  paint()
}
const toggle = (take = current) => playing && take === current ? pause() : play(take)
function seek(at) {
  offset = at
  if (playing) sound(at)
  paint()
}
function setLoop(range, on = !!range) {
  const at = position()
  loop = range
  looping = on && !!range
  if (playing) sound(at)
  paint()
}

// Drawing

const resize = new ResizeObserver(entries => entries.forEach(e => draw(e.target)))
function draw(svg) {
  const {width, height} = svg.getBoundingClientRect(), buffer = ready.get(svg.dataset.key)
  if (!width || !height || !buffer) return
  const left = buffer.getChannelData(0), right = buffer.getChannelData(buffer.numberOfChannels - 1)
  const count = Math.floor(width / 4), size = left.length / count, levels = []
  for (let i = 0; i < count; i++) {
    let top = 0
    const to = Math.floor((i + 1) * size), step = Math.max(1, Math.floor(size / 400))
    for (let j = Math.floor(i * size); j < to; j += step) top = Math.max(top, Math.abs(left[j]), Math.abs(right[j]))
    levels.push(top)
  }
  // Shapes compare within one picture. Levels of versions stay audible, never normalized.
  const peak = Math.max(...levels, .02)
  svg.firstElementChild.setAttribute('d', levels.map((v, i) => {
    const half = Math.max(.5, v / peak * (height / 2 - 1))
    return `M${4 * i + 2} ${height / 2 - half}v${2 * half}`
  }).join(''))
}
function wave(svg, take) {
  if (svg.dataset.key === id(take) && ready.has(id(take))) return
  svg.dataset.key = id(take)
  resize.observe(svg)
  load(take).then(() => draw(svg), error => say(error.message))
}
const clock = t => Math.floor(t / 60) + ':' + String(Math.floor(t % 60)).padStart(2, '0')
const barsText = ([a, b]) => {
  const first = Math.round(a / barSeconds()), last = Math.round(b / barSeconds()) - 1
  return first === last ? `bar ${first}` : `bars ${first}–${last}`
}
const nameOf = take => take.startsWith('part:') ? take.slice(5) : song.takes.find(t => t.id === take)?.label ?? 'Song now'
function paint() {
  if (!song) return
  const length = song.bars * barSeconds(), at = position(), share = Math.min(100, at / length * 100)
  $('play').innerHTML = playing ? icons.Pause : icons.Play
  $('play').ariaLabel = playing ? 'Pause' : 'Play'
  $('play').disabled = false
  $('loop').setAttribute('aria-pressed', looping)
  $('stage').style.setProperty('--progress', share + '%')
  $('playhead').hidden = !at
  $('playhead').style.left = share + '%'
  $('region').hidden = !loop
  if (loop) {
    $('region').style.left = loop[0] / length * 100 + '%'
    $('region').style.width = (loop[1] - loop[0]) / length * 100 + '%'
    $('region').style.opacity = looping ? 1 : .4
  }
  wave($('stage').firstElementChild, current)
  $('now-name').textContent = nameOf(current)
  $('playing').textContent = nameOf(current)
  $('position').textContent = `bar ${Math.floor(at / barSeconds() + 1e-6)}` + (looping ? `, looping ${barsText(loop)}` : '')
  $('loop-text').textContent = loop ? (looping ? 'Looping ' : 'Loop off, ') + barsText(loop) : 'Drag across bars to loop them'
  $('clock').textContent = clock(at) + ' / ' + clock(length)
  for (const row of document.querySelectorAll('[data-take]')) {
    const on = row.dataset.take === current
    row.classList.toggle('on', on)
    const button = row.querySelector('.listen')
    button.innerHTML = on && playing ? icons.Pause : icons.Play
    button.ariaLabel = (on && playing ? 'Pause ' : 'Play ') + nameOf(row.dataset.take)
  }
}
function frame() {
  if (playing) paint()
  requestAnimationFrame(frame)
}
function make(tag, className, text) {
  const node = document.createElement(tag)
  if (className) node.className = className
  if (text != null) node.textContent = text
  return node
}
function strip(take) {
  const box = make('div', 'strip')
  box.innerHTML = '<svg class="wave" aria-hidden="true"><path stroke="currentColor"/></svg>'
  wave(box.firstChild, take)
  return box
}
function listen(take) {
  const button = make('button', 'icon listen')
  button.onclick = () => toggle(take)
  return button
}
async function act(button, action, data) {
  button.disabled = true
  button.setAttribute('aria-busy', true)
  try {
    show(await api(action, {...data, revision: song.revision}))
    say('')
  } catch (error) {
    say(error.message)
    refresh()
  }
  button.disabled = false
  button.removeAttribute('aria-busy')
}
function show(next) {
  const changed = !song || song.revision !== next.revision
  const same = JSON.stringify(song) === JSON.stringify(next)
  if (same) return
  const resume = changed && playing, at = song ? position() : 0
  song = next
  // A chosen variant becomes the song. An older version may have left the list.
  const known = [...song.takes.map(t => t.id), ...song.parts.map(p => 'part:' + p.name)]
  if (!known.includes(current)) current = 'song'
  if (changed) for (const key of [...buffers.keys()]) if (key.includes('@') && key !== id(key.split('@')[0])) { buffers.delete(key); ready.delete(key) }
  document.title = song.title + ' · One Take'
  $('song-title').textContent = song.title
  $('facts').textContent = [`${song.bpm} BPM`, song.key, `${song.bars} bars`, `revision ${song.revision}`].filter(Boolean).join(' · ')
  $('undo').disabled = !song.undo
  const every = [1, 2, 4, 8, 16, 32].find(n => song.bars / n <= 16) ?? 64
  $('ruler').replaceChildren(...Array.from({length: Math.ceil(song.bars / every)}, (_, i) => {
    const mark = make('span', '', i * every)
    mark.style.left = i * every / song.bars * 100 + '%'
    return mark
  }))
  $('compare').hidden = song.takes.length < 2
  $('takes').replaceChildren(...(song.takes.length < 2 ? [] : song.takes).map((take, i) => {
    const row = make('div', 'take')
    row.dataset.take = take.id
    const name = make('div', 'name', take.label)
    const parts = take.change.split('; ').map(x => x.split(':')[0]).filter(Boolean)
    if (parts.length) name.append(make('small', '', 'Changes ' + parts.join(', ')))
    const lines = strip(take.id)
    lines.onclick = e => {
      const box = lines.getBoundingClientRect()
      play(take.id, (e.clientX - box.left) / box.width * song.bars * barSeconds())
    }
    const use = take.id === 'song' ? make('span', 'used', 'In the song') : make('button', 'button', 'Use this')
    if (take.id !== 'song') use.onclick = () => act(use, 'choose', {name: take.name})
    const head = make('b', '', 'ABCDEFGH'[i])
    row.append(head, name, listen(take.id), lines, use)
    use.style.gridColumn = '1 / -1'
    use.style.justifySelf = 'start'
    return row
  }))
  $('parts').replaceChildren(...song.parts.map(part => {
    const row = make('div', 'part' + (part.mute ? ' muted' : ''))
    row.dataset.take = 'part:' + part.name
    const like = make('button', 'icon like')
    like.innerHTML = icons.Heart
    like.setAttribute('aria-pressed', !!part.kept)
    like.ariaLabel = (part.kept ? 'Allow changes to ' : 'Keep ') + part.name
    like.title = part.kept ? `Kept: ${part.kept.what.join(', ')}. The agent cannot change it` : 'Keep this part as it is'
    like.onclick = () => act(like, 'keep', {part: part.name, on: !part.kept})
    row.append(listen(row.dataset.take), make('strong', '', part.name),
      make('span', 'sound hint', part.mute ? 'muted' : part.sound), strip(row.dataset.take), like)
    return row
  }))
  $('history').replaceChildren(...song.log.map(([n, by, text]) => {
    const row = make('li')
    row.append(make('span', '', n), make('span', '', by), make('div', '', text))
    return row
  }))
  if (loop && loop[1] > song.bars * barSeconds() + .01) [loop, looping] = [null, false]
  if (resume) play(current, at)
  paint()
}
let failed = false
async function refresh() {
  try {
    show(await api('song'))
    if (failed) say('')
    failed = false
  } catch (error) {
    failed = true
    say(error instanceof TypeError ? 'The player has stopped. Ask the agent for a new link.' : error.message)
  }
}

// Controls

const stage = $('stage')
let from = null
const barAt = e => {
  const box = stage.getBoundingClientRect()
  return Math.max(0, Math.min(song.bars - 1e-6, (e.clientX - box.left) / box.width * song.bars))
}
stage.onpointerdown = e => {
  if (!song || e.button) return
  from = {bar: barAt(e), x: e.clientX, drag: false}
  stage.setPointerCapture(e.pointerId)
}
stage.onpointermove = e => {
  if (!from || !(from.drag ||= Math.abs(e.clientX - from.x) > 6)) return
  const ends = [from.bar, barAt(e)].map(Math.floor).sort((a, b) => a - b)
  loop = [ends[0] * barSeconds(), (ends[1] + 1) * barSeconds()]
  looping = false
  paint()
}
stage.onpointerup = e => {
  if (!from) return
  if (from.drag) {
    setLoop(loop)
    if (!playing) offset = loop[0]
  } else {
    if (loop && looping) looping = false
    seek(barAt(e) * barSeconds())
  }
  from = null
  paint()
}
stage.onpointercancel = () => { from = null }
$('back').innerHTML = icons.Back
$('loop').innerHTML = icons.Loop
$('back').onclick = () => seek(looping && loop ? loop[0] : 0)
$('play').onclick = () => toggle()
$('loop').onclick = () => {
  if (loop) return setLoop(loop, !looping)
  const bar = Math.floor(position() / barSeconds() + 1e-6)
  setLoop([bar * barSeconds(), Math.min(song.bars, bar + 4) * barSeconds()])
}
$('undo').onclick = () => act($('undo'), 'undo', {})
function theme(name) {
  document.documentElement.dataset.theme = name
  $('theme').innerHTML = name === 'dark' ? icons.Sun : icons.Moon
  localStorage.setItem('theme', name)
}
$('theme').onclick = () => theme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark')
theme(localStorage.getItem('theme') || 'dark')
addEventListener('keydown', e => {
  if (!song || e.metaKey || e.ctrlKey || e.altKey) return
  if (e.code === 'Space' && e.target.tagName !== 'BUTTON') { e.preventDefault(); toggle() }
  else if (e.key === 'l') $('loop').click()
  else if (song.takes.length > 1 && song.takes[e.key - 1]) play(song.takes[e.key - 1].id)
})
refresh()
setInterval(refresh, 2000)
frame()
