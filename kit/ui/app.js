// One position for every version and part, so a switch continues at the same bar.
const $ = id => document.getElementById(id)
const icon = (d, solid) => `<svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" ${solid ? 'fill="currentColor"' : 'fill="none" stroke="currentColor" stroke-width="1.7"'}><path d="${d}"/></svg>`
const icons = {
  Play: icon('M5 2L22 12L5 22Z', 1), Pause: icon('M5 3H10V21H5ZM14 3H19V21H14Z', 1), Back: icon('M2 3H5V21H2ZM21 3L6 12L21 21Z', 1),
  Speaker: icon('M3 9v6h4l5 4V5L7 9ZM16 8.5a5 5 0 0 1 0 7M18.5 6a8.5 8.5 0 0 1 0 12'),
  Sun: icon('M17 12a5 5 0 1 1-10 0a5 5 0 1 1 10 0ZM12 1v3m0 16v3M1 12h3m16 0h3M4 4l2.3 2.3m11.4 11.4L20 20M4 20l2.3-2.3M17.7 6.3L20 4'),
  Moon: icon('M10 2.5A9.6 9.6 0 1 0 21.5 14 9 9 0 0 1 10 2.5Z')
}
let song, version, solo = null          // what is on the page and what is heard
let audio, output, source, level        // Web Audio
let playing = false, offset = 0, startedAt = 0, head = 0, last = 0, request = 0
const buffers = new Map(), shapes = new Map()

// Data

async function api(path, data) {
  const reply = await fetch('/api/' + path, data && {method: 'POST', headers: {'X-One-Take': '1'}, body: JSON.stringify(data)})
  const body = await reply.json()
  if (!reply.ok) throw Error(body.error)
  return body
}
let hush
function say(text, stay) {
  clearTimeout(hush)
  $('notice').textContent = text
  $('notice').hidden = !text
  if (text && !stay) hush = setTimeout(() => { $('notice').hidden = true }, 4000)
}
function context() {
  if (audio) return audio
  audio = new AudioContext()
  output = audio.createGain()
  output.gain.value = loudness()
  output.connect(audio.destination)
  return audio
}
function load(v = version, part = solo) {
  const key = v.revision + '/' + (part ?? '')
  const known = buffers.get(key)
  buffers.delete(key)
  const job = known ?? fetch(`/api/audio?revision=${v.revision}` + (part == null ? '' : '&part=' + encodeURIComponent(part))).then(async reply => {
    if (!reply.ok) throw Error((await reply.json()).error)
    return context().decodeAudioData(await reply.arrayBuffer())
  })
  if (!known) job.catch(() => buffers.delete(key))
  buffers.set(key, job)
  // Decoded audio is large. Keep about ten minutes, the latest use last.
  const room = Math.max(3, Math.floor(600 / seconds(v)))
  for (const old of buffers.keys()) if (buffers.size > room && old !== key) buffers.delete(old)
  return job
}
function peaks(v) {
  if (!shapes.has(v.revision)) {
    const job = api('peaks?revision=' + v.revision)
    job.catch(() => shapes.delete(v.revision))
    shapes.set(v.revision, job)
  }
  return shapes.get(v.revision)
}

// Playback

const seconds = v => (v.bars + 1) * v.bar_seconds
const clamp = at => Math.max(0, Math.min(at, seconds(version) - .02))
function heard() {
  // The clock of the speakers, not of the buffer that is being filled.
  const stamp = audio.getOutputTimestamp?.()
  const now = stamp?.performanceTime ? stamp.contextTime + (performance.now() - stamp.performanceTime) / 1000 : audio.currentTime
  return offset + Math.max(0, now - startedAt)
}
function silence() {
  if (!source) return
  source.onended = null
  level.gain.setTargetAtTime(0, audio.currentTime, .005)
  source.stop(audio.currentTime + .04)
  source = null
}
function sound(buffer, at) {
  silence()
  source = audio.createBufferSource()
  level = audio.createGain()
  source.buffer = buffer
  level.gain.setValueAtTime(0, audio.currentTime)
  level.gain.linearRampToValueAtTime(1, audio.currentTime + .008)
  source.connect(level).connect(output)
  source.onended = () => { source = null; playing = false; offset = head = 0; paint() }
  offset = at
  startedAt = audio.currentTime
  source.start(0, at)
  playing = true
}
/** Play what is selected, from a new place or from where it is. */
async function play(at) {
  const mine = ++request
  context().resume()  // Safari accepts this only inside the click.
  if (at != null) head = at
  $('play').setAttribute('aria-busy', true)
  try {
    const buffer = await load()
    if (mine !== request) return
    // The old version kept sounding while the new one was loading.
    const from = at ?? head
    sound(buffer, head = clamp(from))
  } catch (error) {
    if (mine !== request) return
    pause()
    say(error.message)
  }
  $('play').removeAttribute('aria-busy')
  paint()
}
function pause() {
  request++
  playing = false
  silence()
  offset = head
  $('play').removeAttribute('aria-busy')
  paint()
}
function seek(at) {
  head = offset = clamp(at)
  playing ? play(head) : place()
}
function select(v, part = solo) {
  if (v.bar_seconds !== version.bar_seconds) head = offset = head / version.bar_seconds * v.bar_seconds  // Same bar at another tempo
  const other = v !== version
  version = v
  solo = v.parts.some(p => p.name === part) ? part : null
  head = clamp(head)
  if (other) parts()
  if (playing) play()
  paint()
}

