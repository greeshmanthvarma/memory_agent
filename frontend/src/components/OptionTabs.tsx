import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { cn } from "@/lib/utils"
import type { Option } from "@/lib/memories"

interface OptionTabsProps<T extends string> {
  label: string
  value: T
  options: Option<T>[]
  onChange: (value: T) => void
  /** Stack the label above the options, for use in forms. */
  stacked?: boolean
}

/** Compact labelled single-select that wraps instead of overflowing on narrow screens. */
export default function OptionTabs<T extends string>({
  label, value, options, onChange, stacked = false,
}: OptionTabsProps<T>) {
  return (
    <div className={cn("flex", stacked ? "flex-col items-start gap-2" : "items-center gap-2")}>
      <span className={stacked ? "text-sm leading-none font-medium" : "text-xs text-muted-foreground"}>{label}</span>
      <Tabs value={value} onValueChange={(next) => onChange(next as T)}>
        <TabsList aria-label={label} className="h-auto! flex-wrap justify-start">
          {options.map((option) => (
            <TabsTrigger key={option.value} value={option.value} className="h-6 flex-none cursor-pointer text-xs">
              {option.label}
            </TabsTrigger>
          ))}
        </TabsList>
      </Tabs>
    </div>
  )
}
