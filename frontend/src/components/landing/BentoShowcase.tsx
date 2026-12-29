import ChatCard from '@/components/landing/ChatCard'
import EvolutionCard from '@/components/landing/EvolutionCard'
import GraphCard from '@/components/landing/GraphCard'
import McpCard from '@/components/landing/McpCard'
import SectionHeading from '@/components/landing/SectionHeading'
import VaultCard from '@/components/landing/VaultCard'

export default function BentoShowcase() {
  return (
    <section aria-labelledby="showcase-heading" className="relative z-10 mx-auto my-24 w-full max-w-7xl px-4 md:my-32">
      <SectionHeading id="showcase-heading">What your memory can do</SectionHeading>
      <div className="mt-10 grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-6">
        <ChatCard className="md:col-span-2 lg:row-span-2" />
        <VaultCard className="md:col-span-2 lg:col-span-4" />
        <EvolutionCard className="md:col-span-2 lg:col-span-4" />
        <GraphCard className="lg:col-span-3" />
        <McpCard className="lg:col-span-3" />
      </div>
    </section>
  )
}
