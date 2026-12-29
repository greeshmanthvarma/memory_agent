import type { RunEvent } from "@/types"

const FRAME_BOUNDARY = /\r\n\r\n|\n\n|\r\r/

function parseFrame(frame: string): RunEvent | null {
  const data = frame
    .split(/\r\n|\n|\r/)
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).replace(/^ /, ""))
    .join("\n")
  if (!data) return null // comment / keep-alive frame

  try {
    // Every payload repeats its `event` name, so the `event:` line is redundant.
    return JSON.parse(data) as RunEvent
  } catch {
    console.warn("Skipping malformed SSE frame:", data)
    return null
  }
}

/**
 * Incrementally parses a `text/event-stream` body into typed RunEvents.
 * Handles frames and multi-byte characters split across network chunks.
 */
export async function* readRunEvents(
  reader: ReadableStreamDefaultReader<Uint8Array>,
): AsyncGenerator<RunEvent, void, undefined> {
  const decoder = new TextDecoder()
  let buffer = ""

  try {
    while (true) {
      const { done, value } = await reader.read()
      buffer += done ? decoder.decode() : decoder.decode(value, { stream: true })

      let boundary = FRAME_BOUNDARY.exec(buffer)
      while (boundary) {
        const event = parseFrame(buffer.slice(0, boundary.index))
        buffer = buffer.slice(boundary.index + boundary[0].length)
        if (event) yield event
        boundary = FRAME_BOUNDARY.exec(buffer)
      }

      if (done) {
        const event = parseFrame(buffer)
        if (event) yield event
        return
      }
    }
  } finally {
    // Release the connection if the consumer stops early (e.g. on run_error).
    await reader.cancel().catch(() => {})
  }
}
