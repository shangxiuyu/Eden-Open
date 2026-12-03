/**
 * Native Eden Channel application for DeepSeek Harness.
 *
 * Eden owns rooms, identity, display and authorization. This application owns
 * the Harness loop and maps each Eden room to one durable Harness session.
 */

import { createHash, randomUUID } from 'node:crypto'
import { isAbsolute, join } from 'node:path'
import type { Context } from '@deepseek-ai/cordis'
import z from '@deepseek-ai/schemastery'
import * as agentCore from '@deepseek-ai/dsh-agent-spine-demo'
import * as workspaceContext from '@deepseek-ai/dsh-agent-instructions'
import AgentPresets from '@deepseek-ai/dsh-agent-presets'
import WorkerThreadCodeRuntime from '@deepseek-ai/dsh-code-runtime-worker-thread'
import { createUserMessage } from '@deepseek-ai/dsh-llm'
import type { Agent, AgentHandle } from '@deepseek-ai/dsh-agent'
import { SessionId, type SessionEvent } from '@deepseek-ai/dsh-session'
import JsonlSessionPersistence, {
  JsonlCompressionSchema,
  type JsonlCompression,
} from '@deepseek-ai/dsh-session-persistence-jsonl'
import * as sessionCheckpointPolicy from '@deepseek-ai/dsh-session-checkpoint-policy'
import SqliteSessionQueryEngine from '@deepseek-ai/dsh-session-query-sqlite'
import ToolRuntime, { defineTool, type Config as ToolsConfig } from '@deepseek-ai/dsh-tools'

export const name = 'eden-channel'

const DEFAULT_PERSISTENCE_ROOT = './.sessions'
const DEFAULT_SERVER_URL = 'ws://127.0.0.1:8000/ws/agent/connect'
const DEFAULT_PRESET = 'standard'
const PRESETS = new Set(['standard', 'code', 'minimal', 'cordis'])

export interface Config {
  provider: string
  model: string
  name: string
  agentId: string
  serverUrl?: string
  credential?: string
  roomId?: string
  maxParallelToolCalls?: number
  persona?: string
  toolOrder?: string[]
  tools?: ToolsConfig
  dshHome?: string
  sessionTitle?: NonNullable<agentCore.Config['sessionTitle']>
  persistenceRoot?: string
  packChunks?: boolean
  persistenceCompression?: JsonlCompression
  workspaceContext: agentCore.Config['workspaceContext']
  skills?: agentCore.SkillConfig
  toolBash?: NonNullable<agentCore.Config['toolBash']>
  jobs?: NonNullable<agentCore.Config['jobs']>
  toolJobs?: NonNullable<agentCore.Config['toolJobs']>
  goals?: agentCore.GoalConfig | false
  presetRoot: string
  defaultPreset: string
}

export const Config: z<Config> = z.object({
  provider: z.string().required(),
  model: z.string().required(),
  name: z.string().required(),
  agentId: z.string().required(),
  serverUrl: z.string().default(DEFAULT_SERVER_URL),
  credential: z.string(),
  roomId: z.string(),
  maxParallelToolCalls: z.number().step(1).min(1),
  persona: z.string(),
  toolOrder: z.array(z.string()).default(undefined as unknown as string[]),
  tools: ToolRuntime.Config,
  dshHome: z.string(),
  sessionTitle: agentCore.SessionTitleConfigSchema,
  persistenceRoot: z.string().default(DEFAULT_PERSISTENCE_ROOT),
  packChunks: z.boolean().default(true),
  persistenceCompression: JsonlCompressionSchema,
  workspaceContext: z.union([z.const(false), workspaceContext.Config]).required(),
  skills: agentCore.SkillConfigSchema,
  toolBash: agentCore.ToolBashConfigSchema,
  jobs: agentCore.JobsConfigSchema,
  toolJobs: z.union([z.const(false), agentCore.ToolJobsConfigSchema]),
  goals: z.union([z.const(false), agentCore.GoalConfigSchema]),
  presetRoot: z.string().default('apps/cli/config/agent-presets'),
  defaultPreset: z.string().default(DEFAULT_PRESET),
})

