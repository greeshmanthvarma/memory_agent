import { Bot, Workflow } from "lucide-react"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import type { AgentMode } from "@/types"

interface ModeSwitcherProps {
  mode: AgentMode
  onModeChange: (mode: AgentMode) => void
}

export default function ModeSwitcher({ mode, onModeChange }: ModeSwitcherProps) {
  return (
    <Tooltip>
      {/* The tooltip wraps the whole control: on a TabsTrigger, its data-state would clobber the active tab's. */}
      <TooltipTrigger asChild>
        <div>
          <Tabs value={mode} onValueChange={(value) => onModeChange(value as AgentMode)}>
            <TabsList aria-label="Agent mode" className="h-8!">
              <TabsTrigger value="pipeline" className="cursor-pointer text-xs">
                <Workflow className="hidden size-3.5 sm:block" />
                Pipeline
              </TabsTrigger>
              <TabsTrigger value="agentic" className="cursor-pointer text-xs">
                <Bot className="hidden size-3.5 sm:block" />
                Agentic
              </TabsTrigger>
            </TabsList>
          </Tabs>
        </div>
      </TooltipTrigger>
      <TooltipContent className="max-w-xs space-y-1 text-pretty">
        <p><span className="font-medium">Pipeline</span> always runs the same steps: analyze, search, check, answer.</p>
        <p><span className="font-medium">Agentic</span> lets the model decide when to search your memories.</p>
      </TooltipContent>
    </Tooltip>
  )
}
