// "Seen" state for scheduled-scan completion notifications lives only in the
// browser (localStorage), same tradeoff api.ts's getApiKey/setApiKey already
// makes for the shared API key - there's no per-user account on the backend
// to attach a real "read" flag to, and this is a dashboard-only convenience,
// not an audit record.
const STORAGE_KEY = 'argus_seen_schedule_notifications'

// Caps how many ids are remembered - old ones age out on their own anyway,
// since a schedule's last_job_id (the id used here) is overwritten the next
// time it fires, so a stale seen-id is just dead weight, never a false match.
const MAX_REMEMBERED = 200

function readSeenIds(): string[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    return raw ? (JSON.parse(raw) as string[]) : []
  } catch {
    return []
  }
}

export function isNotificationSeen(jobId: string): boolean {
  return readSeenIds().includes(jobId)
}

export function markNotificationSeen(jobId: string): void {
  const seen = readSeenIds()
  if (seen.includes(jobId)) return
  seen.push(jobId)
  localStorage.setItem(STORAGE_KEY, JSON.stringify(seen.slice(-MAX_REMEMBERED)))
}

export function formatRelativeTime(iso: string): string {
  const diffMin = Math.floor((Date.now() - new Date(iso).getTime()) / 60_000)
  if (diffMin < 1) return 'just now'
  if (diffMin < 60) return `${diffMin} min ago`
  const diffHr = Math.floor(diffMin / 60)
  if (diffHr < 24) return `${diffHr} h ago`
  return `${Math.floor(diffHr / 24)} d ago`
}