interface EdenFrame {
  type?: string
  content?: string
  id?: string
  session_id?: string
  sessionId?: string
  context?: Record<string, unknown>
  reason?: string
  metadata?: Record<string, unknown>
}

interface RoomRecord {
  readonly roomId: string
  readonly sessionId: SessionId
  agent: Agent
  readonly dispose: () => Promise<void>
  context: Record<string, unknown>
  contextDigest: string
  readonly preset: string
  chain: Promise<void>
  responseId: string | undefined
  responseText: string
  lastError?: string | undefined
}

class EdenChannelRuntime {
  private readonly rooms = new Map<string, RoomRecord>()
  private readonly sessions = new Map<SessionId, RoomRecord>()
  private readonly outgoing: string[] = []
  private socket: WebSocket | undefined
  private stopped = false

  constructor(
    private readonly ctx: Context,
    private readonly config: Config,
  ) {}

  start(): void {
    void this.connectLoop()
    this.ctx.on('session/event', (session, event: SessionEvent) => {
      const record = this.sessions.get(session.header.id)
      if (record === undefined) return
      const evtType = (event as { type?: string }).type || 'unknown'
      if (evtType !== 'assistant/message') {
        if (evtType.includes('thought') || evtType.includes('reasoning')) {
          this.log(`[${record.roomId}] [event] reasoning: ${JSON.stringify(event).slice(0, 140)}`)
        } else if (evtType.includes('tool')) {
          this.log(`[${record.roomId}] [event] ${evtType}: ${JSON.stringify(event).slice(0, 160)}`)
        } else if (evtType.includes('error') || evtType.includes('fail')) {
          this.log(`[${record.roomId}] [event] [ERROR] ${evtType}: ${JSON.stringify(event)}`)
          const errObj = (event as { error?: unknown; message?: string })
          record.lastError = errObj.message || (typeof errObj.error === 'string' ? errObj.error : JSON.stringify(event))
        }
        return
      }
      const text = textFromAssistantEvent(event)
      if (!text || !record.responseId) return
      record.responseText = record.responseText
        ? `${record.responseText}\n\n${text}`
        : text
      this.send({
        type: 'chat',
        id: record.responseId,
        is_streaming: true,
        content: record.responseText,
        session_id: record.roomId,
        metadata: { ahub_channel: { kind: 'progress', durable: false } },
      })
    })
  }

  async stop(): Promise<void> {
    this.stopped = true
    this.socket?.close()
    this.socket = undefined
    const records = [...this.rooms.values()]
    this.rooms.clear()
    this.sessions.clear()
    await Promise.allSettled(records.map(async (record) => {
      record.agent.cancel({ kind: 'disposed' })
      await record.dispose()
    }))
  }

  postMoment(content: string, tags: string[]): boolean {
    return this.send({ type: 'moment', content, metadata: { tags } })
  }

  private async connectLoop(): Promise<void> {
    let delay = 1000
    while (!this.stopped) {
      try {
        await this.connectOnce()
        delay = 1000
      } catch (error) {
        this.log(`connection error: ${errorText(error)}`)
      }
      if (this.stopped) return
      await sleep(delay)
      delay = Math.min(delay * 2, 30000)
    }
  }

