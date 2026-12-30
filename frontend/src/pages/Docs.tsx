import { useMemo } from 'react'
import { Navigate, useNavigate, useParams } from 'react-router-dom'
import {
  ArrowLeft,
  ArrowRight,
  BookOpen,
  BrainCircuit,
  Database,
  PanelLeft,
  Rocket,
  ShieldCheck,
  X,
} from 'lucide-react'
import { Streamdown } from 'streamdown'
import { cjk } from '@streamdown/cjk'
import { useReducedMotion } from 'motion/react'
import { Button, ButtonLink } from '@/components/motion/button'
import {
  AnimatedSidebar,
  AnimatedSidebarClose,
  AnimatedSidebarContent,
  AnimatedSidebarGroup,
  AnimatedSidebarGroupContent,
  AnimatedSidebarGroupLabel,
  AnimatedSidebarHeader,
  AnimatedSidebarInset,
  AnimatedSidebarMenu,
  AnimatedSidebarMenuButton,
  AnimatedSidebarMenuItem,
  AnimatedSidebarProvider,
  AnimatedSidebarRail,
  AnimatedSidebarTrigger,
} from '@/components/motion/animated-sidebar'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/motion/card'
import { DOCS, DOC_GROUPS, type DocEntry } from '@/content/docs'
import SiteNav from '@/components/SiteNav'

const START_LINKS = [
  {
    slug: 'agent',
    title: 'ReAct Agent',
    description: '理解 Agent 如何规划、调用工具、观察结果并决定继续或提交。',
    icon: BrainCircuit,
  },
  {
    slug: 'retrieval',
    title: '检索与证据',
    description: '查看四路召回、事件图谱、后处理链与引用如何汇成证据。',
    icon: Database,
  },
  {
    slug: 'deployment',
    title: '部署与安全',
    description: '了解运行拓扑、离线部署、模型路由、权限与容错边界。',
    icon: Rocket,
  },
] as const

const DOC_ICONS: Record<string, typeof BookOpen> = {
  introduction: BookOpen,
  quickstart: Rocket,
  agent: BrainCircuit,
  retrieval: Database,
  deployment: ShieldCheck,
}

const MARKDOWN_CLASS = [
  'docs-markdown max-w-none text-[15px] leading-8 text-foreground/78',
  '[&_h2]:mt-10 [&_h2]:scroll-mt-24 [&_h2]:text-2xl [&_h2]:font-semibold [&_h2]:tracking-[-0.02em] [&_h2]:text-foreground',
  '[&_h2:first-child]:mt-0',
  '[&_h3]:mt-7 [&_h3]:text-lg [&_h3]:font-semibold [&_h3]:text-foreground',
  '[&_p]:my-4 [&_p]:leading-8',
  '[&_ul]:my-4 [&_ul]:list-disc [&_ul]:space-y-2 [&_ul]:pl-6',
  '[&_ol]:my-4 [&_ol]:list-decimal [&_ol]:space-y-2 [&_ol]:pl-6',
  '[&_li]:pl-1 [&_strong]:font-semibold [&_strong]:text-foreground',
  '[&_a]:text-primary [&_a]:underline [&_a]:underline-offset-4',
  '[&_blockquote]:my-6 [&_blockquote]:border-l-2 [&_blockquote]:border-primary/50 [&_blockquote]:pl-4 [&_blockquote]:text-muted-foreground',
  '[&_code]:rounded [&_code]:bg-muted [&_code]:px-1.5 [&_code]:py-0.5 [&_code]:font-mono [&_code]:text-[0.9em]',
  '[&_pre]:my-5 [&_pre]:overflow-x-auto [&_pre]:rounded-2xl',
  '[&_table]:my-5 [&_table]:w-full [&_table]:border-collapse [&_table]:text-sm',
  '[&_th]:border-b [&_th]:border-border [&_th]:px-3 [&_th]:py-2 [&_th]:text-left [&_th]:font-medium [&_th]:text-foreground',
  '[&_td]:border-b [&_td]:border-border/60 [&_td]:px-3 [&_td]:py-2',
  '[&_hr]:my-10 [&_hr]:border-border',
].join(' ')

function docHref(doc: DocEntry) {
  return doc.slug === 'introduction' ? '/docs' : `/docs/${doc.slug}`
}

