// Study one passage. A prepared file is not a receipt for playback.
async (source, start=0, tutorial=false, seconds=60) => {
  const shell = s => "'" + String(s).replaceAll("'", "'\\''") + "'"
  async function run(cmd) {
    let p = await tools.exec_command({cmd,max_output_tokens:1000000,yield_time_ms:30000})
    let out = p.output
    while (p.session_id) {
      p = await tools.write_stdin({session_id:p.session_id,chars:"",yield_time_ms:30000,max_output_tokens:1000000})
      out += p.output
    }
    if (p.exit_code !== 0) throw Error(out.slice(-500))
    return out.trim()
  }
  const result = await run('$([ -x .venv/bin/python ] && echo .venv/bin/python || echo python3) kit/reference/study.py --json --start '+Number(start)+' --seconds '+Number(seconds)+(tutorial?' --tutorial':'')+' -- '+shell(source))
  const r = JSON.parse(result.split('\n').pop())
  const read = async item => (await run('base64 < '+shell(r.folder+'/'+item.file))).replace(/\s/g,'')
  // Writers sometimes request several sources concurrently. Read before emitting so
  // another passage cannot slip between an interval label and its sound or image.
  const clips = []
  for (const part of r.audio) {
    const clip = {part, sound:await read(part), frames:[]}
    for (const frame of r.frames.filter(f => f.at>=part.start && f.at<part.start+part.seconds))
      clip.frames.push({at:frame.at, data:await read(frame)})
    clips.push(clip)
  }
  let map
  if (r.overview?.folder) {
    const file = r.overview.folder+'/map.png'
    map = (await run('base64 < '+shell(file))).replace(/\s/g,'')
  }
  if (r.overview) text({source:r.source,recording:r.overview,
    guide:"Available recording, seconds from zero. Estimated stems can bleed. Pulse candidates are possible periodicities. MIDI is approximate, 1 tick/ms. Rises mark band attacks, not instrument labels. Only the excerpts below carry audio."})
  if (map) image('data:image/png;base64,'+map)
  text({source:r.source,folder:r.folder,start:r.start,actual_seconds:r.seconds,requested:r.requested,
        pulse_candidates:r.pulse_candidates,guide:"Stereo map by source second. RMS dBFS, side %, band % split at 120/500/2000/6000 Hz, peak classes (not chords). Audio excerpts are mono.",timeline:r.timeline})
  if (r.notes.length) text(r.heard+'\n'+r.notes.join('\n'))
  for (const {part,sound,frames} of clips) {
    text({source:r.source,start:part.start,seconds:part.seconds})
    audio('data:audio/wav;base64,'+sound)
    for (const frame of frames) {
      text({source:r.source,frame_at:frame.at})
      image('data:image/jpeg;base64,'+frame.data)
    }
  }
  if (tutorial && !r.frames.length) text('No frames received. Check the source or select a different passage.')
}
