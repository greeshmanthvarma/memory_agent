import BentoCard from '@/components/landing/BentoCard'
import Highlight from '@/components/landing/Highlight'
import { Badge } from '@/components/ui/badge'
import { Separator } from '@/components/ui/separator'

/** Indent is kept apart from the text so long lines wrap under themselves on narrow screens. */
const CONFIG_LINES = [
  { indent: 0, text: '{' },
  { indent: 2, text: '"mcpServers": {' },
  { indent: 4, text: '"coherence": {' },
  { indent: 6, text: '"url": "https://coherence-agent.vercel.app/api/mcp",', highlightDelay: 0 },
  { indent: 6, text: '"headers": {' },
  { indent: 8, text: '"Authorization": "Bearer coh_..."', highlightDelay: 0.2 },
  { indent: 6, text: '}' },
  { indent: 4, text: '}' },
  { indent: 2, text: '}' },
  { indent: 0, text: '}' },
]

const CLIENTS = ['Cursor', 'Claude', 'Grok Bot', 'ChatGPT MCP']

export default function McpCard({ className }: { className?: string }) {
  return (
    <BentoCard
      title="One memory layer across every agent"
      description="Connect any Streamable HTTP MCP client with a scoped key, and it shares the same memory."
      className={className}
    >
      {(isActive) => (
        <div className="flex flex-1 flex-col gap-4">
          <pre className="flex-1 rounded-lg border bg-background/40 px-2 py-3 font-mono text-[11px] leading-relaxed whitespace-pre-wrap [overflow-wrap:anywhere] sm:text-xs">
            {CONFIG_LINES.map((line, i) => (
              <span key={i} className="relative block rounded-md px-1.5">
                {line.highlightDelay !== undefined && <Highlight isActive={isActive} delay={line.highlightDelay} />}
                <span className="block" style={{ paddingLeft: `${line.indent}ch` }}>{line.text}</span>
              </span>
            ))}
          </pre>

          <ul aria-label="Compatible clients" className="flex flex-wrap gap-1.5">
            {CLIENTS.map((client, i) => (
              <li key={client}>
                <Badge variant="outline" className="relative h-6 bg-background/40 px-2.5">
                  <Highlight isActive={isActive} delay={0.45 + i * 0.12} />
                  {client}
                </Badge>
              </li>
            ))}
          </ul>

          <Separator />
          <p className="flex flex-wrap gap-x-2 gap-y-1 text-xs text-muted-foreground">
            <span>7 tools · 5 resources</span>
            <code className="font-mono text-foreground">memory://files/MEMORY.md</code>
          </p>
        </div>
      )}
    </BentoCard>
  )
}
