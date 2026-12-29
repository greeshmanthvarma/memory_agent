/**
 * Serverless proxy for POST /api/chat so the request can run longer than Edge limit (~30s).
 * Chat (LLM) often takes 30–90s; this function has a 60s timeout.
 * Streams the backend response to the client so tokens appear as they arrive.
 */
import { Readable } from 'stream'
import type { VercelRequest, VercelResponse } from '@vercel/node'

export const config = { maxDuration: 60 }

export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (req.method !== 'POST') {
    res.setHeader('Allow', 'POST')
    return res.status(405).json({ error: 'Method not allowed' })
  }

  const backendUrl = process.env.BACKEND_URL
  if (!backendUrl) {
    return res.status(503).json({ error: 'Backend not configured' })
  }

  const base = backendUrl.replace(/\/$/, '')
  const reqUrl = req.url ?? ''
  const query = reqUrl.includes('?') ? reqUrl.slice(reqUrl.indexOf('?')) : ''
  // Forward the query (e.g. ?stream_format=sse) so the backend picks the same
  // stream format in production as it does behind the Vite dev proxy.
  const targetUrl = `${base}/api/chat/${query}`

  const headers: Record<string, string> = {
    'Content-Type': (req.headers['content-type'] as string) || 'application/json',
    Host: new URL(backendUrl).host,
  }
  if (req.headers.accept) headers['Accept'] = req.headers.accept
  if (req.headers.cookie) headers['Cookie'] = req.headers.cookie as string

  let body: string
  try {
    body = typeof req.body === 'string' ? req.body : JSON.stringify(req.body ?? {})
  } catch {
    body = '{}'
  }

  try {
    const controller = new AbortController()
    const timeoutId = setTimeout(() => controller.abort(), 55000)

    const fetchInit: RequestInit = {
      method: 'POST',
      headers,
      body,
      redirect: 'manual',
      signal: controller.signal,
    }

    let response = await fetch(targetUrl, fetchInit)

    const redirectStatus = response.status
    if (redirectStatus >= 300 && redirectStatus < 400) {
      const location = response.headers.get('location')
      if (location) {
        response = await fetch(new URL(location, targetUrl).toString(), fetchInit)
      }
    }

    clearTimeout(timeoutId)

    const contentType = response.headers.get('content-type') || 'text/plain'
    res.setHeader('Content-Type', contentType)
    res.setHeader('X-Proxied', '1')
    res.setHeader('Cache-Control', 'no-cache, no-transform')
    res.setHeader('Connection', 'keep-alive')
    res.status(response.status)

    const nodeStream = Readable.fromWeb(response.body as import('stream/web').ReadableStream)
    nodeStream.pipe(res)
  } catch (err) {
    const error = err as Error
    const isTimeout = error.name === 'AbortError'
    res.status(502).json({
      error: isTimeout ? 'Backend timeout' : 'Backend unreachable',
      detail: isTimeout
        ? 'Chat took too long. Try a shorter message or try again.'
        : error.message || 'Proxy could not reach backend',
    })
  }
}
