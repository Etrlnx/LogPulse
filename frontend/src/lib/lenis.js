import { useEffect, useState } from 'react'
import Lenis from 'lenis'

// Smooth, inertial page scroll for the long-form home page. Off when the
// visitor prefers reduced motion.
export function useLenis(enabled) {
  const [lenis, setLenis] = useState(null)
  useEffect(() => {
    if (!enabled) return undefined
    const l = new Lenis({ lerp: 0.11, smoothWheel: true })
    setLenis(l)
    let id
    const raf = (t) => { l.raf(t); id = requestAnimationFrame(raf) }
    id = requestAnimationFrame(raf)
    return () => { cancelAnimationFrame(id); l.destroy(); setLenis(null) }
  }, [enabled])
  return lenis
}

export function useMediaQuery(q) {
  const [match, setMatch] = useState(() => window.matchMedia(q).matches)
  useEffect(() => {
    const m = window.matchMedia(q)
    const on = () => setMatch(m.matches)
    m.addEventListener('change', on)
    return () => m.removeEventListener('change', on)
  }, [q])
  return match
}
