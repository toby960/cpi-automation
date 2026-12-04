/**
 * Original construction-themed vector art (no external images, no licensing questions).
 * Colours come from theme tokens, so every illustration works in light and dark mode.
 * All are decorative: aria-hidden, never the only carrier of information.
 */
import { useId } from 'react'

/** The product mark: a roof line over a door, safety-orange on navy. */
export function LogoMark({ className = 'size-8' }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden="true">
      <rect width="32" height="32" rx="8" fill="var(--color-ink-900)" />
      <path d="M8 23V13l8-5 8 5v10" fill="none" stroke="var(--color-accent-500)" strokeWidth="2.5" strokeLinejoin="round" />
      <path d="M13 23v-6h6v6" fill="none" stroke="#fff" strokeWidth="2.5" strokeLinejoin="round" />
    </svg>
  )
}

/** A faint blueprint grid with a minor and a major line spacing. Fills its parent. */
export function BlueprintGrid({ className = '', tone = 'light' }: { className?: string; tone?: 'light' | 'onDark' }) {
  const id = useId().replace(/:/g, '')
  const minor = tone === 'onDark' ? 'rgb(255 255 255 / 0.05)' : 'var(--color-brand-500)'
  const major = tone === 'onDark' ? 'rgb(255 255 255 / 0.09)' : 'var(--color-brand-500)'
  return (
    <svg className={`pointer-events-none absolute inset-0 h-full w-full ${className}`} aria-hidden="true">
      <defs>
        <pattern id={`${id}-minor`} width="16" height="16" patternUnits="userSpaceOnUse">
          <path d="M16 0H0V16" fill="none" stroke={minor} strokeOpacity={tone === 'onDark' ? 1 : 0.06} strokeWidth="1" />
        </pattern>
        <pattern id={`${id}-major`} width="80" height="80" patternUnits="userSpaceOnUse">
          <rect width="80" height="80" fill={`url(#${id}-minor)`} />
          <path d="M80 0H0V80" fill="none" stroke={major} strokeOpacity={tone === 'onDark' ? 1 : 0.1} strokeWidth="1" />
        </pattern>
      </defs>
      <rect width="100%" height="100%" fill={`url(#${id}-major)`} />
    </svg>
  )
}

/**
 * A construction skyline: buildings at different stages, two tower cranes, a hook load,
 * and dimension marks like a drawing sheet. Designed for dark (ink) backgrounds.
 */
