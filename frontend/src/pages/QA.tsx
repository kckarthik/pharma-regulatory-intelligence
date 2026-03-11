import React, { useState, useRef, useEffect } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Send, User, Bot } from 'lucide-react'
import { search } from '../api/client'
import type { SearchSource } from '../types'

interface Message {
  id: number
  role: 'user' | 'assistant'
  content: string
  sources?: SearchSource[]
}

const sourceTypeStyles: Record<string, string> = {
  TRIAL: 'bg-blue-500/10 text-blue-400 border-blue-500/20',
  FAERS: 'bg-red-500/10 text-red-400 border-red-500/20',
  PUBMED: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20',
  ALERT: 'bg-amber-500/10 text-amber-400 border-amber-500/20',
  UNKNOWN: 'bg-slate-500/10 text-slate-400 border-slate-500/20',
}

function SourceCard({ source }: { source: SearchSource }) {
  const style = sourceTypeStyles[source.type] ?? sourceTypeStyles.UNKNOWN
  return (
    <div className="border border-navy-700 rounded-lg p-3 bg-navy-950 space-y-1">
      <div className="flex items-center gap-2">
        <span className={`inline-flex px-2 py-0.5 rounded text-xs font-medium border ${style}`}>
          {source.type}
        </span>
        <span className="text-xs font-mono text-slate-500">{source.id}</span>
      </div>
      <p className="text-xs font-medium text-slate-300 line-clamp-2">{source.title}</p>
      {source.detail && (
        <p className="text-xs text-slate-500 line-clamp-2">{source.detail}</p>
      )}
    </div>
  )
}

function TypingDots() {
  return (
    <div className="flex items-center gap-1 px-4 py-3">
      {[0, 1, 2].map((i) => (
        <span
          key={i}
          className="w-2 h-2 rounded-full bg-slate-500 animate-bounce"
          style={{ animationDelay: `${i * 150}ms` }}
        />
      ))}
    </div>
  )
}

let msgCounter = 0
function nextId() {
  return ++msgCounter
}

