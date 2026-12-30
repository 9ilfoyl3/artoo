import type { CSSProperties } from 'react'
import './ComposerSnowfall.css'

interface Snowflake {
  left: number
  delay: number
  duration: number
  size: number
  drift: number
  opacity: number
}

type SnowflakeStyle = CSSProperties & {
  '--snowflake-left': string
  '--snowflake-delay': string
  '--snowflake-duration': string
  '--snowflake-size': string
  '--snowflake-drift': string
  '--snowflake-opacity': number
}

const SNOWFLAKES: Snowflake[] = [
  { left: 2, delay: -0.8, duration: 6.4, size: 2.4, drift: -14, opacity: 0.72 },
  { left: 5, delay: -3.4, duration: 7.0, size: 2.9, drift: -10, opacity: 0.8 },
  { left: 8, delay: -4.1, duration: 7.6, size: 3.4, drift: 8, opacity: 0.82 },
  { left: 11, delay: -6.0, duration: 8.2, size: 2.3, drift: 12, opacity: 0.68 },
  { left: 14, delay: -2.6, duration: 6.8, size: 2.0, drift: 12, opacity: 0.6 },
  { left: 18, delay: -1.8, duration: 6.1, size: 3.3, drift: 15, opacity: 0.82 },
  { left: 21, delay: -5.4, duration: 8.1, size: 3.8, drift: -10, opacity: 0.78 },
  { left: 24, delay: -4.8, duration: 7.5, size: 2.6, drift: -13, opacity: 0.72 },
  { left: 27, delay: -1.3, duration: 5.9, size: 2.2, drift: 16, opacity: 0.66 },
  { left: 31, delay: -0.6, duration: 6.7, size: 3.6, drift: 8, opacity: 0.8 },
  { left: 34, delay: -3.2, duration: 7.2, size: 2.8, drift: -8, opacity: 0.74 },
  { left: 37, delay: -5.9, duration: 8.4, size: 2.4, drift: -14, opacity: 0.67 },
  { left: 40, delay: -6.1, duration: 8.4, size: 3.2, drift: 14, opacity: 0.64 },
  { left: 43, delay: -2.2, duration: 6.5, size: 3.0, drift: 11, opacity: 0.78 },
  { left: 46, delay: -0.5, duration: 6.1, size: 2.1, drift: -12, opacity: 0.7 },
  { left: 49, delay: -4.0, duration: 7.9, size: 2.2, drift: -9, opacity: 0.66 },
  { left: 52, delay: -4.7, duration: 7.8, size: 3.6, drift: 9, opacity: 0.8 },
  { left: 55, delay: -7.1, duration: 8.7, size: 3.4, drift: 13, opacity: 0.72 },
  { left: 58, delay: -2.0, duration: 6.6, size: 2.5, drift: 15, opacity: 0.62 },
  { left: 61, delay: -3.6, duration: 7.0, size: 2.6, drift: -12, opacity: 0.76 },
  { left: 64, delay: -5.8, duration: 8.0, size: 3.0, drift: -16, opacity: 0.76 },
  { left: 70, delay: -1.7, duration: 6.2, size: 2.2, drift: 11, opacity: 0.68 },
  { left: 73, delay: -5.2, duration: 8.3, size: 3.1, drift: 10, opacity: 0.7 },
  { left: 76, delay: -3.8, duration: 7.3, size: 3.5, drift: -9, opacity: 0.82 },
  { left: 81, delay: -6.5, duration: 8.5, size: 2.3, drift: 13, opacity: 0.6 },
  { left: 84, delay: -2.5, duration: 6.8, size: 2.9, drift: -11, opacity: 0.8 },
  { left: 86, delay: -2.9, duration: 6.9, size: 2.8, drift: -13, opacity: 0.74 },
  { left: 91, delay: -4.3, duration: 7.5, size: 3.3, drift: 10, opacity: 0.78 },
  { left: 95, delay: -0.9, duration: 6.3, size: 2.1, drift: -15, opacity: 0.66 },
  { left: 98, delay: -5.1, duration: 8.2, size: 2.7, drift: 7, opacity: 0.72 },
]

const driftTopPath =
  'M18 12C30 10 46 10 64 8c25-3 41 0 68-1 36-2 58 0 94-1 36-2 62 2 101 1 42-2 78 1 118-1 43-2 77 2 119 1 38-2 71 1 112-1 40-2 74 2 115 1 40-2 72 1 114-1 34-1 58 2 77 6'
const driftPath =
  `${driftTopPath}C989 13 992 15 985 16 928 15 887 14 835 15c-56 1-99-1-149 0-57 1-104-1-158 0-52 1-102-1-153 0-57 1-101-1-153 0-51 1-97-1-143 1l-61-1C49 15 22 15 18 12Z`

interface ComposerSnowfallProps {
  centered?: boolean
}

function ComposerSnowfall({ centered = false }: ComposerSnowfallProps) {
  return (
    <div
      className={centered ? 'composer-snow composer-snow--title-reach' : 'composer-snow'}
      aria-hidden="true"
      data-testid="composer-snowfall"
    >
      <div className="composer-snow__falling">
        {SNOWFLAKES.map((flake, index) => {
          const style: SnowflakeStyle = {
            '--snowflake-left': `${flake.left}%`,
            '--snowflake-delay': `${flake.delay}s`,
            '--snowflake-duration': `${flake.duration * (centered ? 1.65 : 1)}s`,
            '--snowflake-size': `${flake.size}px`,
            '--snowflake-drift': `${flake.drift}px`,
            '--snowflake-opacity': flake.opacity,
          }
          return <span key={index} className="composer-snow__flake" style={style} />
        })}
      </div>

      <svg
        className="composer-snow__drift"
        viewBox="0 0 1000 18"
        preserveAspectRatio="none"
        focusable="false"
      >
        <path className="composer-snow__drift-base" d={driftPath} />
      </svg>
    </div>
  )
}

export default ComposerSnowfall