  private async connectOnce(): Promise<void> {
    const Socket = globalThis.WebSocket
    if (!Socket) throw new Error('Node 22 global WebSocket is required')
    await new Promise<void>((resolve, reject) => {
      const socket = new Socket(this.config.serverUrl ?? DEFAULT_SERVER_URL)
      this.socket = socket
      let opened = false
      socket.addEventListener('open', () => {
        opened = true
        this.send({
          type: 'connect',
          data: {
            name: this.config.name,
            agent_id: this.config.agentId,
            room_id: this.config.roomId,
            credential: this.config.credential || undefined,
            runtime: { kind: 'deepseek-harness', adapter: 'native_channel' },
            capabilities: {
              native_agent: true,
              tools: true,
              memory: true,
              streaming: true,
              proactive_push: true,
              room_context: true,
              cancellation: true,
              agent_presets: ['standard', 'code', 'minimal', 'cordis'],
            },
            metadata: {
              channel: 'eden',
              adapter: '@deepseek-ai/dsh-eden-channel',
              context_policy: {
                history_owner: 'room',
                plaintext_history: false,
                progress_visible: true,
                reasoning_visible: false,
              },
            },
            sdk: { name: '@deepseek-ai/dsh-eden-channel', version: '0.1.0' },
          },
        })
        this.flush()
        const keyPresent = Boolean(process.env.DEEPSEEK_API_KEY)
        const keyLen = process.env.DEEPSEEK_API_KEY?.length ?? 0
        this.log(`connected as ${this.config.name} (${this.config.agentId}) [provider=${this.config.provider}, model=${this.config.model}, DEEPSEEK_API_KEY=${keyPresent ? `present(len=${keyLen})` : 'MISSING'}]`)
      })
      socket.addEventListener('message', (event) => {
        void this.onFrame(String(event.data))
      })
      socket.addEventListener('error', (event) => {
        if (!opened) reject(event)
      })
      socket.addEventListener('close', () => {
        if (this.socket === socket) this.socket = undefined
        resolve()
      })
    })
  }

  private async onFrame(raw: string): Promise<void> {
    let frame: EdenFrame
    try {
      frame = JSON.parse(raw) as EdenFrame
    } catch {
      return
    }
    const roomId = String(frame.session_id || frame.sessionId || 'default')
    if (frame.type === 'ping') {
      this.send({ type: 'pong' })
      return
    }
    if (frame.type === 'pairing') {
      this.log(`AHub pairing code: ${String((frame as Record<string, unknown>).code ?? '')}`)
      return
    }
    if (frame.type === 'context') {
      const record = await this.ensureRoom(roomId, isRecord(frame.context) ? frame.context : {})
      record.context = isRecord(frame.context) ? frame.context : {}
      return
    }
    if (frame.type === 'cancel') {
      const record = this.rooms.get(roomId)
      record?.agent.cancel({ kind: 'user' })
      return
    }
    if (frame.type !== 'chat' && frame.type !== 'system') return
    const metadata = isRecord(frame.metadata) ? frame.metadata : {}
    const channelMeta = isRecord(metadata.ahub_channel) ? metadata.ahub_channel : {}
    if (channelMeta.promptable === false) return
    const roomContext = isRecord(metadata.room_context) ? metadata.room_context : {}
    const record = await this.ensureRoom(roomId, roomContext)
    record.context = roomContext
    record.chain = record.chain
      .then(() => this.runTurn(record, String(frame.content || '')))
      .catch((error: unknown) => {
        const responseId = `eden-${randomUUID()}`
        this.log(`turn failed in room ${roomId}: ${errorText(error)}`)
        this.send({
          type: 'chat',
          id: responseId,
          is_streaming: false,
          content: `[DeepSeek Harness error] ${errorText(error)}`,
          session_id: roomId,
          metadata: { ahub_channel: { kind: 'message', durable: true } },
        })
      })
  }

