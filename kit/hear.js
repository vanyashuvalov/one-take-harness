// Load once with store("hear", (await tools.exec_command({cmd:"cat kit/hear.js"})).output).
async (source, start=0, seconds=null, mode="stereo") => {
  const run = async args => {
    const r = await tools.exec_command({cmd:"$([ -x .venv/bin/python ] && echo .venv/bin/python || echo python3) kit/soundbox.py "+args,
                                       yield_time_ms:30000, max_output_tokens:1000000})
    if (r.exit_code !== 0) throw Error(r.output.slice(-400) || "Sound Box timed out")
    return r.output.trim()
  }
  const read = async (m, png=false) => {
    const pattern = png ? /^scope-[0-9a-f]{64}\.png$/ : /^listen-[\w-]+\.wav$/
    if (!pattern.test(m.clip)) throw Error("Invalid attachment name")
    let data = ""
    for (let i=0; i<m.chunks; i++) data += await run("chunk "+m.clip+" "+i)
    if (data.length !== m.encoded_size || !data.startsWith(png?"iVBOR":"UklG") ||
        !/^[a-zA-Z0-9+/]+=*$/.test(data)) throw Error("Incomplete attachment: "+m.clip)
    return (png ? "data:image/png;base64," : "data:audio/wav;base64,")+data
  }
  if (!["stereo","left","right","mid","side","mono"].includes(mode)) throw Error("Unknown channel mode")
  for (const file of Array.isArray(source) ? source : [source]) {
    const quoted = "'" + file.replaceAll("'", "'\\''") + "'"
    const duration = seconds == null ? "" : " --seconds "+Number(seconds)
    const m = JSON.parse(await run("listen --host --start "+Number(start)+duration+" --mode "+mode+" -- "+quoted))
    const sent = []
    try {
      for (const page of m.screens || []) {
        text(page.cards)
        try {
          image(await read(page, true))
          sent.push(page.clip)
        } catch (e) {
          text({scope_unavailable:String(e), plot:page.file})
        }
        for (const solo of page.solos) {
          text({source:solo.id, seconds:solo.seconds, hz:solo.rate, channels:solo.channels})
          audio(await read(solo))
          sent.push(solo.clip)
        }
      }
      text({start:m.start, seconds:m.seconds, channels:m.channels, hz:m.rate, mode:m.mode, notes:m.notes})
      audio(await read(m))
      sent.push(m.clip)
    } finally {
      // Only acknowledge attachments passed to the host. This does not prove perception.
      if (sent.length) await run("submitted "+sent.join(" "))
    }
  }
}