// Drawing

const resize = new ResizeObserver(entries => entries.forEach(e => draw(e.target)))
function draw(box) {
  const {width, height} = box.getBoundingClientRect(), levels = box.levels ?? [0]
  const count = Math.floor(width / 4)
  if (!count) return
  let d = ''
  for (let i = 0; i < count; i++) {
    const a = Math.floor(i * levels.length / count), b = Math.max(a + 1, Math.floor((i + 1) * levels.length / count))
    const half = Math.max(1, Math.max(...levels.slice(a, b)) * height / 2)
    d += `M${4 * i + 1} ${height / 2 - half}v${2 * half}`
  }
  for (const path of box.querySelectorAll('path')) path.setAttribute('d', d)
}
function wave(levels, press) {
  const box = make('div', 'wave')
  box.innerHTML = '<svg aria-hidden="true"><path/></svg><svg class="played" aria-hidden="true"><path/></svg><i></i>'
  levels.then(x => { box.levels = x; draw(box) }, error => say(error.message))
  resize.observe(box)
  const share = e => {
    const {left, width} = box.getBoundingClientRect()
    return Math.max(0, Math.min(1, (e.clientX - left) / width))
  }
  box.onclick = e => press(share(e))
  return box
}
function make(tag, className, text) {
  const node = document.createElement(tag)
  if (className) node.className = className
  if (text != null) node.textContent = text
  return node
}
const clock = t => Math.floor(t / 60) + ':' + String(Math.floor(t % 60)).padStart(2, '0')
const put = (node, text) => { if (node.textContent !== text) node.textContent = text }
const letter = v => song.versions.length > 1 ? 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'[song.versions.indexOf(v)] ?? '' : ''
/** Everything that moves with time. */
function place() {
  const length = seconds(version)
  document.body.style.setProperty('--at', head / length)
  if (!$('seek').matches(':active')) $('seek').value = head / length
  put($('now'), clock(head))
  put($('place'), 'bar ' + Math.min(version.bars - 1, Math.floor(head / version.bar_seconds + 1e-6)) + (solo == null ? '' : ', only ' + solo))
}
function frame(time) {
  if (playing && source) {
    // Follow the speakers softly. Their clock advances in blocks and would shake the line.
    const real = heard()
    head += Math.min(.1, (time - last) / 1000)
    head = Math.abs(real - head) > .12 ? real : head + (real - head) * .04
    head = Math.min(head, seconds(version))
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
  put($('letter'), letter(version))
  put($('name'), version.label)
  put($('end'), clock(seconds(version)))
  $('all').hidden = solo == null
  for (const card of $('versions').children) {
    const on = card.version === version
    card.classList.toggle('on', on)
    const button = card.querySelector('.listen')
    button.innerHTML = on && playing ? icons.Pause : icons.Play
    button.ariaLabel = (on && playing ? 'Pause ' : 'Play ') + card.version.label
  }
  for (const row of $('parts').children) {
    row.classList.toggle('off', solo != null && row.dataset.name !== solo)
    row.querySelector('.solo').setAttribute('aria-pressed', row.dataset.name === solo)
  }
  place()
}
function card(v) {
  const box = make('article', 'version')
  box.version = v
  const listen = make('button', 'icon listen')
  listen.onclick = () => {
    if (v === version) return playing ? pause() : play()
    select(v)
    if (!playing) play()
  }
  const name = make('button', 'name', v.label)
  name.onclick = () => select(v)
  if (v.differs.length) name.append(make('small', '', 'Different ' + v.differs.join(', ')))
  const top = make('div', 'top')
  if (letter(v)) top.append(make('b', 'title', letter(v)))
  top.append(listen, name)
  if (song.versions.length > 1) {
    const use = make('button', 'button', v.used ? 'In the song' : 'Use this')
    use.disabled = v.used
    use.onclick = () => act(use, 'choose', {name: v.name}, `${letter(v)} is now in the song`)
    top.append(use)
  }
  box.append(top, wave(peaks(v).then(x => x.mix), share => {
    if (v !== version) select(v)
    play(share * seconds(v))
  }))
  return box
}
function parts() {
  const v = version
  $('parts').replaceChildren(...v.parts.map(part => {
    const row = make('div', 'part')
    row.dataset.name = part.name
    const name = make('div', 'name', part.name)
    name.append(make('small', '', part.mute ? 'muted' : part.sound))
    const alone = make('button', 'tab solo', 'Solo')
    alone.onclick = () => {
      select(v, solo === part.name ? null : part.name)
      if (!playing && solo != null) play()
    }
    const kept = song.kept[part.name], keep = make('button', 'tab keep', kept ? 'Kept' : 'Keep')
    keep.setAttribute('aria-pressed', !!kept)
    keep.disabled = !v.used
    keep.title = v.used ? '' : 'Use this version first'
    keep.onclick = () => act(keep, 'keep', {part: part.name, on: !kept}, kept ? `The agent may change ${part.name} again` : `The agent will not change ${part.name}`)
    const levels = peaks(v).then(x => {
      const top = Math.max(...x.parts[part.name], .001)
      return x.parts[part.name].map(y => y / top)
    })
    row.append(name, wave(levels, share => play(share * seconds(v))), alone, keep)
    return row
  }))
}
async function act(button, action, data, done) {
  button.disabled = true
  button.setAttribute('aria-busy', true)
  try {
    show(await api(action, {...data, revision: song.revision}))
    say(done)
  } catch (error) {
    say(error.message)
    refresh()
  }
  button.disabled = action === 'undo' ? !song.undo : false
  button.removeAttribute('aria-busy')
}
function show(next) {
  if (JSON.stringify(song) === JSON.stringify(next)) return
  const first = !song, before = version
  song = next
  // Stay on the version that was heard, or on the song if it is gone.
  version = (before && song.versions.find(v => v.name === before.name)) ?? song.versions.find(v => v.used)
  if (!version.parts.some(p => p.name === solo)) solo = null
  document.title = song.title + ' · One Take'
  $('title').textContent = song.title
  $('facts').textContent = [`${song.bpm} BPM`, song.key].filter(Boolean).join(' · ')
  $('undo').disabled = !song.undo
  $('versions').replaceChildren(...song.versions.map(card))
  parts()
  head = clamp(head)
  if (playing && before.revision !== version.revision) play()
  paint()
  if (first || !playing) load().catch(error => say(error.message))
}
let failed = false
async function refresh() {
  try {
    const next = await api('song'), changed = song && next.revision !== song.revision
    show(next)
    if (changed) say('The agent saved a change')
    else if (failed) say('')
    failed = false
  } catch (error) {
    failed = true
    say(error instanceof TypeError ? 'The player has stopped. Ask the agent for a new link.' : error.message, true)
  }
}

// Controls

$('back').innerHTML = icons.Back
$('speaker').innerHTML = icons.Speaker
$('back').onclick = () => seek(0)
$('all').onclick = () => select(version, null)
$('play').onclick = () => playing ? pause() : play()
$('seek').oninput = () => { if (song) seek($('seek').value * seconds(version)) }
$('undo').onclick = () => act($('undo'), 'undo', {}, 'The last change is taken back')
const loudness = () => $('volume').value ** 2
$('volume').value = localStorage.getItem('volume') ?? 1
$('volume').oninput = () => {
  localStorage.setItem('volume', $('volume').value)
  output?.gain.setTargetAtTime(loudness(), audio.currentTime, .01)
  $('volume').style.setProperty('--filled', $('volume').value)
}
$('volume').oninput()
function theme(name) {
  document.documentElement.dataset.theme = name
  $('theme').innerHTML = name === 'dark' ? icons.Sun : icons.Moon
  localStorage.setItem('theme', name)
}
$('theme').onclick = () => theme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark')
theme(localStorage.getItem('theme') || 'dark')
// After a mouse click the space bar belongs to playback again.
addEventListener('click', e => { if (e.detail) e.target.closest('button,input')?.blur() })
addEventListener('keydown', e => {
  if (!song || e.metaKey || e.ctrlKey || e.altKey || e.target.tagName === 'INPUT') return
  const move = {ArrowLeft: -5, ArrowRight: 5}[e.key], pick = song.versions['abcdefgh'.indexOf(e.key.toLowerCase())] ?? song.versions[e.key - 1]
  if (e.code === 'Space' && e.target.tagName !== 'BUTTON') { e.preventDefault(); playing ? pause() : play() }
  else if (move) seek(head + move)
  else if (pick && song.versions.length > 1 && e.key.length === 1) select(pick)
})
refresh()
setInterval(refresh, 2000)
requestAnimationFrame(frame)
