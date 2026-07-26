import { useState } from 'react'
import { getInitials } from './initials'

/**
 * Circular team badge: renders `crest_url` when present, falling back to
 * the initials badge (missing crest, or the image failing to load — some
 * `crest_url` values point at logos API-Football no longer serves) shared
 * previously by Home/Partido/Equipo before crests were available.
 */
export function TeamCrest({
  crestUrl,
  name,
  className = '',
  decorative = false,
  padding = 'p-1.5',
  textColor = 'text-accent',
}: {
  crestUrl: string | null
  name: string
  className?: string
  /** Set when the name is already rendered as adjacent visible text, so the image shouldn't duplicate it in the accessible name. */
  decorative?: boolean
  /** Tailwind padding class for the image inside the circle; smaller badges need less padding to keep the logo legible. */
  padding?: string
  /** Tailwind text-color class for the initials fallback; callers on a light background should pass a dark color for contrast. */
  textColor?: string
}) {
  const [failed, setFailed] = useState(false)
  const showImage = crestUrl !== null && !failed

  return (
    <span
      aria-hidden={decorative || undefined}
      className={`flex shrink-0 items-center justify-center overflow-hidden rounded-full border border-border-strong font-display font-bold ${textColor} ${className}`}
    >
      {showImage ? (
        <img
          src={crestUrl}
          alt={decorative ? '' : name}
          className={`h-full w-full object-contain ${padding}`}
          onError={() => setFailed(true)}
        />
      ) : (
        getInitials(name)
      )}
    </span>
  )
}