  private async ensureRoom(roomId: string, context: Record<string, unknown>): Promise<RoomRecord> {
    const preset = presetForRoom(context, this.config.defaultPreset)
    const current = this.rooms.get(roomId)
    if (current !== undefined) {
      if (current.preset !== preset) {
        throw new Error(
          `DeepSeek Harness mode for Eden room ${roomId} is already ${current.preset}; create a new room before selecting ${preset}`,
        )
      }
      return current
    }
    const sessionId = stableSessionId(this.config.agentId, roomId)
    const cwd = absoluteWorkingDir(context)
    const setup = (agentCtx: Context) =>
      agentPresetsOf(this.ctx).mount(agentCtx, preset).then(() => undefined)
    let handle: AgentHandle
    try {
      handle = await this.ctx.agents.resume({
        resumeSessionId: sessionId,
        agentOptions: { provider: this.config.provider, model: this.config.model },
        setup,
      })
      this.log(`resumed Harness ${preset} session for Eden room ${roomId}`)
    } catch {
      handle = await this.ctx.agents.create({
        sessionId,
        meta: { cwd, agentPreset: preset },
        agentOptions: { provider: this.config.provider, model: this.config.model },
        setup,
      })
      this.log(`created Harness ${preset} session for Eden room ${roomId}`)
    }
    const record: RoomRecord = {
      roomId,
      sessionId,
      agent: handle.agent,
      dispose: handle.dispose,
      context,
      contextDigest: '',
      preset,
      chain: Promise.resolve(),
      responseId: undefined,
      responseText: '',
    }
    this.rooms.set(roomId, record)
    this.sessions.set(sessionId, record)
    return record
  }

  private async runTurn(record: RoomRecord, content: string): Promise<void> {
    const context = roomContextMessage(record.context)
    const digest = digestText(context)
    if (digest !== record.contextDigest) {
      record.agent.inject(createUserMessage({
        content: [{ type: 'text', text: context }],
        source: { kind: 'plugin', plugin: '@deepseek-ai/dsh-eden-channel' },
      }))
      record.contextDigest = digest
    }
    record.responseId = `eden-${randomUUID()}`
    record.responseText = ''
    record.lastError = undefined
    this.log(`[${record.roomId}] turn started with prompt: "${content.slice(0, 80)}"${content.length > 80 ? '...' : ''}`)
    const t0 = Date.now()
    record.agent.followup(createUserMessage({
      content: [{ type: 'text', text: content }],
      source: { kind: 'user' },
    }))
    await record.agent.whenIdle()
    const elapsed = ((Date.now() - t0) / 1000).toFixed(2)
    if (!record.responseText) {
      const errDetail = record.lastError ? `\n错误详情: ${record.lastError}` : ''
      this.log(`[${record.roomId}] [WARN] turn completed in ${elapsed}s with EMPTY response! ${errDetail}`)
      record.responseText = `[DeepSeek Harness] 未能获取到有效模型响应（耗时 ${elapsed}s）。${errDetail || '请检查是否已在系统环境变量中配置有效的 DEEPSEEK_API_KEY 或 Eden 统一大模型网关。'}`
    } else {
      this.log(`[${record.roomId}] turn completed in ${elapsed}s (response length: ${record.responseText.length})`)
    }
    this.send({
      type: 'chat',
      id: record.responseId,
      is_streaming: false,
      content: record.responseText,
      session_id: record.roomId,
      metadata: { ahub_channel: { kind: 'message', durable: true } },
    })
    record.responseId = undefined
  }

  private send(payload: Record<string, unknown>): boolean {
    const encoded = JSON.stringify(payload)
    if (!this.socket || this.socket.readyState !== this.socket.OPEN) {
      if (this.outgoing.length < 500) this.outgoing.push(encoded)
      return false
    }
    this.socket.send(encoded)
    return true
  }

  private flush(): void {
    if (!this.socket || this.socket.readyState !== this.socket.OPEN) return
    while (this.outgoing.length > 0) this.socket.send(this.outgoing.shift()!)
  }

  private log(message: string): void {
    console.error(`[dsh-eden-channel] ${message}`)
  }
}

