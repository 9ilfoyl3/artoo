import { useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion, useInView, useReducedMotion } from 'motion/react'
import {
  BrainCircuit,
  Check,
  CircleDot,
  Eye,
  FileSpreadsheet,
  PackageCheck,
  Wrench,
} from 'lucide-react'
import { EASE_OUT } from '@/lib/ease'

type Stage = 0 | 1 | 2 | 3 | 4 | 5
type TraceKind = 'think' | 'act' | 'observe' | 'deliver'

interface ToolCall {
  name: string
  detail: string
  meta: string
}

interface TraceEvent {
  at: Stage
  kind: TraceKind
  title: string
  note?: string
  calls?: ToolCall[]
}

const PHASES = ['规划', '取证', '执行', '交付'] as const

const TRACE_EVENTS: TraceEvent[] = [
  {
    at: 1,
    kind: 'think',
    title: '先确认材料范围，再定位需要对比的付款条款。',
    note: 'todo_write · 3 个检查项',
  },
  {
    at: 2,
    kind: 'act',
    title: '并行启动三项只读调用，同时维护任务清单。',
    calls: [
      {
        name: 'list_documents',
        detail: '定位 2 份协议与 1 份成本表',
        meta: '3 documents',
      },
      {
        name: 'search_knowledge',
        detail: 'hybrid · Dense / Sparse / BM25 / Graph',
        meta: '12 evidence',
      },
      {
        name: 'read_skill',
        detail: 'contract-review',
        meta: 'progressive disclosure',
      },
    ],
  },
  {
    at: 3,
    kind: 'observe',
    title: '付款周期和年度上限发生变化，但成本影响还缺数据。',
    note: '决定继续执行，不提前作答',
  },
  {
    at: 4,
    kind: 'act',
    title: '调用沙箱计算影响，并生成可交付的差异清单。',
    calls: [
      {
        name: 'bash',
        detail: 'python generate_review.py',
        meta: 'outputs/续约条款差异审查.xlsx',
      },
    ],
  },
  {
    at: 5,
    kind: 'deliver',
    title: '发布产物，再提交带引用的最终结论。',
    calls: [
      {
        name: 'present_files',
        detail: '续约条款差异审查.xlsx',
        meta: 'artifact · v1',
      },
    ],
  },
]

const ICONS: Record<TraceKind, typeof BrainCircuit> = {
  think: BrainCircuit,
  act: Wrench,
  observe: Eye,
  deliver: PackageCheck,
}

function TraceItem({
  event,
  visible,
  reduceMotion,
}: {
  event: TraceEvent
  visible: boolean
  reduceMotion: boolean
}) {
  const Icon = ICONS[event.kind]

  return (
    <AnimatePresence initial={false}>
      {visible ? (
        <motion.div
          initial={reduceMotion ? false : { opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.38, ease: EASE_OUT }}
          className="relative pl-10"
        >
          <span className="absolute left-0 top-0 flex size-7 items-center justify-center bg-[#0a0d14] text-[var(--chart-3)]">
            <Icon className="size-3.5" strokeWidth={1.8} />
          </span>
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="font-mono text-[11px] uppercase tracking-[0.18em] text-[var(--chart-3)]">
              {event.kind}
            </span>
            {event.note ? <span className="text-xs text-white/55">{event.note}</span> : null}
          </div>
          <p className="mt-1.5 text-sm leading-6 text-white/82">{event.title}</p>
          {event.calls ? (
            <div
              className={
                event.calls.length > 1
                  ? 'mt-3 grid gap-2 sm:grid-cols-3'
                  : 'mt-3 rounded-xl bg-white/[0.03] px-3 py-2.5'
              }
            >
              {event.calls.map((call) => (
                <div
                  key={call.name}
                  className={
                    event.calls && event.calls.length > 1
                      ? 'rounded-xl bg-white/[0.03] px-3 py-3'
                      : ''
                  }
                >
                  <div className="flex items-center justify-between gap-3">
                    <code className="font-mono text-[11px] text-white/78">{call.name}</code>
                    <span className="shrink-0 font-mono text-[11px] text-[var(--chart-3)]">
                      {call.meta}
                    </span>
                  </div>
                  <p className="mt-1.5 text-xs leading-5 text-white/56">{call.detail}</p>
                </div>
              ))}
            </div>
          ) : null}
        </motion.div>
      ) : null}
    </AnimatePresence>
  )
}

