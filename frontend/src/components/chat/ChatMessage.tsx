import { memo } from "react"
import ReactMarkdown from "react-markdown"
import PipelineXRay from "@/components/chat/PipelineXRay"
import type { AgentRun } from "@/types"

interface ChatMessageProps {
  role: "user" | "assistant"
  content: string
  run?: AgentRun
  onSelectMemory: (memoryId: string) => void
}

/** Memoized so streaming a reply doesn't re-parse the markdown of every earlier message. */
const ChatMessage = memo(function ChatMessage({ role, content, run, onSelectMemory }: ChatMessageProps) {
  if (role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[80%] rounded-2xl bg-primary/10 px-4 py-3 text-foreground">
          <div className="text-base break-words whitespace-pre-wrap">{content}</div>
        </div>
      </div>
    )
  }

  return (
    <div>
      <div className="max-w-[95%] px-4 py-3 text-foreground">
        <div className="text-base break-words [&_p]:mb-2 [&_p:last-child]:mb-0 [&_strong]:font-semibold [&_code]:bg-muted [&_code]:px-1 [&_code]:py-0.5 [&_code]:rounded [&_code]:text-sm [&_pre]:bg-muted [&_pre]:p-4 [&_pre]:rounded-lg [&_pre]:overflow-x-auto [&_pre_code]:bg-transparent [&_pre_code]:p-0 [&_ul]:list-disc [&_ul]:ml-4 [&_ol]:list-decimal [&_ol]:ml-4 [&_li]:mb-1">
          <ReactMarkdown>{content}</ReactMarkdown>
        </div>
      </div>
      {run && <PipelineXRay run={run} onSelectMemory={onSelectMemory} />}
    </div>
  )
})

export default ChatMessage