export function SiteSkyline({ className = '' }: { className?: string }) {
  const line = 'rgb(255 255 255 / 0.55)'
  const faint = 'rgb(255 255 255 / 0.18)'
  const fill = 'rgb(255 255 255 / 0.06)'
  const accent = 'var(--color-accent-500)'
  return (
    <svg viewBox="0 0 640 320" className={className} aria-hidden="true" fill="none" strokeLinecap="round" strokeLinejoin="round">
      {/* ground */}
      <path d="M0 300H640" stroke={line} strokeWidth="1.5" />
      {/* finished tower */}
      <rect x="60" y="120" width="90" height="180" fill={fill} stroke={line} strokeWidth="1.5" />
      {Array.from({ length: 7 }).map((_, r) =>
        Array.from({ length: 3 }).map((__, c) => (
          <rect key={`a${r}${c}`} x={72 + c * 26} y={134 + r * 22} width="16" height="12" stroke={faint} />
        )),
      )}
      {/* mid-rise */}
      <rect x="170" y="190" width="70" height="110" fill={fill} stroke={line} strokeWidth="1.5" />
      {Array.from({ length: 4 }).map((_, r) => (
        <path key={`b${r}`} d={`M178 ${206 + r * 22}H232`} stroke={faint} />
      ))}
      {/* building under construction: structural frame */}
      <g stroke={line} strokeWidth="1.5">
        <path d="M300 300V150M350 300V150M400 300V150M450 300V190" />
        <path d="M300 150H400M300 190H450M300 230H450M300 270H450" />
      </g>
      <g stroke={faint}>
        <path d="M300 150L350 190M350 150L300 190M350 190L400 230M400 190L350 230M400 230L450 270M450 230L400 270" />
      </g>
      {/* tower crane 1 */}
      <g stroke={line} strokeWidth="1.5">
        <path d="M520 300V70M532 300V70" />
        {Array.from({ length: 11 }).map((_, i) => (
          <path key={`c${i}`} d={`M520 ${300 - i * 21}L532 ${279 - i * 21}`} stroke={faint} />
        ))}
        <path d="M420 70H600M420 70L526 48L600 70" />
        <path d="M526 48V70" />
        <rect x="586" y="70" width="14" height="14" fill={fill} />
      </g>
      {/* hook and a steel beam on the line, in accent */}
      <path d="M452 70V132" stroke={line} />
      <path d="M447 132h10l-5 6z" fill={line} />
      <rect x="418" y="140" width="70" height="8" rx="1" fill={accent} />
      <path d="M452 138L430 140M452 138L476 140" stroke={line} />
      {/* small crane 2 in the distance */}
      <g stroke={faint} strokeWidth="1.2">
        <path d="M612 300V160M606 160H640M612 160L640 150" />
        <path d="M190 190V96M150 96H260M190 96L220 86L260 96M244 96V150" />
      </g>
      {/* dimension line like a drawing sheet */}
      <g stroke={accent} strokeWidth="1.2">
        <path d="M60 312H150M60 308V316M150 308V316" />
      </g>
      <text x="96" y="316" fill={accent} fontSize="9" fontFamily="var(--font-sans)">
        30 m
      </text>
    </svg>
  )
}

/** Empty-state pictures: a clipboard with a check (nothing to do) or a magnifier (no match). */
export function EmptyArt({ kind = 'clipboard', className = 'h-20 w-20' }: { kind?: 'clipboard' | 'search' | 'inbox'; className?: string }) {
  const stroke = 'var(--color-slate-400)'
  const soft = 'var(--color-slate-100)'
  const accent = 'var(--color-brand-500)'
  if (kind === 'search') {
    return (
      <svg viewBox="0 0 80 80" className={className} aria-hidden="true" fill="none" strokeWidth="2" strokeLinecap="round">
        <circle cx="40" cy="40" r="36" fill={soft} />
        <circle cx="36" cy="35" r="14" stroke={stroke} fill="var(--color-surface)" />
        <path d="M46 45l12 12" stroke={stroke} strokeWidth="4" />
        <path d="M30 35h12" stroke={accent} />
      </svg>
    )
  }
  if (kind === 'inbox') {
    return (
      <svg viewBox="0 0 80 80" className={className} aria-hidden="true" fill="none" strokeWidth="2" strokeLinejoin="round">
        <circle cx="40" cy="40" r="36" fill={soft} />
        <path d="M18 44l8-20h28l8 20v14H18z" stroke={stroke} fill="var(--color-surface)" />
        <path d="M18 44h14l3 6h10l3-6h14" stroke={stroke} />
        <path d="M34 34l5 5 9-10" stroke={accent} strokeLinecap="round" />
      </svg>
    )
  }
  return (
    <svg viewBox="0 0 80 80" className={className} aria-hidden="true" fill="none" strokeWidth="2" strokeLinejoin="round">
      <circle cx="40" cy="40" r="36" fill={soft} />
      <rect x="24" y="18" width="32" height="44" rx="4" stroke={stroke} fill="var(--color-surface)" />
      <rect x="32" y="14" width="16" height="8" rx="2" stroke={stroke} fill="var(--color-surface)" />
      <path d="M31 34h18M31 42h18M31 50h10" stroke={stroke} strokeLinecap="round" />
      <circle cx="54" cy="56" r="9" fill={accent} />
      <path d="M50 56l3 3 5-6" stroke="#fff" strokeLinecap="round" />
    </svg>
  )
}
