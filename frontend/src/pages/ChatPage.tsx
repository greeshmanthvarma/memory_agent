import { InputGroup, InputGroupButton, InputGroupTextarea, InputGroupAddon } from "@/components/ui/input-group"
import { ArrowUp, Sun, Moon } from "lucide-react"
import { useTheme } from '@/ThemeContext'
import { useState, useEffect, useRef } from 'react'
import { useAuth } from '@/AuthContext'
import { useParams, useNavigate } from 'react-router-dom'
import { toast } from "sonner"
import { Button } from '@/components/ui/button'
import { useSidebar, SidebarTrigger } from '@/components/ui/sidebar'
import { Tooltip, TooltipTrigger, TooltipContent } from '@/components/ui/tooltip'
import ViewMemoryChangesDialog from "@/components/ViewMemoryChangesDialog"
import ChatMessage from '@/components/chat/ChatMessage'
import LiveRunStatus from '@/components/chat/LiveRunStatus'
import ModeSwitcher from '@/components/chat/ModeSwitcher'
import StarterPrompts from '@/components/chat/StarterPrompts'
import MemoryDialog from '@/components/memory/MemoryDialog'
import { useMemoryInspector } from '@/hooks/use-memory-inspector'
import { applyRunEvent, createLiveRun, describeStage, pairRunsWithMessages } from '@/lib/runs'
import { readRunEvents } from '@/lib/sse'
import type { AgentMode, AgentRun, Conversation, Message, MutationQueueItem } from '@/types'

const POLL_INTERVAL_MS = 2000
const POLL_TIMEOUT_MS = 20000
const MODE_STORAGE_KEY = 'chat-mode'

interface LocalMessage {
  id: string
  content: string
  role: 'user' | 'assistant'
  conversation_id?: string | null
  created_at?: string
  updated_at?: string
  run?: AgentRun
}

/** A reply that is still streaming. Kept per conversation so switching chats mid-reply is safe. */
interface LiveTurn {
  content: string
  status: string
  run: AgentRun
}

function noop() {}

