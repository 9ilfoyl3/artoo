import MagicBento, { type BentoCardData } from '@/components/reactbits/MagicBento'

const AGENT_BENTO_CARDS: BentoCardData[] = [
  {
    label: 'Context Engineering',
    title: '长任务里的记忆与压缩',
    description:
      '会话历史、附件与压缩 checkpoint 维持当前任务的连续性；Usage 追踪、LLM 摘要合并和分组截断让长上下文不超窗。',
    tags: ['Usage 追踪', '摘要合并', '会话附件'],
    spanClass: 'lg:col-start-1 lg:col-span-2 lg:row-start-1',
  },
  {
    label: 'Long-running Execution',
    title: '规划、并行工具与证据闭环',
    description:
      'ReAct 先判断任务、规划步骤，再并行执行只读工具并观察结果；Progressive RAG 确保结论落在可回溯的证据上，而不是固定流水线。',
    tags: ['ReAct', '并行只读工具', 'Progressive RAG'],
    spanClass: 'lg:col-start-3 lg:col-span-2 lg:row-start-1 lg:row-span-2',
  },
  {
    label: 'Skills · MCP · Tools',
    title: '技能与工具生态',
    description:
      '标准 Agent Skills、MCP Client/Server 与内置知识工具按需加载，无需侵入核心代码即可扩展工作流。',
    tags: ['Skills', 'MCP', '内置工具'],
    spanClass: 'lg:col-start-1 lg:row-start-2 lg:row-span-3',
  },
  {
    label: 'AIO Sandbox',
    title: '带文件系统的沙箱',
    description:
      '隔离工作区读写文件、运行命令并沉淀产物。',
    tags: ['bash', '产物'],
    spanClass: 'lg:col-start-2 lg:row-start-2',
  },
  {
    label: 'Flexible Routing',
    title: '多模型与多服务',
    description:
      '任意 OpenAI 兼容 LLM 与 Ollama，自由切换 Embedding、Rerank、OCR、ASR；模型能力通过 HTTP 解耦。',
    tags: ['OpenAI 兼容', 'Ollama'],
    spanClass: 'lg:col-start-2 lg:col-span-2 lg:row-start-3 lg:row-span-2',
  },
  {
    label: 'MIT · Self-hosted',
    title: '开源可控',
    description:
      'MIT 协议、完整 Web UI 与 Open API，支持 Docker 和内网离线部署；数据和模型服务都留在自己的边界内。',
    tags: ['MIT', '私有化部署'],
    spanClass: 'lg:col-start-4 lg:row-start-3 lg:row-span-2',
  },
]

export default function AgentBento() {
  return (
    <section id="agent-capabilities" className="relative mx-auto max-w-6xl px-6 py-24">
      <div className="mb-14 text-center">
        <h2 className="text-balance text-3xl font-semibold tracking-[-0.035em] sm:text-4xl">
          Agent 是内核，
          <span className="text-white/38">其他能力围绕它协同。</span>
        </h2>
        <p className="mx-auto mt-4 max-w-2xl text-base leading-8 text-white/52">
          不是更大的提示词，而是一套能判断、会行动、可核验的运行时。
        </p>
      </div>

      <MagicBento
        cards={AGENT_BENTO_CARDS}
        glowColor="var(--primary)"
        enableTilt
        enableMagnetism
        enableStars
        enableSpotlight
        enableBorderGlow
        clickEffect
      />
    </section>
  )
}
