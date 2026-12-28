import { StrictMode, useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import { Highlights } from './Highlights'

type Metadata = { duration: number; width: number; height: number; title?: string; thumbnail?: string; channel?: string }
type Video = { id: string; original_name: string; status: string; stage: string; progress: number; error: string | null; metadata: Metadata }
type Segment = { start: number; end: number; text: string; speaker?: string; words: { start: number; end: number; text: string }[] }
type Transcript = { language: string; segments: Segment[] }
type Clip = { id: string; start_time: number; end_time: number; download_url: string; subtitles_url: string }
type Edit = { aspect: 'landscape' | 'portrait'; framing: 'smart' | 'fit' | 'center'; subtitles: boolean; active_word: boolean; caption_style: 'vivid' | 'classic'; pov_text: string; font_size: number; text_color: string; highlight_color: string; subtitle_position: 'bottom' | 'top'; remove_silence: boolean; subtitle_language: string }
const initialEdit: Edit = { aspect: 'portrait', framing: 'smart', subtitles: true, active_word: true, caption_style: 'vivid', pov_text: '', font_size: 64, text_color: '#FFFFFF', highlight_color: '#FACC15', subtitle_position: 'bottom', remove_silence: false, subtitle_language: '' }
export async function api<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(path, body === undefined ? undefined : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  const data = await response.json()
  if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : 'Check the supplied values and try again.')
  return data
}
const time = (seconds: number) => `${Math.floor(seconds / 60)}:${Math.floor(seconds % 60).toString().padStart(2, '0')}`
const contrastColor = (hex: string) => [.2126, .7152, .0722].reduce((sum, weight, i) => sum + weight * parseInt(hex.slice(1 + i * 2, 3 + i * 2), 16), 0) > 150 ? '#111827' : '#FFFFFF'