export default function ChatPage() {
  const { theme, toggleTheme } = useTheme()
  const [messages, setMessages] = useState<LocalMessage[]>([])
  const [liveTurns, setLiveTurns] = useState<Record<string, LiveTurn>>({})
  const [isStarting, setIsStarting] = useState(false)
  const [mode, setMode] = useState<AgentMode>(() =>
    localStorage.getItem(MODE_STORAGE_KEY) === 'agentic' ? 'agentic' : 'pipeline'
  )
  const [inputValue, setInputValue] = useState('')
  const { user } = useAuth()
  const { conversationId } = useParams<{ conversationId: string }>()
  const navigate = useNavigate()
  const messagesContainerRef = useRef<HTMLDivElement>(null)
  const stickToBottomRef = useRef(true)
  const isMountedRef = useRef(false)
  const viewedConversationIdRef = useRef<string | null>(null)
  const loadedConversationIdRef = useRef<string | null>(null)
  const [isSummarizing, setIsSummarizing] = useState(false)
  const { refreshConversations } = useSidebar()
  const [loadingMessages, setLoadingMessages] = useState(false)
  const [memoryUpdate, setMemoryUpdate] = useState<MutationQueueItem | null>(null)
  const [viewChangesDialogOpen, setViewChangesDialogOpen] = useState(false)
  const mutationPollIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const inspector = useMemoryInspector()

  const liveTurn = conversationId ? liveTurns[conversationId] : undefined
  const isResponding = isStarting || Boolean(liveTurn)
  const showEmptyState = messages.length === 0 && !conversationId && !isResponding

  useEffect(() => {
    if (!user) { navigate('/'); return }
    viewedConversationIdRef.current = conversationId ?? null
    if (!conversationId) {
      setMessages([])
      setLoadingMessages(false)
      loadedConversationIdRef.current = null
      return
    }
    // A conversation created by sending its first message is already on screen.
    if (loadedConversationIdRef.current === conversationId) return

    let cancelled = false
    async function loadConversation(id: string) {
      setMessages([])
      setLoadingMessages(true)
      stickToBottomRef.current = true
      const [messagesData, runs] = await Promise.all([fetchMessages(id), fetchRuns(id)])
      if (cancelled) return
      if (messagesData) {
        const runByMessageId = pairRunsWithMessages(messagesData, runs)
        setMessages(messagesData.map((m) => ({ ...m, run: runByMessageId.get(m.id) })))
        loadedConversationIdRef.current = id
      }
      setLoadingMessages(false)
    }
    loadConversation(conversationId)
    return () => { cancelled = true }
  }, [user, conversationId, navigate])

  useEffect(() => {
    const container = messagesContainerRef.current
    if (container && stickToBottomRef.current) container.scrollTop = container.scrollHeight
  }, [messages, liveTurn, loadingMessages])

  useEffect(() => {
    isMountedRef.current = true
    return () => {
      isMountedRef.current = false
      if (mutationPollIntervalRef.current) clearInterval(mutationPollIntervalRef.current)
    }
  }, [])

  function handleScroll() {
    const container = messagesContainerRef.current
    if (!container) return
    stickToBottomRef.current = container.scrollHeight - container.scrollTop - container.clientHeight < 100
  }

  function handleModeChange(next: AgentMode) {
    setMode(next)
    localStorage.setItem(MODE_STORAGE_KEY, next)
  }

  async function fetchMessages(id: string): Promise<LocalMessage[] | null> {
    try {
      const response = await fetch(`/api/chat/conversation/${id}/messages`, { credentials: 'include' })
      if (!response.ok) throw new Error('Failed to fetch messages')
      const data: { messages: Message[] } = await response.json()
      return data.messages
    } catch {
      toast.error('Failed to fetch messages')
      return null
    }
  }

  async function fetchRuns(id: string): Promise<AgentRun[]> {
    try {
      const response = await fetch(`/api/chat/conversation/${id}/runs`, { credentials: 'include' })
      if (!response.ok) throw new Error('Failed to fetch runs')
      return await response.json()
    } catch (error) {
      // The conversation is still readable without its traces.
      console.error('Error fetching runs:', error)
      return []
    }
  }

  async function createConversation(): Promise<string | null> {
    try {
      const response = await fetch('/api/chat/conversation', { method: 'POST', credentials: 'include' })
      if (!response.ok) throw new Error('Failed to create conversation')
      const data: { conversation: Conversation } = await response.json()
      return data.conversation.id
    } catch (error) {
      console.error('Error creating conversation:', error)
      return null
    }
  }

  async function updateConversationTitle(id: string, message: string): Promise<string | null> {
    try {
      const response = await fetch(`/api/chat/conversation/${id}/title`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ first_message: message })
      })
      if (response.ok) {
        const data: { title: string } = await response.json()
        refreshConversations()
        return data.title
      } else {
        throw new Error('Failed to update conversation title')
      }
    } catch (error) {
      console.error('Error updating conversation title:', error)
      toast.error('Failed to update conversation title')
      return null
    }
  }

  async function pollForMemoryUpdates(): Promise<MutationQueueItem | null> {
    try {
      const response = await fetch('/api/memory/mutation-queue', { credentials: 'include' })
      if (response.ok) return await response.json()
      throw new Error('Failed to poll for memory updates')
    } catch (error) {
      console.error('Error polling for memory updates:', error)
      toast.error('Failed to poll for memory updates')
      return null
    }
  }

  function pollForMemoryUpdateUntilTerminal(sentAt: number) {
    let elapsedMs = 0
    let isPolling = false
    if (mutationPollIntervalRef.current) clearInterval(mutationPollIntervalRef.current)

    const intervalId = setInterval(async () => {
      if (isPolling) return
      isPolling = true
      try {
        const update = await pollForMemoryUpdates()
        elapsedMs += POLL_INTERVAL_MS
        const jobCreatedMs = update?.created_at ? new Date(update.created_at).getTime() : NaN
        if (!update || Number.isNaN(jobCreatedMs) || jobCreatedMs < sentAt) {
          if (elapsedMs > POLL_TIMEOUT_MS) { clearInterval(intervalId); mutationPollIntervalRef.current = null }
          return
        }
        const status = update.status
        const isTerminal = status === 'done' || status === 'failed'
        const isTimedOut = elapsedMs > POLL_TIMEOUT_MS
        if (isTerminal || isTimedOut) {
          if (status === 'done') {
            toast(
              <div className="flex flex-col gap-2">
                <p>Memory updated successfully</p>
                <button className="underline" onClick={() => setViewChangesDialogOpen(true)}>View Changes</button>
              </div>
            )
            setMemoryUpdate(update)
          } else if (status === 'failed') {
            toast.error('Failed to apply memory update')
          }
          clearInterval(intervalId)
          mutationPollIntervalRef.current = null
        }
      } catch (err) {
        console.error('Error polling memory updates interval:', err)
        toast.error('Error while checking memory updates')
        clearInterval(intervalId)
        mutationPollIntervalRef.current = null
      } finally {
        isPolling = false
      }
    }, POLL_INTERVAL_MS)

    mutationPollIntervalRef.current = intervalId
  }

  async function handleSendMessage(text: string) {
    const message = text.trim()
    if (!message || isResponding || isSummarizing || loadingMessages) return

    const optimisticMessage: LocalMessage = { content: message, role: 'user', id: `temp-${Date.now()}` }
    stickToBottomRef.current = true
    setInputValue('')
    setMessages(prev => [...prev, optimisticMessage])

    let targetId = conversationId ?? null
    if (!targetId) {
      setIsStarting(true)
      targetId = await createConversation()
      setIsStarting(false)
      if (!targetId) {
        toast.error('Failed to create conversation')
        setMessages(prev => prev.filter(m => m.id !== optimisticMessage.id))
        setInputValue(message)
        return
      }
      updateConversationTitle(targetId, message)
      refreshConversations()
      // Skip navigation if the user already left for another page while this one was being created.
      if (isMountedRef.current && viewedConversationIdRef.current === null) {
        viewedConversationIdRef.current = targetId
        loadedConversationIdRef.current = targetId
        navigate(`/app/chat/${targetId}`, { replace: true })
      }
    }

    await streamReply(targetId, message, optimisticMessage.id)
  }

  async function streamReply(targetId: string, message: string, optimisticId: string) {
    const sentAt = Date.now()
    const isViewed = () => viewedConversationIdRef.current === targetId
    let turn: LiveTurn = { content: '', status: 'Starting…', run: createLiveRun(targetId, mode) }
    const publish = (patch: Partial<LiveTurn>) => {
      turn = { ...turn, ...patch }
      setLiveTurns(prev => ({ ...prev, [targetId]: turn }))
    }
    publish({})

    let failed = false
    try {
      const response = await fetch('/api/chat?stream_format=sse', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
        body: JSON.stringify({ user_message: message, conversation_id: targetId, mode })
      })
      if (!response.ok || !response.body) {
        const errBody = await response.json().catch(() => ({}))
        throw new Error((errBody as { detail?: string }).detail || `${response.status} ${response.statusText}`)
      }

      for await (const event of readRunEvents(response.body.getReader())) {
        if (event.event === 'run_error') throw new Error(event.error || 'The assistant hit an error')
        if (event.event === 'token_delta') {
          publish({ content: turn.content + event.delta })
        } else {
          publish({
            run: applyRunEvent(turn.run, event),
            status: describeStage(turn.run, event) ?? turn.status,
          })
        }
      }
      if (!turn.content) throw new Error('No response was generated. Please try again.')
    } catch (error) {
      console.error('Error sending message:', error)
      failed = true
      toast.error(error instanceof Error ? error.message : 'Failed to send message')
    }

    if (isViewed()) {
      if (turn.content) {
        // The backend saves partial replies too, so keep whatever streamed before a failure.
        const completedRun = turn.run.total_ms != null ? turn.run : undefined
        const reply: LocalMessage = {
          id: `reply-${sentAt}`, role: 'assistant', content: turn.content, run: completedRun,
        }
        setMessages(prev => [...prev, reply])
      } else {
        setMessages(prev => prev.filter(m => m.id !== optimisticId))
        setInputValue(prev => prev || message)
      }
    }
    setLiveTurns(prev => {
      const remaining = { ...prev }
      delete remaining[targetId]
      return remaining
    })
    if (!failed && isMountedRef.current) pollForMemoryUpdateUntilTerminal(sentAt)
  }

  async function onSummarizeConversation() {
    if (!conversationId) return
    setIsSummarizing(true)
    try {
      // Messages sent this session only have temporary ids, which the API rejects.
      const savedMessages = await fetchMessages(conversationId)
      if (!savedMessages) return
      const response = await fetch('/api/chat/conversation/summarize', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ conversation_id: conversationId, messages: savedMessages })
      })
      if (response.ok) {
        const data: { message: string } = await response.json()
        if (data.message === 'Memory created successfully') {
          toast.success('Memory created successfully')
        } else {
          toast.error(data.message)
        }
      } else {
        throw new Error('Failed to summarize conversation')
      }
    } catch (error) {
      console.error('Error summarizing conversation:', error)
      toast.error('Failed to summarize conversation')
    } finally {
      setIsSummarizing(false)
    }
  }

  return (
    <div className="flex flex-col h-full">
      <div className="sticky top-0 z-10 flex justify-between items-center gap-2 px-4 py-2 border-b border-border/40">
        <div className="flex min-w-0 items-center gap-2">
          <div className="md:hidden shrink-0">
            <SidebarTrigger />
          </div>
          <ModeSwitcher mode={mode} onModeChange={handleModeChange} />
          {conversationId && messages.length > 0 && (
            <Tooltip>
              <TooltipTrigger asChild>
                <Button
                  onClick={onSummarizeConversation}
                  variant="outline"
                  size="sm"
                  className="cursor-pointer text-xs h-8"
                  disabled={isSummarizing || isResponding}
                >
                  {isSummarizing ? 'Summarizing...' : <span>Summarize<span className="hidden sm:inline"> Conversation</span></span>}
                </Button>
              </TooltipTrigger>
              <TooltipContent>
                <p className="text-xs text-muted-foreground">Extract and save to memory</p>
              </TooltipContent>
            </Tooltip>
          )}
        </div>
        <button
          onClick={toggleTheme}
          className="shrink-0 p-2 rounded-full cursor-pointer bg-white/30 dark:bg-gray-900/50 backdrop-blur-xl border border-white/30 dark:border-white/10 hover:bg-white/40 dark:hover:bg-gray-900/60 transition-all"
          aria-label="Toggle theme"
        >
          {theme === 'dark' ? <Sun className="w-5 h-5 text-black dark:text-white" /> : <Moon className="w-5 h-5 text-black dark:text-white" />}
        </button>
      </div>

      <div
        ref={messagesContainerRef}
        onScroll={handleScroll}
        className={`flex-1 overflow-y-auto px-4 py-8 ${showEmptyState ? 'flex' : ''}`}
      >
        {showEmptyState ? (
          <div className="m-auto flex w-full flex-col items-center gap-8">
            <div className="text-center text-3xl text-muted-foreground">Hello! Good to see you here.</div>
            <StarterPrompts onSelect={handleSendMessage} />
          </div>
        ) : loadingMessages ? (
          <div className="flex items-center justify-center h-64">
            <div className="flex flex-col items-center gap-2">
              <div className="w-8 h-8 border-4 border-primary border-t-transparent rounded-full animate-spin" />
              <p className="text-sm text-muted-foreground">Loading messages...</p>
            </div>
          </div>
        ) : (
          <div className="max-w-3xl mx-auto space-y-4">
            {messages.map((message) => (
              <ChatMessage
                key={message.id}
                role={message.role}
                content={message.content}
                run={message.run}
                onSelectMemory={inspector.inspectById}
              />
            ))}
            {liveTurn?.content ? (
              <ChatMessage role="assistant" content={liveTurn.content} onSelectMemory={inspector.inspectById} />
            ) : isResponding && (
              <LiveRunStatus status={liveTurn?.status ?? 'Starting…'} run={liveTurn?.run ?? null} />
            )}
          </div>
        )}
      </div>

      <div className="w-full flex p-4">
        <div className="w-full mb-4 max-w-2xl mx-auto items-center">
          <InputGroup>
            <InputGroupTextarea
              placeholder="Ask Away!"
              className="overflow-y-auto max-h-[200px] min-h-[44px]"
              value={inputValue}
              disabled={isSummarizing}
              onChange={(e) => setInputValue(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault()
                  handleSendMessage(inputValue)
                }
              }}
            />
            <InputGroupAddon align="inline-end">
              <InputGroupButton
                variant="ghost"
                className="cursor-pointer hover:bg-transparent hover:text-primary"
                onClick={() => handleSendMessage(inputValue)}
                disabled={isSummarizing || isResponding || !inputValue.trim()}
                aria-label="Send message"
              >
                <ArrowUp />
              </InputGroupButton>
            </InputGroupAddon>
          </InputGroup>
        </div>
      </div>
      <ViewMemoryChangesDialog
        open={viewChangesDialogOpen}
        onOpenChange={setViewChangesDialogOpen}
        memoryUpdate={memoryUpdate}
        onDiscarded={() => setMemoryUpdate((prev) => (prev ? { ...prev, status: 'discarded' } : null))}
      />
      <MemoryDialog
        open={inspector.open}
        onOpenChange={inspector.setOpen}
        memory={inspector.memory}
        fetchMemories={noop}
      />
    </div>
  )
}