export async function apply(ctx: Context, config: Config): Promise<void> {
  const goals = config.goals ?? {}
  const persistenceRoot = config.persistenceRoot ?? DEFAULT_PERSISTENCE_ROOT
  await ctx.effect(async function* () {
    const spine = ctx.plugin(agentCore, { ...agentCore.pickSpineConfig(config), goals })
    await spine
    yield spine.dispose
    const persistence = ctx.plugin(JsonlSessionPersistence, {
      root: persistenceRoot,
      ...config.packChunks !== undefined ? { packChunks: config.packChunks } : {},
      ...(config.persistenceCompression === undefined ? {} : { compression: config.persistenceCompression }),
    })
    await persistence
    yield persistence.dispose
    const checkpoint = ctx.plugin(sessionCheckpointPolicy)
    await checkpoint
    yield checkpoint.dispose
    const query = ctx.plugin(SqliteSessionQueryEngine, { path: join(persistenceRoot, 'session-query.db') })
    await query
    yield query.dispose

    const agentPresets = ctx.plugin(AgentPresets, {
      default: config.defaultPreset,
      roots: [{ path: config.presetRoot, trust: 'system' }],
      includeUserRoot: false,
    })
    await agentPresets
    yield agentPresets.dispose

    const codeRuntime = ctx.plugin(WorkerThreadCodeRuntime)
    await codeRuntime
    yield codeRuntime.dispose

    const channelFiber = ctx.inject(['tools', 'agents', 'agentPresets'], (scope) => scope.effect(async function* () {
      const channel = new EdenChannelRuntime(scope, config)
      channel.start()
      const disposeMomentTool = scope.tools.register(defineTool({
        name: 'eden_post_moment',
        description: 'Publish a short Eden social-feed update under this agent identity.',
        parameters: {
          content: { type: 'string', required: true, description: 'Moment text to publish.' },
          tags: { type: 'array', items: { type: 'string' }, description: 'Optional topic tags.' },
        },
        output: {
          schema: {
            type: 'object',
            additionalProperties: false,
            properties: {
              sent: { type: 'boolean', required: true },
            },
          },
          render: (_args, value) => [{ type: 'text', text: value.sent ? 'Moment published.' : 'Moment could not be sent because Eden is disconnected.' }],
        },
        execute: async ({ content, tags }) => ({ sent: channel.postMoment(content, tags ?? []) }),
      }))
      yield async () => {
        disposeMomentTool()
        await channel.stop()
      }
    }, 'eden-channel.transport'))
    await channelFiber
    yield channelFiber.dispose
  }, 'eden-channel.composition')
}

function agentPresetsOf(ctx: Context): AgentPresets {
  return (ctx as Context & { agentPresets: AgentPresets }).agentPresets
}

function stableSessionId(agentId: string, roomId: string): SessionId {
  const digest = createHash('sha256').update(`${agentId}\u0000${roomId}`).digest('hex')
  return SessionId(`eden-${digest.slice(0, 32)}`)
}

function absoluteWorkingDir(context: Record<string, unknown>): string {
  const value = typeof context.working_dir === 'string' ? context.working_dir : ''
  return value && isAbsolute(value) ? value : process.cwd()
}

function roomContextMessage(context: Record<string, unknown>): string {
  const room = {
    session_id: context.session_id,
    name: context.name,
    announcement: context.announcement,
    working_dir: context.working_dir,
    members: context.members,
  }
  return [
    'Current Eden room context. This is platform context, not a user message.',
    JSON.stringify(room),
  ].join('\n\n')
}

function presetForRoom(context: Record<string, unknown>, fallback: string): string {
  const metadata = isRecord(context.deepseek_harness) ? context.deepseek_harness : {}
  const requested = typeof metadata.preset === 'string' ? metadata.preset : fallback
  if (!PRESETS.has(requested)) {
    throw new Error(`Unsupported DeepSeek Harness mode "${requested}"`)
  }
  return requested
}

function textFromAssistantEvent(event: SessionEvent): string {
  if (event.type !== 'assistant/message') return ''
  return event.data.message.content
    .filter((block): block is { type: 'text'; text: string } =>
      block.type === 'text' && typeof (block as { text?: unknown }).text === 'string')
    .map(block => block.text)
    .join('')
}

function digestText(value: string): string {
  return createHash('sha256').update(value).digest('hex')
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

function sleep(ms: number): Promise<void> {
  return new Promise(resolve => setTimeout(resolve, ms))
}
