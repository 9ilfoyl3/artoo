import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Github, Star } from 'lucide-react'

const GITHUB_URL = 'https://github.com/9ilfoyl3/artoo'

interface SiteNavProps {
  active?: 'docs'
  className?: string
}

export default function SiteNav({ active, className = '' }: SiteNavProps) {
  const [stars, setStars] = useState<number | null>(null)

  useEffect(() => {
    const repo = GITHUB_URL.replace('https://github.com/', '')
    fetch(`https://api.github.com/repos/${repo}`)
      .then((response) => (response.ok ? response.json() : null))
      .then((data) => {
        if (data && typeof data.stargazers_count === 'number') {
          setStars(data.stargazers_count)
        }
      })
      .catch(() => {})
  }, [])

  return (
    <nav className={`z-50 border-b border-white/10 bg-white/2 backdrop-blur-xs ${className}`}>
      <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-6">
        <div className="flex items-center gap-2">
          <Link
            to="/landing"
            className="rounded-lg font-serif text-xl font-semibold tracking-tight text-white outline-none focus-visible:ring-2 focus-visible:ring-white/30"
          >
            Artoo
          </Link>
          <Link
            to="/docs"
            aria-current={active === 'docs' ? 'page' : undefined}
            className={`inline-flex h-10 items-center rounded-full px-3 text-sm font-medium transition-colors ${
              active === 'docs'
                ? 'text-white'
                : 'text-white/65 hover:text-white'
            }`}
          >
            Docs
          </Link>
        </div>
        <a
          href={GITHUB_URL}
          target="_blank"
          rel="noreferrer"
          className="inline-flex h-10 items-center justify-center gap-2 rounded-full border border-white/20 bg-white/8 px-4 text-sm font-medium text-white backdrop-blur-md transition-colors hover:bg-white/15"
        >
          <Github className="h-4 w-4" />
          <span className="hidden sm:inline">Star on GitHub</span>
          {stars !== null && (
            <span className="ml-0.5 flex items-center gap-1 rounded-full bg-white/10 px-2 py-0.5 text-xs sm:ml-1">
              <Star className="h-3 w-3 fill-current text-yellow-400" />
              {stars >= 1000 ? `${(stars / 1000).toFixed(1)}k` : stars}
            </span>
          )}
        </a>
      </div>
    </nav>
  )
}
