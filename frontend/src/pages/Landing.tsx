import { Link } from 'react-router-dom'
import {
  Github,
  ArrowRight,
} from 'lucide-react'
import Heatwave from '@/components/reactbits/Heatwave'
import AgentDemo from '@/components/reactbits/AgentDemo'
import AgentBento from '@/components/AgentBento'
import StarBorder from '@/components/reactbits/StarBorder'
import GradientText from '@/components/reactbits/GradientText'
import ScrollRevealText from '@/components/ScrollRevealText'
import SiteNav from '@/components/SiteNav'

// GitHub 仓库地址（按需替换为真实仓库）
const GITHUB_URL = 'https://github.com/9ilfoyl3/artoo'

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

      <AgentBento />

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