function OutputPanel({
  stage,
  reduceMotion,
}: {
  stage: Stage
  reduceMotion: boolean
}) {
  const pendingLabels = [
    '正在理解任务',
    '正在规划检索路径',
    '正在并行取证',
    '正在深读与执行',
    '正在整理并发布产物',
  ]
  const waiting = stage < 5

  return (
    <div className="relative flex min-h-[560px] flex-col overflow-hidden rounded-[28px] border border-white/8 bg-[#0b0f17]/72 p-5 sm:p-6">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0"
        style={{
          background:
            'radial-gradient(70% 55% at 80% 0%, color-mix(in srgb, var(--primary) 16%, transparent), transparent 72%)',
        }}
      />
      <div className="relative flex items-center justify-between">
        <span className="text-xs font-medium uppercase tracking-[0.18em] text-white/55">
          Output
        </span>
        <span className="rounded-full bg-white/[0.05] px-2.5 py-1 font-mono text-[11px] text-white/52">
          SIMULATED
        </span>
      </div>

      <AnimatePresence mode="wait">
        {waiting ? (
          <motion.div
            key="pending"
            initial={reduceMotion ? false : { opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={reduceMotion ? undefined : { opacity: 0, y: -6 }}
            transition={{ duration: 0.25, ease: EASE_OUT }}
            className="relative flex flex-1 flex-col items-center justify-center text-center"
          >
            <span className="relative flex size-16 items-center justify-center rounded-full border border-primary/20 bg-primary/8">
              <span className="absolute inset-2 rounded-full border border-primary/15" />
              <CircleDot className="size-5 text-primary" strokeWidth={1.7} />
            </span>
            <p className="mt-6 font-serif text-3xl text-white/86">证据正在归位。</p>
            <p className="mt-3 text-sm text-white/58">
              {pendingLabels[Math.min(stage, pendingLabels.length - 1)]}
            </p>
          </motion.div>
        ) : (
          <motion.div
            key="answer"
            initial={reduceMotion ? false : { opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.42, ease: EASE_OUT }}
            className="relative flex flex-1 flex-col pt-8"
          >
            <div className="flex items-center gap-2 text-xs text-[var(--chart-3)]">
              <span className="flex size-5 items-center justify-center rounded-full bg-primary/12">
                <Check className="size-3" strokeWidth={2} />
              </span>
              引用与产物已核对
            </div>
            <h3 className="mt-5 font-serif text-4xl leading-[1.12] tracking-[-0.03em] text-white">
              付款条款发生变化，
              <span className="text-white/42">两项例外需要确认。</span>
            </h3>
            <p className="mt-5 text-sm leading-7 text-white/58">
              付款周期由 45 天延长至 60 天，年度采购上限由 ¥860 万提高到 ¥930 万。
            </p>
            <div className="mt-5 flex flex-wrap gap-2">
              {['续约协议 V4 §4.2', '补充协议 §2.1', '成本表 · 行 18'].map((source) => (
                <span
                  key={source}
                  className="rounded-full border border-[var(--chart-3)]/20 bg-[var(--chart-3)]/7 px-3 py-1 text-[11px] text-[var(--chart-3)]"
                >
                  {source}
                </span>
              ))}
            </div>

            <div className="mt-auto pt-10">
              <div className="rounded-2xl bg-white/[0.04] p-4">
                <div className="flex items-center gap-3">
                  <span className="flex size-11 items-center justify-center rounded-xl bg-primary/10 text-primary">
                    <FileSpreadsheet className="size-5" strokeWidth={1.7} />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium text-white/88">
                      续约条款差异审查.xlsx
                    </span>
                    <span className="mt-1 block text-xs text-white/56">XLSX · 18 KB · v1</span>
                  </span>
                </div>
                <div className="mt-4 flex items-center justify-between border-t border-white/6 pt-3 text-xs">
                  <span className="text-white/56">3 个来源 · 5 条证据</span>
                  <span className="text-[var(--chart-3)]">已发布</span>
                </div>
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}

export default function AgentDemo() {
  const sectionRef = useRef<HTMLElement | null>(null)
  const inView = useInView(sectionRef, { once: true, amount: 0.2 })
  const reduceMotion = useReducedMotion() ?? false
  const [stage, setStage] = useState<Stage>(0)

  useEffect(() => {
    if (!inView) return undefined
    if (reduceMotion) {
      setStage(5)
      return undefined
    }

    setStage(0)
    const delays = [500, 900, 1050, 1100, 1000]
    let elapsed = 0
    const timers = delays.map((delay, index) => {
      elapsed += delay
      return window.setTimeout(() => setStage((index + 1) as Stage), elapsed)
    })
    return () => timers.forEach((timer) => window.clearTimeout(timer))
  }, [inView, reduceMotion])

  const activePhase = stage === 0 ? -1 : Math.min(stage - 1, PHASES.length)
  const progress = Math.min(1, stage / 5)

  return (
    <section
      ref={sectionRef}
      id="agent-demo"
      className="relative overflow-hidden border-t border-white/5 bg-[#070708] py-24 sm:py-28 lg:py-32"
    >
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0"
        style={{
          background:
            'radial-gradient(52% 48% at 76% 8%, color-mix(in srgb, var(--primary) 12%, transparent), transparent 74%)',
        }}
      />
      <div className="relative mx-auto max-w-7xl px-6">
        <motion.div
          initial={reduceMotion ? false : { opacity: 0, y: 24 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true, amount: 0.35 }}
          transition={{ duration: 0.6, ease: EASE_OUT }}
          className="max-w-4xl"
        >
          <h2 className="text-balance text-4xl font-semibold tracking-[-0.04em] sm:text-5xl lg:text-6xl">
            会回答，
            <span className="text-white/38">也会决定下一步。</span>
          </h2>
          <p className="mt-5 max-w-2xl text-base leading-8 text-white/52">
            从理解任务、选择工具到观察结果、决定是否继续，Artoo 用可审计的 ReAct
            循环完成一次真实任务。
          </p>
        </motion.div>

        <div className="mt-12 grid gap-4 lg:grid-cols-[minmax(0,1.35fr)_minmax(340px,0.65fr)]">
          <motion.div
            initial={reduceMotion ? false : { opacity: 0, y: 28 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true, amount: 0.2 }}
            transition={{ duration: 0.62, delay: 0.08, ease: EASE_OUT }}
            className="overflow-hidden rounded-[28px] border border-white/8 bg-[#0a0d14]/78"
          >
            <div className="flex items-center justify-between border-b border-white/6 px-5 py-4 sm:px-6">
              <span className="text-sm font-medium text-white/82">运行轨迹</span>
              <span className="font-mono text-[11px] text-white/50">run_04f2 · 模拟会话</span>
            </div>

            <div className="p-5 sm:p-6">
              <div className="rounded-2xl bg-white/[0.035] px-4 py-4">
                <div className="flex items-center justify-between text-[11px] uppercase tracking-[0.18em] text-white/50">
                  <span>Task</span>
                  <span>用户输入</span>
                </div>
                <p className="mt-2 text-[15px] leading-7 text-white/82">
                  对比《供应商续约协议 V4》与《补充协议》，核出付款条款变化，并生成成本影响清单。
                </p>
              </div>

              <div className="mt-7">
                <div className="relative h-px bg-white/8">
                  <motion.span
                    className="absolute inset-y-0 left-0 w-full origin-left bg-linear-to-r from-primary via-[var(--chart-2)] to-[var(--chart-3)]"
                    animate={{ scaleX: progress }}
                    transition={{ duration: reduceMotion ? 0 : 0.45, ease: EASE_OUT }}
                  />
                </div>
                <div className="mt-3 grid grid-cols-4 gap-2">
                  {PHASES.map((phase, index) => {
                    const complete = index < activePhase || stage === 5
                    const active = stage < 5 && index === activePhase
                    return (
                      <div
                        key={phase}
                        className={`text-xs ${
                          complete
                            ? 'text-white/72'
                            : active
                              ? 'font-medium text-[var(--chart-3)]'
                              : 'text-white/46'
                        }`}
                      >
                        {phase}
                      </div>
                    )
                  })}
                </div>
              </div>

              <div className="relative mt-7 space-y-6">
                <span
                  aria-hidden="true"
                  className="absolute bottom-3 left-[13px] top-3 w-px bg-linear-to-b from-primary/35 via-white/8 to-transparent"
                />
                {TRACE_EVENTS.map((event) => (
                  <TraceItem
                    key={event.at}
                    event={event}
                    visible={stage >= event.at}
                    reduceMotion={reduceMotion}
                  />
                ))}
              </div>
            </div>
          </motion.div>

          <motion.div
            initial={reduceMotion ? false : { opacity: 0, y: 28 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true, amount: 0.2 }}
            transition={{ duration: 0.62, delay: 0.14, ease: EASE_OUT }}
          >
            <OutputPanel stage={stage} reduceMotion={reduceMotion} />
          </motion.div>
        </div>
      </div>
    </section>
  )
}
