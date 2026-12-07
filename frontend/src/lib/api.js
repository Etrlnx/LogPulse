// Thin fetch wrapper: errors surface as real exceptions with the server's message.
export async function api(path, opts = {}) {
  const res = await fetch(`/api${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...opts,
  })
  if (!res.ok) {
    let detail = res.statusText
    try {
      detail = (await res.json()).detail ?? detail
    } catch {
      /* body was not JSON */
    }
    throw new Error(`${res.status}: ${detail}`)
  }
  return res.json()
}

export const runDataset = (ds) => api(`/datasets/${ds}/run`, { method: 'POST' })
export const stopDataset = (ds) => api(`/datasets/${ds}/stop`, { method: 'POST' })
