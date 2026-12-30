import agent from './agent.md?raw'
import deployment from './deployment.md?raw'
import introduction from './introduction.md?raw'
import quickstart from './quickstart.md?raw'
import retrieval from './retrieval.md?raw'

export interface DocEntry {
  slug: string
  title: string
  summary: string
  group: string
  readingMinutes: number
  content: string
}

export const DOCS: DocEntry[] = [
  {
    slug: 'introduction',
    title: '概览',
    summary: '了解 Artoo 的定位、核心链路与当前能力边界。',
    group: '开始',
    readingMinutes: 4,
    content: introduction,
  },
  {
    slug: 'quickstart',
    title: '快速开始',
    summary: '从本地基础设施、模型配置到第一次可追溯问答。',
    group: '开始',
    readingMinutes: 5,
    content: quickstart,
  },
  {
    slug: 'agent',
    title: 'ReAct Agent',
    summary: '规划、工具调用、观察、Skills、上下文与降级。',
    group: '核心能力',
    readingMinutes: 6,
    content: agent,
  },
  {
    slug: 'retrieval',
    title: '检索与证据',
    summary: '四路召回、事件图谱、后处理链与会话附件。',
    group: '核心能力',
    readingMinutes: 6,
    content: retrieval,
  },
  {
    slug: 'deployment',
    title: '部署与安全',
    summary: '运行拓扑、离线部署、模型路由、权限与容错。',
    group: '部署',
    readingMinutes: 5,
    content: deployment,
  },
]

export const DOC_GROUPS = Array.from(new Set(DOCS.map((doc) => doc.group)))