export default function QA() {
  const [messages, setMessages] = useState<Message[]>([])
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const bottomRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, loading])

  async function handleSend() {
    const question = input.trim()
    if (!question || loading) return

    const userMsg: Message = { id: nextId(), role: 'user', content: question }
    setMessages((prev) => [...prev, userMsg])
    setInput('')
    setLoading(true)

    try {
      const result = await search(question)
      const assistantMsg: Message = {
        id: nextId(),
        role: 'assistant',
        content: result.answer,
        sources: result.sources,
      }
      setMessages((prev) => [...prev, assistantMsg])
    } catch (err) {
      const errMsg: Message = {
        id: nextId(),
        role: 'assistant',
        content: 'Sorry, I encountered an error processing your question. Please try again.',
        sources: [],
      }
      setMessages((prev) => [...prev, errMsg])
    } finally {
      setLoading(false)
      inputRef.current?.focus()
    }
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSend()
    }
  }

  return (
    <div className="flex flex-col h-full max-h-[calc(100vh-9rem)]">
      {/* Messages */}
      <div className="flex-1 overflow-y-auto space-y-4 pb-4">
        {messages.length === 0 && !loading ? (
          <div className="flex flex-col items-center justify-center h-full text-center py-16">
            <div className="flex items-center justify-center w-14 h-14 rounded-2xl bg-navy-800 border border-navy-700 mb-4">
              <Bot className="w-7 h-7 text-blue-400" />
            </div>
            <h3 className="text-slate-300 font-medium mb-2">Ask a Regulatory Question</h3>
            <p className="text-sm text-slate-500 max-w-sm">
              Ask about trials, adverse events, competitive landscape...
              <br />
              <span className="text-slate-600 text-xs mt-2 block">
                Searches across 1,952 trials, 5,000 FAERS reports, and more.
              </span>
            </p>
            <div className="mt-6 grid grid-cols-1 sm:grid-cols-2 gap-2 w-full max-w-lg">
              {[
                'Which Phase 3 trials are currently recruiting?',
                'What are the most common adverse events reported?',
                'Who are the top competitors in this indication?',
                'Summarize recent trial status changes',
              ].map((q) => (
                <button
                  key={q}
                  onClick={() => setInput(q)}
                  className="text-left px-3 py-2 rounded-lg text-xs text-slate-400 border border-navy-700 hover:border-navy-600 hover:text-slate-300 bg-navy-900 transition-colors"
                >
                  {q}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <>
            {messages.map((msg) => (
              <div
                key={msg.id}
                className={`flex gap-3 ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}
              >
                {msg.role === 'assistant' && (
                  <div className="flex-shrink-0 flex items-start justify-center w-8 h-8 rounded-full bg-navy-800 border border-navy-700 mt-0.5">
                    <Bot className="w-4 h-4 text-blue-400 mt-2" />
                  </div>
                )}

                <div
                  className={`max-w-[75%] space-y-3 ${
                    msg.role === 'user' ? 'items-end' : 'items-start'
                  } flex flex-col`}
                >
                  <div
                    className={`rounded-2xl px-4 py-3 text-sm leading-relaxed ${
                      msg.role === 'user'
                        ? 'bg-blue-600 text-white rounded-tr-sm'
                        : 'bg-navy-900 border border-navy-700 text-slate-200 rounded-tl-sm'
                    }`}
                  >
                    {msg.role === 'assistant' ? (
                      <div className="prose prose-invert max-w-none text-sm">
                        <ReactMarkdown remarkPlugins={[remarkGfm]}>
                          {msg.content}
                        </ReactMarkdown>
                      </div>
                    ) : (
                      msg.content
                    )}
                  </div>

                  {/* Sources */}
                  {msg.sources && msg.sources.length > 0 && (
                    <div className="w-full space-y-2">
                      <p className="text-xs text-slate-600 font-medium uppercase tracking-wide">
                        Sources ({msg.sources.length})
                      </p>
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                        {msg.sources.map((src, idx) => (
                          <SourceCard key={`${src.id}-${idx}`} source={src} />
                        ))}
                      </div>
                    </div>
                  )}
                </div>

                {msg.role === 'user' && (
                  <div className="flex-shrink-0 flex items-start justify-center w-8 h-8 rounded-full bg-blue-600/20 border border-blue-500/30 mt-0.5">
                    <User className="w-4 h-4 text-blue-400 mt-2" />
                  </div>
                )}
              </div>
            ))}

            {loading && (
              <div className="flex gap-3 justify-start">
                <div className="flex-shrink-0 flex items-start justify-center w-8 h-8 rounded-full bg-navy-800 border border-navy-700 mt-0.5">
                  <Bot className="w-4 h-4 text-blue-400 mt-2" />
                </div>
                <div className="bg-navy-900 border border-navy-700 rounded-2xl rounded-tl-sm">
                  <TypingDots />
                </div>
              </div>
            )}
            <div ref={bottomRef} />
          </>
        )}
      </div>

      {/* Input */}
      <div className="flex-shrink-0 pt-4 border-t border-navy-700">
        <div className="flex items-center gap-3 bg-navy-900 border border-navy-700 rounded-xl px-4 py-2 focus-within:border-blue-500 transition-colors">
          <input
            ref={inputRef}
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Ask about trials, adverse events, competitive landscape..."
            disabled={loading}
            className="flex-1 bg-transparent text-sm text-slate-200 placeholder-slate-600 focus:outline-none disabled:opacity-50"
          />
          <button
            onClick={handleSend}
            disabled={!input.trim() || loading}
            className="flex items-center justify-center w-8 h-8 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-40 disabled:cursor-not-allowed transition-colors flex-shrink-0"
          >
            <Send className="w-4 h-4 text-white" />
          </button>
        </div>
        <p className="text-xs text-slate-600 mt-2 text-center">
          BM25 + kNN → Reciprocal Rank Fusion → cross-encoder rerank → Qwen 2.5 1.5B
        </p>
      </div>
    </div>
  )
}
