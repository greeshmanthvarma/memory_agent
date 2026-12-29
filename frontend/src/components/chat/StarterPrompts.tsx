import { BookOpen, History, RefreshCw, UserRound } from "lucide-react"
import { Button } from "@/components/ui/button"

const STARTER_PROMPTS = [
  { icon: UserRound, hint: "Personal recall", prompt: "Recommend vegetarian dinner spots near me" },
  { icon: History, hint: "Remembers the past", prompt: "Where did I live before San Francisco?" },
  { icon: RefreshCw, hint: "Updates what changed", prompt: "Actually, I switched from coffee to matcha" },
  { icon: BookOpen, hint: "Skips memory when it can", prompt: "Explain how HNSW vector indexing works" },
]

export default function StarterPrompts({ onSelect }: { onSelect: (prompt: string) => void }) {
  return (
    <div className="grid w-full max-w-2xl grid-cols-1 gap-2 sm:grid-cols-2">
      {STARTER_PROMPTS.map(({ icon: Icon, hint, prompt }) => (
        <Button
          key={prompt}
          variant="outline"
          className="h-auto cursor-pointer justify-start gap-3 rounded-xl px-4 py-3 text-left font-normal whitespace-normal backdrop-blur-xl"
          onClick={() => onSelect(prompt)}
        >
          <Icon className="text-muted-foreground" />
          <span className="min-w-0">
            <span className="block text-sm">{prompt}</span>
            <span className="block text-xs text-muted-foreground">{hint}</span>
          </span>
        </Button>
      ))}
    </div>
  )
}
