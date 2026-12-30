import { Link } from 'react-router-dom'
import {
  Github,
  ArrowRight,
  Workflow,
} from 'lucide-react'
import Heatwave from '@/components/reactbits/Heatwave'
import AgentDemo from '@/components/reactbits/AgentDemo'
import StarBorder from '@/components/reactbits/StarBorder'
import GradientText from '@/components/reactbits/GradientText'
import MagicBento, { type BentoCardData } from '@/components/reactbits/MagicBento'
import ScrollRevealText from '@/components/ScrollRevealText'
import SiteNav from '@/components/SiteNav'

// GitHub 仓库地址（按需替换为真实仓库）
const GITHUB_URL = 'https://github.com/9ilfoyl3/artoo'

// 能力 Magic Bento 卡片数据（DeerFlow 式错落布局，4列×4行铺满）
const BENTO_CARDS: BentoCardData[] = [
  {
    label: 'ReAct Agent',
    title: '真正的 ReAct Agent',
    description:
      '大模型在 Think → Act → Observe 循环中自主调用工具、分析结果、决定停止时机，而非固定流水线编排。',
    spanClass: 'lg:col-start-1 lg:col-span-2 lg:row-start-1',
  },
  {
    label: 'Knowledge Graph',
    title: '知识图谱增强检索',
    description:
      '文档入库后自动用 LLM 抽取实体与关系、归一化消歧并幂等写入 Neo4j；GraphRetriever 作为第四路并入混合检索，通过实体桥接召回纯向量召不回的关联内容，并以力导向图交互浏览、钻取邻居、溯源原文。可整体开关，故障时优雅降级、不影响主链路。',
    spanClass: 'lg:col-start-3 lg:col-span-2 lg:row-start-1 lg:row-span-2',
  },
  {
    label: 'Retrieval',
    title: '四路混合检索',
    description: 'Dense 语义 + Sparse 稀疏 + BM25 全文 + Graph 图谱并行召回，RRF 融合 + Rerank 精排 + MMR 去冗余 + 父块扩展。',
    spanClass: 'lg:col-start-1 lg:row-start-2',
  },
  {
    label: 'Evidence-First',
    title: 'Evidence-First 纪律',
    description: 'Progressive RAG 提示词强制"先检索、深读 chunk、再作答"，引用溯源、拒绝臆造。',
    spanClass: 'lg:col-start-2 lg:row-start-2',
  },
  {
    label: 'Tools & MCP',
    title: '可扩展工具生态',
    description:
      '内置知识检索、关键词匹配、深度阅读、附件阅读、网页搜索、思考、技能加载等工具，并支持接入远程 MCP Server，按需渐进式加载技能。',
    spanClass: 'lg:col-start-1 lg:col-span-2 lg:row-start-3 lg:row-span-2',
  },
  {
    label: 'Governance',
    title: '多租户与权限治理',
    description: '固定角色 + 归属轴 RBAC，知识库私有 / 组织可见 + 点对点共享，图谱数据按租户与 KB 硬隔离，超级管理员、邀请注册与审计日志。',
    spanClass: 'lg:col-start-3 lg:col-span-2 lg:row-start-3',
  },
  {
    label: 'Free & Open Source',
    title: '开源免费 · 私有可控',
    description:
      'MIT 协议开源，自托管、完全自主可控。所有 AI 推理通过 HTTP 调用外部服务，后端轻量，支持内网离线部署。',
    spanClass: 'lg:col-start-3 lg:col-span-2 lg:row-start-4',
  },
]

