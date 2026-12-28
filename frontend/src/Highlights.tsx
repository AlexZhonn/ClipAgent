import { useEffect, useState } from 'react'

type Highlight = {
  start_time: number; end_time: number; title: string; pov_text: string
  summary: string; engagement_score: number; selection_reason: string
}
type Job = { status: string; highlights: Highlight[]; error: string | null; empty_reason?: string; rejection_reasons?: Record<string, number> }

const rejectionLabels: Record<string, string> = {
  invalid_fields: 'Suggestions had missing or invalid details',
  invalid_time_range: 'Suggested times were outside the analyzed video section',
  too_long: 'Suggestions exceeded the maximum clip duration',
  insufficient_context: 'Short moments could not be extended to the requested duration',
  quote_not_in_range: 'Suggested quotes did not match the selected transcript',
  below_minimum_score: 'Suggestions scored below your minimum',
  duplicate: 'Suggestions overlapped another selected clip',
}

const emptyMessages: Record<string, string> = {
  video_too_short: 'This video is shorter than the minimum clip duration. Lower Minimum seconds and try again.',
  no_transcript: 'No usable transcript was found. Review the transcription before generating highlights.',
  no_candidates: 'The model returned no suggestions. Review the transcript or try generating again.',
  all_candidates_rejected: 'The model returned suggestions, but none passed the checks below.',
}

export function Highlights({ videoId, onSelect }: {
  videoId: string; onSelect: (start: number, end: number, pov?: string) => void
}) {
  const [job, setJob] = useState<Job | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')
  const [minimum, setMinimum] = useState(30)
  const [maximum, setMaximum] = useState(90)
  const [count, setCount] = useState(5)
  const [score, setScore] = useState(0)
  const running = submitting || job?.status === 'processing'

  useEffect(() => {
    const controller = new AbortController()
    let timer: number | undefined
    async function poll() {
      try {
        const response = await fetch(`/api/videos/${videoId}/highlights`, { signal: controller.signal })
        if (!response.ok) throw Error('Could not load highlights')
        const next: Job = await response.json()
        setJob(next)
        if (next.status === 'processing' || next.status === 'not_started') timer = window.setTimeout(poll, 1500)
      } catch (err) { if (!controller.signal.aborted) setError(String(err)) }
    }
    void poll()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [videoId, submitting])

  async function generate() {
    setSubmitting(true); setError('')
    try {
      const response = await fetch(`/api/videos/${videoId}/highlights`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ min_duration: minimum, max_duration: maximum, max_clips: count, minimum_score: score }),
      })
      const data = await response.json()
      if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : 'Check the duration and count settings')
      setJob(data)
    } catch (err) { setError(String(err)) }
    finally { setSubmitting(false) }
  }

  return <section className="space-y-4 border-t border-slate-800 pt-6">
    <h3 className="text-xl font-semibold">AI highlights</h3>
    <p className="text-sm text-slate-400">Analyze the transcript with your configured AI provider. Review suggestions against the source before exporting.</p>
    <div className="grid sm:grid-cols-3 gap-4">
      <label>Minimum seconds<input type="number" min={5} max={90} value={minimum} disabled={running} onChange={e => setMinimum(Number(e.target.value))} /></label>
      <label>Maximum seconds<input type="number" min={minimum} max={180} value={maximum} disabled={running} onChange={e => setMaximum(Number(e.target.value))} /></label>
      <label>Maximum clips<input type="number" min={1} max={20} value={count} disabled={running} onChange={e => setCount(Number(e.target.value))} /></label>
    </div>
    <label className="block">Minimum engagement score<input type="number" min={0} max={100} value={score} disabled={running} onChange={e => setScore(Number(e.target.value))} /></label>
    <button onClick={generate} disabled={running || minimum > maximum} className="rounded-lg bg-sky-500 px-5 py-2 font-semibold text-slate-950 disabled:opacity-50">{running ? 'Finding highlights…' : job?.status === 'ready' ? 'Regenerate highlights' : 'Find highlights'}</button>
    {(error || job?.error) && <p role="alert" className="text-rose-300">{error || job?.error}</p>}
    {job?.status === 'ready' && job.highlights.length === 0 && <div className="space-y-2 text-slate-400" role="status">
      <p>{emptyMessages[job.empty_reason || ''] || 'No highlights were saved. Regenerate highlights to see why suggestions were rejected.'}</p>
      {Object.entries(job.rejection_reasons || {}).map(([reason, count]) => <p key={reason} className="text-sm">{rejectionLabels[reason] || 'Other rejected suggestions'}: {count}</p>)}
    </div>}
    {job?.highlights.map((clip, index) => <article key={index} className="rounded-xl bg-slate-900 border border-slate-800 p-5 space-y-2">
      <div className="flex justify-between gap-4"><h4 className="font-semibold">{clip.title}</h4><span className="text-sky-400 whitespace-nowrap">{clip.engagement_score}/100</span></div>
      <p className="text-sm text-slate-400">{clip.start_time.toFixed(1)}–{clip.end_time.toFixed(1)}s · {(clip.end_time - clip.start_time).toFixed(1)} seconds</p>
      <p>{clip.summary}</p>
      <p className="text-sky-200">Suggested POV: “{clip.pov_text}”</p>
      <details className="text-sm text-slate-400"><summary className="cursor-pointer">Why this clip?</summary><p className="mt-2">{clip.selection_reason}</p></details>
      <button className="text-emerald-400 underline" onClick={() => onSelect(clip.start_time, clip.end_time, clip.pov_text)}>Use this range for export</button>
    </article>)}
  </section>
}