function App() {
  const [url, setUrl] = useState('')
  const [authorized, setAuthorized] = useState(false)
  const [permitted, setPermitted] = useState(false)
  const [video, setVideo] = useState<Video | null>(null)
  const [history, setHistory] = useState<Video[]>([])
  const [metadata, setMetadata] = useState<Metadata | null>(null)
  const [transcript, setTranscript] = useState<Transcript | null>(null)
  const [clips, setClips] = useState<Clip[]>([])
  const [start, setStart] = useState(0)
  const [end, setEnd] = useState(10)
  const [edit, setEdit] = useState<Edit>(initialEdit)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [playingRange, setPlayingRange] = useState(false)
  const [playbackTime, setPlaybackTime] = useState(0)
  const [autoGenerate, setAutoGenerate] = useState(true)
  const [liveCapture, setLiveCapture] = useState(false)
  const [captureSeconds, setCaptureSeconds] = useState(120)
  const [workflow, setWorkflow] = useState<{ status: string; stage: string; error?: string } | null>(null)
  const [templates, setTemplates] = useState<{ name: string; options: Edit }[]>([])
  const [templateName, setTemplateName] = useState('')
  const [scenes, setScenes] = useState<number[]>([])
  const player = useRef<HTMLVideoElement>(null)
  const selectedId = useRef('')
  const pending = !!video && ['queued', 'processing'].includes(video.status)
  const duration = video?.metadata.duration || 0

  function selectVideo(next: Video) {
    selectedId.current = next.id
    setPlaybackTime(0)
    setVideo(next); setTranscript(null); setClips([]); setStart(0); setEnd(Math.min(30, next.metadata.duration || 30)); setWorkflow(null); setScenes([])
  }
  useEffect(() => {
    api<Video[]>('/api/videos').then(setHistory).catch(err => setError(String(err)))
    api<{ name: string; options: Edit }[]>('/api/templates').then(setTemplates).catch(() => {})
  }, [])
  useEffect(() => {
    if (!video) return
    let stopped = false
    let timer: number
    const id = video.id
    async function poll() {
      try {
        const [next, exports, job] = await Promise.all([
          api<Video>(`/api/videos/${id}`), api<Clip[]>(`/api/videos/${id}/clips`),
          api<{ status: string; stage: string; error?: string }>(`/api/videos/${id}/workflow`),
        ])
        if (stopped) return
        setVideo(next); setClips(exports); setWorkflow(job)
        setHistory(previous => [next, ...previous.filter(item => item.id !== id)])
      } catch (err) { if (!stopped) setError(String(err)) }
      if (!stopped) timer = window.setTimeout(poll, 2000)
    }
    void poll()
    return () => { stopped = true; window.clearTimeout(timer) }
  }, [video?.id])
  useEffect(() => {
    if (video?.status !== 'ready') return
    let stopped = false
    api<Transcript>(`/api/videos/${video.id}/transcript`).then(next => { if (!stopped) setTranscript(next) }).catch(err => { if (!stopped) setError(String(err)) })
    return () => { stopped = true }
  }, [video?.id, video?.status])
  async function perform(label: string, action: () => Promise<void>) {
    setBusy(label); setError('')
    try { await action() } catch (err) { setError(String(err)) } finally { setBusy('') }
  }
  const request = { url, authorized, download_permitted: permitted, automatic: autoGenerate }
  async function ingest(event: FormEvent) {
    event.preventDefault()
    await perform('Importing', async () => {
      if (liveCapture) {
        selectVideo(await api<Video>('/api/streams', { ...request, capture_seconds: captureSeconds }))
        return
      }
      const urls = url.split('\n').map(value => value.trim()).filter(Boolean)
      if (urls.length > 1) {
        const batch = await api<Video[]>('/api/batch', { urls, authorized, download_permitted: permitted, automatic: autoGenerate })
        setHistory(previous => [...batch, ...previous.filter(v => !batch.some(b => b.id === v.id))]); selectVideo(batch[0])
      } else selectVideo(await api<Video>('/api/videos', request))
    })
  }
  function selectRange(left: number, right: number, pov = '') {
    setStart(left); setEnd(right); setEdit(previous => ({ ...previous, pov_text: pov })); setPlayingRange(false)
    if (player.current) player.current.currentTime = left
  }
  async function exportClip() {
    if (!video) return
    const id = video.id
    await perform('Rendering MP4', async () => {
      await api(`/api/videos/${id}/clips`, { start_time: start, end_time: end, ...edit })
      const exports = await api<Clip[]>(`/api/videos/${id}/clips`)
      if (selectedId.current === id) setClips(exports)
    })
  }
  function setOption<K extends keyof Edit>(key: K, value: Edit[K]) { setEdit(previous => ({ ...previous, [key]: value })) }

  return <main className="mx-auto max-w-7xl px-5 py-8 space-y-8">
    <header className="flex flex-wrap justify-between gap-4 border-b border-slate-800 pb-7">
      <div><p className="text-sky-400 font-semibold tracking-widest uppercase text-xs">ClipAgent / Studio</p><h1 className="text-4xl font-bold mt-2 tracking-tight">Long conversations. Short stories.</h1><p className="text-slate-400 mt-3">Find the moments worth sharing. Shape them into your next clip.</p></div>
      <span className="self-start text-xs rounded-full border border-slate-700 px-3 py-2 text-slate-400">Local workspace · MP4 / 1080p</span>
    </header>
    <div className="grid lg:grid-cols-[320px_1fr] gap-8">
      <aside className="space-y-6">
        <form onSubmit={ingest} className="panel space-y-4">
          <h2 className="text-lg font-semibold">Import from YouTube</h2>
          <label htmlFor="url" className="block text-sm text-slate-300">Video URL <span className="text-slate-500">· one per line for a batch</span></label>
          <textarea id="url" required rows={3} value={url} placeholder="https://www.youtube.com/watch?v=…" onChange={e => { setUrl(e.target.value); setMetadata(null) }} />
          <label className="check"><input type="checkbox" checked={authorized} onChange={e => setAuthorized(e.target.checked)} />I own or have permission to process this content.</label>
          <label className="check"><input type="checkbox" checked={permitted} onChange={e => setPermitted(e.target.checked)} />The platform permits downloading this recording.</label>
          <label className="check"><input type="checkbox" checked={autoGenerate} onChange={e => setAutoGenerate(e.target.checked)} />Automatically find and render highlights</label>
          <label className="check"><input type="checkbox" checked={liveCapture} onChange={e => setLiveCapture(e.target.checked)} />Capture a currently live stream</label>
          {liveCapture && <label className="block">Capture length (30–300 seconds)<input type="number" min={30} max={300} value={captureSeconds} onChange={e => setCaptureSeconds(Number(e.target.value))} /></label>}
          <p className="text-xs text-slate-500">Automatic editing sends the transcript to your configured AI provider. Import only to keep transcription local.</p>
          <div className="flex flex-wrap gap-2"><button className="primary" disabled={!url || !authorized || !permitted || !!busy}>{liveCapture ? 'Start live capture' : 'Import recording'}</button><button type="button" className="secondary" disabled={liveCapture || !url || url.includes('\n') || !authorized || !permitted || !!busy} onClick={() => perform('Loading metadata', async () => setMetadata(await api<Metadata>('/api/videos/metadata', request)))}>Preview</button></div>
          {metadata && <div className="space-y-2">{metadata.thumbnail && <img className="rounded-lg" src={metadata.thumbnail} alt="Video thumbnail" />}<p className="font-semibold">{metadata.title}</p><p className="text-sm text-slate-400">{metadata.channel} · {time(metadata.duration)}</p></div>}
        </form>
        <section className="panel space-y-3"><h2 className="font-semibold">Your recordings</h2>{history.length === 0 && <p className="text-sm text-slate-500">Imported recordings will appear here.</p>}{history.map(item => <button key={item.id} onClick={() => selectVideo(item)} className={`w-full text-left rounded-lg p-3 ${video?.id === item.id ? 'bg-sky-950 border border-sky-800' : 'bg-slate-950 hover:bg-slate-800'}`}><p className="text-sm font-medium truncate">{item.original_name}</p><p className="text-xs text-slate-400 mt-1">{item.status} · {time(item.metadata.duration)}</p></button>)}</section>
      </aside>
      <div className="space-y-6">
        {(error || busy) && <p role={error ? 'alert' : 'status'} className={`rounded-xl p-4 ${error ? 'bg-rose-950 text-rose-200' : 'bg-sky-950 text-sky-200'}`}>{error || `${busy}…`}</p>}
        {!video && <section className="panel min-h-80 flex flex-col justify-center items-center text-center"><span className="text-sky-400 text-5xl mb-5">↗</span><h2 className="text-2xl font-semibold">Your next story starts here</h2><p className="text-slate-400 mt-3 max-w-sm">Import an interview, podcast, or completed livestream to discover and edit its best moments.</p><div className="flex gap-5 mt-8 text-xs text-slate-500"><span>01 / Import</span><span>02 / Discover</span><span>03 / Create</span></div></section>}
        {video && <>
          <section className="panel space-y-4">
            <div className="flex justify-between gap-4"><div><h2 className="text-xl font-semibold">{video.original_name}</h2><p className="text-sm text-slate-400 mt-1">{time(duration)} · {video.status} {video.metadata.channel && `· ${video.metadata.channel}`}</p></div><span className="text-xs text-sky-400 self-start capitalize">{video.stage.replace(/_/g, ' ')}</span></div>
            {pending && <div aria-live="polite"><progress className="w-full accent-sky-400" max={100} value={video.progress} /><p className="text-xs text-slate-400 mt-2">{video.stage.replace(/_/g, ' ')} · {video.progress}%</p></div>}
            {video.stage === 'capturing_live' && video.status === 'processing' && <button className="secondary" disabled={!!busy} onClick={() => perform('Stopping capture', async () => { await api(`/api/streams/${video.id}/stop`, {}) })}>Finish capture now</button>}
            {video.error && <p role="alert" className="text-rose-300">{video.error}</p>}
            {video.status === 'failed' && <button className="secondary" disabled={!!busy} onClick={() => perform('Retrying', async () => setVideo(await api<Video>(`/api/videos/${video.id}/retry`, {})))}>Retry processing</button>}
            {video.status === 'ready' && <video ref={player} controls preload="metadata" className="w-full max-h-[28rem] bg-black rounded-lg" src={`/api/videos/${video.id}/source`} onTimeUpdate={() => { setPlaybackTime(player.current?.currentTime || 0); if (playingRange && player.current && player.current.currentTime >= end) { player.current.pause(); setPlayingRange(false) } }} />}
            {workflow && workflow.status !== 'not_started' && <div className="rounded-lg bg-slate-950 p-3 text-sm"><p>Automatic workflow: <span className="text-sky-300">{workflow.stage.replace(/_/g, ' ')} · {workflow.status}</span></p>{workflow.error && <p className="text-rose-300 mt-2">{workflow.error}</p>}{workflow.status === 'failed' && <button className="text-sky-400 underline mt-2" disabled={!!busy} onClick={() => perform('Resuming workflow', async () => setWorkflow(await api(`/api/videos/${video.id}/workflow`, {})))}>Retry workflow</button>}</div>}
          </section>
          {video.status === 'ready' && <>
            <section className="panel space-y-5"><div className="flex justify-between gap-4"><h2 className="text-xl font-semibold">Timeline & edit</h2><button className="secondary" disabled={!!busy || end <= start} onClick={() => { if (player.current) { player.current.currentTime = start; setPlayingRange(true); void player.current.play().catch(err => setError(String(err))) } }}>Play selection</button></div>
              <div className="grid sm:grid-cols-2 gap-4"><label>Start · {time(start)}<input aria-label="Start time" type="number" min={0} max={duration} step={0.1} value={start} onChange={e => setStart(Number(e.target.value))} /><input aria-label="Start timeline" type="range" min={0} max={duration} step={0.1} value={start} onChange={e => setStart(Number(e.target.value))} /></label><label>End · {time(end)}<input aria-label="End time" type="number" min={0} max={duration} step={0.1} value={end} onChange={e => setEnd(Number(e.target.value))} /><input aria-label="End timeline" type="range" min={0} max={duration} step={0.1} value={end} onChange={e => setEnd(Number(e.target.value))} /></label></div>
              <div className="grid sm:grid-cols-3 gap-4"><label>Aspect ratio<select value={edit.aspect} onChange={e => setOption('aspect', e.target.value as Edit['aspect'])}><option value="portrait">9:16 · Portrait</option><option value="landscape">16:9 · Landscape</option></select></label><label>Framing<select value={edit.framing} onChange={e => setOption('framing', e.target.value as Edit['framing'])}><option value="smart">Face-aware</option><option value="fit">Fit entire frame</option><option value="center">Center crop</option></select></label><label>Subtitle position<select value={edit.subtitle_position} onChange={e => setOption('subtitle_position', e.target.value as Edit['subtitle_position'])}><option value="bottom">Bottom</option><option value="top">Top</option></select></label></div>
              <div className="flex flex-wrap gap-5"><label className="check"><input type="checkbox" checked={edit.subtitles} onChange={e => setOption('subtitles', e.target.checked)} />Subtitles</label><label className="check"><input type="checkbox" checked={edit.active_word} onChange={e => setOption('active_word', e.target.checked)} />Highlight active word</label><label className="check"><input type="checkbox" checked={edit.remove_silence} onChange={e => setOption('remove_silence', e.target.checked)} />Remove speech gaps</label></div>
              <label className="block">Text style<select value={edit.caption_style} onChange={e => setOption('caption_style', e.target.value as Edit['caption_style'])}><option value="vivid">Vivid · Bold POV + word spotlight</option><option value="classic">Classic · Simple caption bars</option></select><span className="text-xs text-slate-500">Vivid uses short phrases, bold type, and bright word highlights timed to speech.</span></label>
              <div className="grid sm:grid-cols-3 gap-4"><label>Font size<input type="number" min={28} max={90} value={edit.font_size} onChange={e => setOption('font_size', Number(e.target.value))} /></label><label>Text color<input type="color" value={edit.text_color} onChange={e => setOption('text_color', e.target.value)} /></label><label>Active word color<input type="color" value={edit.highlight_color} onChange={e => setOption('highlight_color', e.target.value)} /></label></div>
              <label className="block">POV overlay<textarea rows={2} maxLength={240} value={edit.pov_text} onChange={e => setOption('pov_text', e.target.value)} placeholder="Choose a verbatim quote from this range, or leave blank." /></label>
              <div className={`type-preview ${edit.caption_style}`} aria-label="Text style preview">
                <span className="type-preview-label">Typography preview</span>
                {edit.pov_text && <div className="type-preview-pov" style={{ borderColor: edit.highlight_color, color: edit.text_color }}><span className="type-preview-badge" style={{ background: edit.highlight_color, color: contrastColor(edit.highlight_color) }}>POV</span><p>{edit.pov_text}</p></div>}
                {edit.subtitles && <p className="type-preview-caption" style={{ color: edit.text_color }}>{(transcript?.segments.find(s => s.end > start)?.text || 'Make every word count.').trim().split(/\s+/).slice(0, edit.caption_style === 'vivid' ? 4 : 6).map((word, i) => <span key={i} className={edit.active_word && i === 1 && edit.caption_style === 'vivid' ? 'spotlight' : ''} style={edit.active_word && i === 1 ? (edit.caption_style === 'vivid' ? { background: edit.highlight_color, color: contrastColor(edit.highlight_color) } : { color: edit.highlight_color }) : undefined}>{word} </span>)}</p>}
                {!edit.subtitles && !edit.pov_text && <p className="text-sm text-slate-400">Add a POV quote or enable subtitles to preview your style.</p>}
              </div>
              <label className="block">Translate subtitles<input value={edit.subtitle_language} onChange={e => setOption('subtitle_language', e.target.value)} placeholder="Original language (or enter Spanish, French…)" /><span className="text-xs text-slate-500">Translation uses your configured AI provider and preserves segment timing.</span></label>
              <details><summary className="cursor-pointer text-sm text-slate-400">Templates & scene markers</summary><div className="space-y-3 mt-3"><select aria-label="Apply template" defaultValue="" onChange={e => { const template = templates.find(t => t.name === e.target.value); if (template) setEdit({ ...initialEdit, ...template.options }) }}><option value="" disabled>Apply a saved template</option>{templates.map(t => <option key={t.name}>{t.name}</option>)}</select><div className="flex gap-2"><input aria-label="Template name" value={templateName} onChange={e => setTemplateName(e.target.value)} placeholder="Template name" maxLength={60} /><button className="secondary" disabled={!templateName || !!busy} onClick={() => perform('Saving template', async () => { await api('/api/templates', { name: templateName, options: { ...edit, pov_text: '' } }); setTemplates(await api('/api/templates')) })}>Save</button></div><button className="secondary" disabled={!!busy} onClick={() => perform('Detecting scenes', async () => setScenes((await api<{ scenes: number[] }>(`/api/videos/${video.id}/scenes`, {})).scenes))}>Detect scene changes</button><div className="flex flex-wrap gap-2">{scenes.map(t => <button key={t} className="text-xs text-sky-400" onClick={() => selectRange(t, Math.min(t+30, duration))}>{time(t)}</button>)}</div></div></details>
              <button className="primary" onClick={exportClip} disabled={!!busy || end <= start || end > duration || start < 0}>Render MP4 · {Math.max(0, end-start).toFixed(1)}s</button><p className="text-xs text-slate-500">Source preview shows the original. Render to preview cropping, subtitles, and overlays below.</p>
            </section>
            <section className="panel"><Highlights key={video.id} videoId={video.id} onSelect={selectRange} /></section>
            {transcript && <section className="panel"><h2 className="text-lg font-semibold">Transcript <span className="text-sm text-slate-400">{transcript.language}</span></h2><p className="mt-1 text-xs text-slate-500">Follow the spoken words during playback. Select a timestamp to edit that passage.</p><div className="mt-4 max-h-72 overflow-y-auto space-y-2">{transcript.segments.map((segment,index) => {
              const current = playbackTime >= segment.start && playbackTime < segment.end
              return <p key={index} className={`transcript-line ${current ? 'is-current' : ''}`}><button className="text-sky-400 mr-3 tabular-nums text-xs" aria-label={`Select passage at ${time(segment.start)}`} onClick={() => selectRange(segment.start, Math.min(duration, segment.end))}>{time(segment.start)}</button>{segment.speaker && <span className="text-emerald-400 mr-2 text-xs">{segment.speaker}</span>}{segment.words?.length ? segment.words.map((word, i) => <span key={i} className={current && playbackTime >= word.start && playbackTime < word.end ? 'transcript-word-current' : ''}>{word.text.trim()}{i < segment.words.length - 1 ? ' ' : ''}</span>) : segment.text}</p>
            })}</div></section>}
          </>}
          <section className="panel space-y-4"><h2 className="text-xl font-semibold">Clips gallery <span className="text-slate-500 text-sm">{clips.length} exports</span></h2>{clips.length === 0 && <p className="text-sm text-slate-500">Rendered highlights and custom exports will appear here.</p>}<div className="grid sm:grid-cols-2 gap-5">{clips.map((clip,index) => <article key={clip.id} className="rounded-xl overflow-hidden border border-slate-800 bg-slate-950"><video controls preload="metadata" src={clip.download_url} className="w-full max-h-96 bg-black" /><div className="p-4 space-y-3"><p className="font-medium">Clip {index+1} <span className="text-slate-500 text-xs ml-2">{time(clip.start_time)}–{time(clip.end_time)}</span></p><div className="flex gap-4 text-sm"><a className="text-sky-400" href={clip.download_url} download>Download MP4 ↗</a><a className="text-slate-400" href={clip.subtitles_url} download>Subtitles</a><button className="text-emerald-400" onClick={() => selectRange(clip.start_time, clip.end_time)}>Re-edit</button></div></div></article>)}</div></section>
        </>}
      </div>
    </div>
  </main>
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