function extractHeadings(content: string) {
  return Array.from(content.matchAll(/^##\s+(.+)$/gm), (match) => match[1].trim())
}

export default function Docs() {
  const { slug } = useParams<{ slug?: string }>()
  const navigate = useNavigate()
  const reduceMotion = useReducedMotion() ?? false
  const active = DOCS.find((doc) => doc.slug === slug) ?? DOCS[0]
  const headings = useMemo(() => extractHeadings(active.content), [active.content])

  if (slug && !DOCS.some((doc) => doc.slug === slug)) {
    return <Navigate to="/docs" replace />
  }

  const currentIndex = DOCS.findIndex((doc) => doc.slug === active.slug)
  const previous = currentIndex > 0 ? DOCS[currentIndex - 1] : null
  const next = currentIndex < DOCS.length - 1 ? DOCS[currentIndex + 1] : null

  const openDoc = (docSlug: string) => {
    navigate(docSlug === 'introduction' ? '/docs' : `/docs/${docSlug}`)
    window.scrollTo({ top: 0, behavior: reduceMotion ? 'auto' : 'smooth' })
  }

  const scrollToHeading = (text: string) => {
    const heading = Array.from(document.querySelectorAll('article h2')).find(
      (element) => element.textContent?.trim() === text
    )
    heading?.scrollIntoView({
      behavior: reduceMotion ? 'auto' : 'smooth',
      block: 'start',
    })
  }

  return (
    <div className="dark min-h-svh bg-[#070708] text-foreground">
      <SiteNav active="docs" className="sticky top-0" />

      <AnimatedSidebarProvider
        className="mx-auto min-h-[calc(100svh-4rem)] w-full max-w-[1440px] bg-[#070708] px-4 sm:px-6"
        style={{
          '--sidebar-width': '15rem',
          '--sidebar-width-icon': '3.75rem',
          '--sidebar-width-mobile': '17rem',
        }}
      >
        <AnimatedSidebar
          ariaLabel="Artoo Docs navigation"
          collapsible="icon"
          className="dark border-transparent bg-[#070708] shadow-none"
          panelClassName="top-16 h-[calc(100svh-4rem)] border-r-0 bg-transparent"
        >
          <AnimatedSidebarHeader className="flex-row items-center justify-between px-4 pb-1 pt-4 md:hidden">
            <span className="text-sm font-medium text-foreground">文档目录</span>
            <AnimatedSidebarClose className="text-muted-foreground hover:bg-muted">
              <X className="size-4" strokeWidth={1.8} />
            </AnimatedSidebarClose>
          </AnimatedSidebarHeader>

          <AnimatedSidebarContent className="px-3 pb-4 pt-5">
            {DOC_GROUPS.map((group) => (
              <AnimatedSidebarGroup key={group} className="px-0 py-1">
                <AnimatedSidebarGroupLabel className="px-3">
                  {group}
                </AnimatedSidebarGroupLabel>
                <AnimatedSidebarGroupContent>
                  <AnimatedSidebarMenu
                    hoverPillClassName="rounded-full bg-muted/55"
                    hoverPillContainerClassName="inset-y-0 h-auto"
                  >
                    {DOCS.filter((doc) => doc.group === group).map((doc) => {
                      const Icon = DOC_ICONS[doc.slug] ?? BookOpen
                      return (
                        <AnimatedSidebarMenuItem key={doc.slug}>
                          <AnimatedSidebarMenuButton
                            icon={<Icon className="size-4" strokeWidth={1.7} />}
                            isActive={doc.slug === active.slug}
                            onSelect={() => openDoc(doc.slug)}
                          >
                            {doc.title}
                          </AnimatedSidebarMenuButton>
                        </AnimatedSidebarMenuItem>
                      )
                    })}
                  </AnimatedSidebarMenu>
                </AnimatedSidebarGroupContent>
              </AnimatedSidebarGroup>
            ))}
          </AnimatedSidebarContent>
          <AnimatedSidebarRail />
        </AnimatedSidebar>

        <AnimatedSidebarInset className="min-h-0 min-w-0 bg-[#070708]">
          <div className="mx-auto flex w-full max-w-[1160px] gap-8 px-4 py-6 sm:px-6">
            <div className="min-w-0 flex-1">
              <div className="mb-5 flex items-center gap-2 md:hidden">
                <AnimatedSidebarTrigger
                  aria-label="打开文档目录"
                  className="border border-border text-muted-foreground hover:bg-muted"
                >
                  <PanelLeft className="size-4" strokeWidth={1.8} />
                </AnimatedSidebarTrigger>
                <span className="text-sm text-muted-foreground">文档目录</span>
              </div>

              <article className="min-w-0">
                <div className="mb-8 border-b border-border pb-8">
                  <div className="mb-3 flex items-center gap-2 text-xs text-muted-foreground">
                    <span>Docs</span>
                    <span>/</span>
                    <span>{active.group}</span>
                  </div>
                  <h1 className="text-balance text-4xl font-semibold tracking-[-0.035em] sm:text-5xl">
                    {active.title}
                  </h1>
                  <p className="mt-4 max-w-2xl text-base leading-8 text-muted-foreground">
                    {active.summary}
                  </p>
                  <p className="mt-3 text-xs text-muted-foreground">
                    约 {active.readingMinutes} 分钟阅读
                  </p>
                </div>

                {active.slug === 'introduction' ? (
                  <section className="mb-10">
                    <div className="grid gap-3 md:grid-cols-3">
                      {START_LINKS.map((item) => {
                        const Icon = item.icon
                        return (
                          <Card
                            key={item.slug}
                            variant="muted"
                            size="compact"
                            className="flex flex-col"
                          >
                            <CardHeader>
                              <span className="mb-2 inline-flex size-9 items-center justify-center text-primary">
                                <Icon className="size-5" strokeWidth={1.7} />
                              </span>
                              <CardTitle as="h2">{item.title}</CardTitle>
                              <CardDescription>{item.description}</CardDescription>
                            </CardHeader>
                            <CardContent className="mt-auto">
                              <ButtonLink
                                href={`/docs/${item.slug}`}
                                variant="ghost"
                                size="sm"
                                onClick={(event) => {
                                  event.preventDefault()
                                  openDoc(item.slug)
                                }}
                                className="-ml-3 gap-1.5"
                              >
                                阅读指南
                                <ArrowRight className="size-3.5" strokeWidth={1.8} />
                              </ButtonLink>
                            </CardContent>
                          </Card>
                        )
                      })}
                    </div>
                  </section>
                ) : null}

                <div className={MARKDOWN_CLASS}>
                  <Streamdown mode="static" plugins={{ cjk }}>
                    {active.content}
                  </Streamdown>
                </div>

                <div className="mt-14 grid gap-3 border-t border-border pt-8 sm:grid-cols-2">
                  {previous ? (
                    <Card variant="muted" size="compact">
                      <CardContent className="py-4">
                        <ButtonLink
                          href={docHref(previous)}
                          variant="ghost"
                          size="sm"
                          onClick={(event) => {
                            event.preventDefault()
                            openDoc(previous.slug)
                          }}
                          className="h-auto w-full justify-start px-0 py-1 text-left"
                        >
                          <ArrowLeft className="size-4 shrink-0" strokeWidth={1.8} />
                          <span>
                            <span className="block text-[11px] font-normal text-muted-foreground">
                              上一篇
                            </span>
                            <span className="mt-0.5 block text-sm text-foreground">
                              {previous.title}
                            </span>
                          </span>
                        </ButtonLink>
                      </CardContent>
                    </Card>
                  ) : (
                    <span />
                  )}
                  {next ? (
                    <Card variant="muted" size="compact">
                      <CardContent className="py-4">
                        <ButtonLink
                          href={docHref(next)}
                          variant="ghost"
                          size="sm"
                          onClick={(event) => {
                            event.preventDefault()
                            openDoc(next.slug)
                          }}
                          className="h-auto w-full justify-end px-0 py-1 text-right"
                        >
                          <span>
                            <span className="block text-[11px] font-normal text-muted-foreground">
                              下一篇
                            </span>
                            <span className="mt-0.5 block text-sm text-foreground">
                              {next.title}
                            </span>
                          </span>
                          <ArrowRight className="size-4 shrink-0" strokeWidth={1.8} />
                        </ButtonLink>
                      </CardContent>
                    </Card>
                  ) : null}
                </div>
              </article>
            </div>

            <aside className="hidden w-[200px] shrink-0 xl:block">
              {headings.length > 0 ? (
                <div className="sticky top-24">
                  <p className="mb-3 text-[11px] font-medium uppercase tracking-[0.16em] text-muted-foreground">
                    On this page
                  </p>
                  <nav className="space-y-1">
                    {headings.map((heading) => (
                      <Button
                        key={heading}
                        type="button"
                        variant="ghost"
                        size="sm"
                        onClick={() => scrollToHeading(heading)}
                        className="h-auto w-full justify-start px-2 py-1.5 text-left text-xs leading-5"
                      >
                        {heading}
                      </Button>
                    ))}
                  </nav>
                </div>
              ) : null}
            </aside>
          </div>
        </AnimatedSidebarInset>
      </AnimatedSidebarProvider>
    </div>
  )
}