export default function Landing() {
  return (
    <div className="relative min-h-screen overflow-x-clip bg-[#070708] text-white">
      <SiteNav className="absolute inset-x-0 top-0" />

      {/* Hero 区 */}
      <section className="relative flex min-h-svh flex-col overflow-hidden px-6 pb-10 pt-24">
        {/* Heatwave 动态背景 */}
        <div className="absolute inset-0">
          <Heatwave
            colors={['#172a45', '#2f71e3', '#8fb3ff']}
            source="center"
            spread={4}
            stretch={1.2}
            fill={0}
            tilt={-6}
            spacing={2.1}
            heat={1.3}
            haze={0.44}
            grain={0.27}
            speed={0.4}
            shimmer={1.3}
          />
        </div>
        {/* 底部渐隐 */}
        <div className="absolute inset-x-0 bottom-0 h-40 bg-linear-to-t from-[#070708] to-transparent" />

        <div className="relative z-10 flex flex-1 items-center justify-center">
          <h1 className="font-serif text-[clamp(5.5rem,14vw,10rem)] font-bold leading-none tracking-[-0.06em] text-white drop-shadow-[0_4px_24px_rgba(0,0,0,0.35)]">
            Artoo
          </h1>
        </div>

        <div className="relative z-10 flex w-full flex-wrap items-center justify-center gap-3">
          <Link
            to="/login"
            className="group inline-flex h-12 items-center justify-center gap-2 rounded-full bg-white px-7 text-sm font-medium text-black shadow-lg transition-colors hover:bg-white/90"
          >
            开始使用
            <ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-1" />
          </Link>
        </div>
      </section>

      <ScrollRevealText text="让每一个复杂问题，都沿着可验证的证据，抵达值得信赖的答案。" />

      {/* Live Agent 演示 */}
      <AgentDemo />

      {/* 能力 + ReAct 循环（Magic Bento） */}
      <section className="relative mx-auto max-w-6xl px-6 py-24">
        <div className="mb-16 text-center">
          <p className="mb-3 flex items-center justify-center gap-2 text-sm font-medium uppercase tracking-widest text-primary">
            <Workflow className="h-4 w-4" />
            Core Capabilities
          </p>
          <h2 className="text-3xl font-semibold tracking-tight sm:text-4xl">
            为可追溯问答而生的能力栈
          </h2>
        </div>

        <MagicBento
          cards={BENTO_CARDS}
          glowColor="var(--primary)"
          enableTilt
          enableMagnetism
          enableStars
          enableSpotlight
          enableBorderGlow
          clickEffect
        />
      </section>

      {/* CTA：加入社群 */}
      <section className="relative px-6 py-16">
        <div className="mx-auto max-w-3xl text-center">
          <h2 className="text-3xl font-semibold tracking-tight sm:text-5xl">
            <GradientText
              animationSpeed={7}
              colors={['var(--primary)', 'var(--chart-2)', 'var(--chart-3)', 'var(--primary)']}
            >
              和我们一起共建
            </GradientText>
          </h2>
          <p className="mx-auto mt-6 max-w-xl text-white/55">
            欢迎提交 Issue 与 Pull Request，分享你的想法，一起打磨更强的 Agentic RAG。每一次贡献，都在让
            <span className="font-serif font-semibold"> Artoo </span>
            变得更好。
          </p>
          <div className="mt-10 flex flex-col items-center justify-center gap-4 sm:flex-row">
            <StarBorder
              as="a"
              href={GITHUB_URL}
              target="_blank"
              rel="noreferrer"
              color="var(--primary)"
              speed="5s"
            >
              <span className="flex items-center gap-2 font-medium">
                <Github className="h-5 w-5" />
                Contribute Now
              </span>
            </StarBorder>
          </div>
        </div>
      </section>

      {/* 页脚 */}
      <footer className="border-t border-white/5 px-6 py-10">
        <div className="mx-auto flex max-w-6xl flex-col items-center justify-between gap-4 text-sm text-white/40 sm:flex-row">
          <div className="flex items-center gap-2">
            <span className="font-serif font-semibold text-white/70">Artoo</span>
            <span>— ReAct Agent 驱动的 Agentic RAG 框架</span>
          </div>
          <div className="flex items-center gap-6">
            <a href={GITHUB_URL} target="_blank" rel="noreferrer" className="transition-colors hover:text-white">
              GitHub
            </a>
            <span>MIT License</span>
          </div>
        </div>
      </footer>
    </div>
  )
}
