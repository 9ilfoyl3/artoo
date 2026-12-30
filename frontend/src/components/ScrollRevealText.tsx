import { useEffect, useRef, useState } from 'react'
import { motion, useScroll, useTransform, type MotionValue } from 'motion/react'

interface ScrollRevealTextProps {
  text: string
  className?: string
}

function usePrefersReducedMotion() {
  const [reduceMotion, setReduceMotion] = useState(
    () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
  )

  useEffect(() => {
    const preference = window.matchMedia?.('(prefers-reduced-motion: reduce)')
    const handleChange = () => setReduceMotion(preference?.matches ?? false)
    preference?.addEventListener?.('change', handleChange)
    return () => preference?.removeEventListener?.('change', handleChange)
  }, [])

  return reduceMotion
}

function RevealCharacter({
  character,
  index,
  total,
  progress,
  reduceMotion,
}: {
  character: string
  index: number
  total: number
  progress: MotionValue<number>
  reduceMotion: boolean
}) {
  const start = index / (total + 4)
  const end = (index + 1) / (total + 4)
  const color = useTransform(
    progress,
    [start, end],
    ['rgba(255, 255, 255, 0.22)', 'rgba(255, 255, 255, 1)']
  )

  return (
    <motion.span
      aria-hidden="true"
      className="inline-block whitespace-pre"
      style={{ color: reduceMotion ? 'rgba(255, 255, 255, 1)' : color }}
    >
      {character}
    </motion.span>
  )
}

export default function ScrollRevealText({ text, className = '' }: ScrollRevealTextProps) {
  const sectionRef = useRef<HTMLDivElement | null>(null)
  const reduceMotion = usePrefersReducedMotion()
  const { scrollYProgress } = useScroll({
    target: sectionRef,
    offset: ['start start', 'end end'],
  })
  const characters = Array.from(text)

  return (
    <div ref={sectionRef} className="relative h-[200svh] bg-[#070708]">
      <div className="sticky top-0 flex h-svh items-center justify-center px-6">
        <p
          aria-label={text}
          className={`max-w-5xl text-balance text-center text-[clamp(2rem,4.2vw,4.25rem)] font-medium leading-[1.35] tracking-[-0.035em] sm:leading-[1.25] ${className}`}
        >
          {characters.map((character, index) => (
            <RevealCharacter
              key={index}
              character={character}
              index={index}
              total={characters.length}
              progress={scrollYProgress}
              reduceMotion={reduceMotion}
            />
          ))}
        </p>
      </div>
    </div>
  )
}
