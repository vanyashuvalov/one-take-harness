// Send the markdown and actual image blocks together. Never expose base64 as model text.
async (...args) => {
  const shell = value => "'" + String(value).replaceAll("'", "'\\''") + "'"
  async function run(cmd) {
    let p = await tools.exec_command({cmd, max_output_tokens:1000000, yield_time_ms:30000})
    let out = p.output
    while (p.session_id) {
      p = await tools.write_stdin({session_id:p.session_id,chars:"",yield_time_ms:30000,max_output_tokens:1000000})
      out += p.output
    }
    if (p.exit_code !== 0) throw Error(out.slice(-400))
    return out.trim()
  }
  const command = '$([ -x .venv/bin/python ] && echo .venv/bin/python || echo python3) kit/refs.py review --json '
  const raw = await run(command + args.map(shell).join(' '))
  const r = JSON.parse(raw.split('\n').at(-1))
  if (!/^[.]study\/review-[0-9a-f]{12}\/RESEARCH[.]md$/.test(r.report)) throw Error('Unexpected review path')
  const dir = r.report.slice(0,-11)
  text(r.report+'\n'+r.header)
  for (const c of r.chapters) {
    text(c.text)
    for (const name of c.images) {
      if (!/^\d+-(track|spectrum|frames)[.]png$/.test(name)) throw Error('Unexpected chart name')
      try {
        const data = (await run('base64 < '+shell(dir+name))).replace(/\s/g,'')
        image('data:image/png;base64,'+data)
      } catch {
        text('Image not attached. Open '+dir+name+' with your image tool.')
      }
    }
  }
}
