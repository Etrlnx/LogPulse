/* eslint-disable react-hooks/immutability -- three.js buffers are mutated inside useFrame on purpose: that is how R3F animates without re-rendering React. */
// The log terrain: one bar per component per time slice, height = log volume,
// from a real dataset. Scroll progress (a framer-motion MotionValue read inside
// useFrame, so React never re-renders) tells the story agent by agent:
//   hero      a flat field of tiles, rippling: unread logs
//   I Scout   the bars rise, column by column, as the logs are read
//   II Cart.  a teal band settles on each row: the learned baseline
//   III Sent. a sweep passes along time; real anomalies turn crimson / amber
//   early     arcs join each early signal to the failure it preceded
//   Verifier  evidence pins rise over the top anomalies; the rest recede
// Rendering pauses while the canvas is off screen.
import { useEffect, useMemo, useRef, useState } from 'react'
import { Canvas, useFrame } from '@react-three/fiber'
import * as THREE from 'three'

export const CH = (i) => 0.1 + i * 0.172 // where chapter i begins, as scroll progress
export const CHAPTER_COUNT = 5

const CELL_X = 0.17
const BAR_X = 0.12
const ROW_Z = 0.6
const BAR_Z = 0.4
const HMAX = 1.9
const ARC_SEG = 28
const MAX_PINS = 8

const PAPER = new THREE.Color('#fbfaf4')
const ERRWASH = new THREE.Color('#efe2d6')
const DIM = new THREE.Color('#e9e5da')
const FAULT = new THREE.Color('#c42a5a')
const AMBER = new THREE.Color('#d9860f')
const LOW = new THREE.Color('#c9c2b0')
const SEV = { high: FAULT, medium: AMBER, low: LOW }

const clamp01 = (v) => Math.min(1, Math.max(0, v))
const ramp = (v, a, b) => clamp01((v - a) / (b - a))
const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2)
const lerp = THREE.MathUtils.lerp
const damp = (cur, target, lambda, dt) => lerp(cur, target, 1 - Math.exp(-lambda * dt))

// text printed once onto a canvas, shown as a sprite that always faces the camera
function label(text, { color = '#1a1c1e', size = 44, weight = 600, bg = null, mono = true, height = 0.22 } = {}) {
  const font = `${weight} ${size}px ${mono ? '"JetBrains Mono Variable", monospace' : '"Space Grotesk Variable", sans-serif'}`
  const c = document.createElement('canvas')
  const g = c.getContext('2d')
  g.font = font
  const pad = bg ? size * 0.45 : 4
  const w = Math.ceil(g.measureText(text).width + pad * 2)
  const h = Math.ceil(size * 1.45)
  c.width = w
  c.height = h
  g.font = font
  if (bg) {
    g.fillStyle = bg
    g.beginPath()
    g.roundRect(0, 0, w, h, 8)
    g.fill()
  }
  g.fillStyle = color
  g.textBaseline = 'middle'
  g.fillText(text, pad, h / 2 + 1)
  const tex = new THREE.CanvasTexture(c)
  tex.colorSpace = THREE.SRGBColorSpace
  tex.anisotropy = 4
  const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthWrite: false, depthTest: false })
  const s = new THREE.Sprite(mat)
  s.scale.set((height * w) / h, height, 1)
  s.renderOrder = 20
  return s
}

function boxEdges(arr, o, x, y1, z, sx, sz) {
  const a = x - sx, b = x + sx, c = z - sz, d = z + sz, y0 = 0
  const pts = [
    a, y1, c, b, y1, c, b, y1, c, b, y1, d, b, y1, d, a, y1, d, a, y1, d, a, y1, c,
    a, y0, d, b, y0, d, b, y0, d, b, y0, c,
    a, y0, d, a, y1, d, b, y0, d, b, y1, d, b, y0, c, b, y1, c,
  ]
  for (let i = 0; i < pts.length; i++) arr[o + i] = pts[i]
}
const EDGE_FLOATS = 60 // 10 visible edges x 2 points x 3

function Terrain({ data, progress }) {
  const R = data.rows.length
  const C = data.cols
  const N = R * C
  const W = C * CELL_X
  const D = R * ROW_Z
  const xOf = (c) => -W / 2 + (c + 0.5) * CELL_X
  const zOf = (r) => -D / 2 + (r + 0.5) * ROW_Z
  const hOf = (v) => 0.04 + v * HMAX

  const root = useRef()
  const mesh = useRef()
  const outline = useRef()
  const sweep = useRef()
  const arcLines = useRef()
  const pinLines = useRef()

  const derived = useMemo(() => {
    const anom = new Map(data.anomalies.map((a) => [`${a.col},${a.row}`, a]))
    const linked = new Set(data.links.flatMap((l) => [`${l.from[0]},${l.from[1]}`, `${l.to[0]},${l.to[1]}`]))
    const baseline = data.volume.map((row) => {
      const s = row.filter((v) => v > 0).sort((a, b) => a - b)
      return s.length ? s[Math.floor(s.length / 2)] : 0
    })
    // pins spread evenly along time, so they don't pile up on one stretch
    const highs = data.anomalies.filter((a) => a.severity === 'high').sort((a, b) => a.col - b.col)
    const step = Math.max(1, highs.length / MAX_PINS)
    const pins = Array.from({ length: Math.min(MAX_PINS, highs.length) }, (_, k) => highs[Math.floor(k * step)])
    return { anom, linked, baseline, pins }
  }, [data])

  const geo = useMemo(() => {
    const box = new THREE.BoxGeometry(1, 1, 1)
    box.translate(0, 0.5, 0)
    const outlineGeo = new THREE.BufferGeometry()
    outlineGeo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(N * EDGE_FLOATS), 3))
    const arcGeo = new THREE.BufferGeometry()
    arcGeo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(Math.max(1, data.links.length) * ARC_SEG * 6), 3))
    const pinGeo = new THREE.BufferGeometry()
    pinGeo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(MAX_PINS * 6), 3))
    const band = new THREE.BoxGeometry(W + 0.2, 0.012, BAR_Z + 0.1)
    const sweepGeo = new THREE.PlaneGeometry(D + 0.6, HMAX + 0.8)
    sweepGeo.rotateY(Math.PI / 2)
    sweepGeo.translate(0, (HMAX + 0.8) / 2, 0)
    return { box, outlineGeo, arcGeo, pinGeo, band, sweepGeo }
  }, [N, W, D, data.links.length])
  useEffect(() => () => Object.values(geo).forEach((g) => g.dispose()), [geo])

  // sprites: row names, time ends, pin labels, arc lead times
  const sprites = useMemo(() => {
    const rows = data.rows.map((name, r) => {
      const s = label(name.length > 16 ? `${name.slice(0, 15)}…` : name, { color: '#45484e', size: 34, weight: 500, height: 0.17 })
      s.center.set(1, 0.5)
      s.position.set(-W / 2 - 0.18, 0.05, zOf(r))
      return s
    })
    const ends = [data.start, data.end].map((t, i) => {
      const s = label(String(t).slice(0, 10), { color: '#6f737a', size: 30, weight: 500, height: 0.15 })
      s.center.set(i ? 1 : 0, 0.5)
      s.position.set(i ? W / 2 : -W / 2, 0.02, D / 2 + 0.32)
      return s
    })
    const pins = derived.pins.map((a) => {
      const s = label(a.id, { color: '#fcfaf5', bg: '#1a1c1e', size: 38, weight: 600, height: 0.2 })
      s.center.set(0.5, 0)
      return s
    })
    const leads = data.links.map((l) => {
      const s = label(`${l.lead} early`, { color: '#8a4a00', bg: 'rgba(252,250,245,0.94)', size: 34, weight: 600, height: 0.2 })
      s.center.set(0.5, 0)
      return s
    })
    return { rows, ends, pins, leads }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, derived])
  useEffect(() => () => {
    Object.values(sprites).flat().forEach((s) => { s.material.map.dispose(); s.material.dispose() })
  }, [sprites])

  const bandMats = useMemo(() => data.rows.map(() => new THREE.MeshBasicMaterial({ color: '#0e7469', transparent: true, opacity: 0, depthWrite: false })), [data.rows])
  useEffect(() => () => bandMats.forEach((m) => m.dispose()), [bandMats])

  const tmp = useMemo(() => ({ m: new THREE.Matrix4(), q: new THREE.Quaternion(), p: new THREE.Vector3(), s: new THREE.Vector3(), c: new THREE.Color() }), [])
  const heights = useMemo(() => new Float32Array(N), [N])
  const start = useRef(null)

  useFrame((state, dt) => {
    const t = state.clock.elapsedTime
    if (start.current == null) start.current = t
    const intro = clamp01((t - start.current) / 1.2)
    const p = progress.get()

    const rise = ease(ramp(p, CH(0) - 0.05, CH(0) + 0.11))
    const baseOn = ramp(p, CH(1), CH(1) + 0.06) * (1 - 0.6 * ramp(p, CH(2), CH(2) + 0.05))
    const sw = ramp(p, CH(2) + 0.01, CH(2) + 0.14)
    const arcOn = ramp(p, CH(3), CH(3) + 0.1)
    const arcFade = 1 - ramp(p, CH(4), CH(4) + 0.05)
    const pinOn = ramp(p, CH(4) + 0.01, CH(4) + 0.08)

    const { anom, linked, baseline, pins } = derived
    const out = geo.outlineGeo.attributes.position.array
    for (let r = 0; r < R; r++) {
      for (let c = 0; c < C; c++) {
        const i = r * C + c
        const key = `${c},${r}`
        const v = data.volume[r][c]
        const wave = 0.035 + 0.03 * Math.sin(t * 1.5 + c * 0.22 + r * 0.8)
        const colRise = ease(clamp01(rise * 1.7 - (c / C) * 0.7))
        let h = lerp(wave * intro, hOf(v), colRise)
        const a = anom.get(key)
        const hit = a && c / C <= sw * 1.01 && sw > 0
        if (hit) h += 0.16 * ease(clamp01((sw - c / C) * 8))
        heights[i] = h

        tmp.c.copy(PAPER)
        if (colRise > 0) tmp.c.lerp(ERRWASH, Math.min(1, data.errors[r][c] * 1.4) * colRise * 0.8)
        if (hit) tmp.c.lerp(SEV[a.severity] || LOW, ease(clamp01((sw - c / C) * 10)))
        const recede = Math.max(arcOn * arcFade * (linked.has(key) ? 0 : 0.75), pinOn * (a && a.severity === 'high' ? 0 : 0.8))
        if (recede > 0) tmp.c.lerp(DIM, recede)

        tmp.p.set(xOf(c), 0, zOf(r))
        tmp.s.set(BAR_X, Math.max(0.005, h), BAR_Z)
        tmp.m.compose(tmp.p, tmp.q, tmp.s)
        mesh.current.setMatrixAt(i, tmp.m)
        mesh.current.setColorAt(i, tmp.c)
        boxEdges(out, i * EDGE_FLOATS, xOf(c), h, zOf(r), BAR_X / 2, BAR_Z / 2)
      }
    }
    mesh.current.instanceMatrix.needsUpdate = true
    mesh.current.instanceColor.needsUpdate = true
    geo.outlineGeo.attributes.position.needsUpdate = true
    outline.current.material.opacity = lerp(0.5, 0.18, Math.max(arcOn * arcFade, pinOn) * 0.8)

    // baselines
    bandMats.forEach((m, r) => { m.opacity = damp(m.opacity, 0.5 * baseOn, 8, dt) })
    sprites.rows.forEach((s) => { s.material.opacity = rise })

    // the detector sweep
    const sv = sweep.current
    sv.visible = sw > 0 && sw < 1
    sv.position.x = -W / 2 + sw * W
    sv.material.opacity = Math.sin(Math.PI * sw) * 0.22

    // early-signal arcs, drawn in progressively
    const arr = geo.arcGeo.attributes.position.array
    data.links.forEach((l, k) => {
      const x1 = xOf(l.from[0]), z1 = zOf(l.from[1]), y1 = heights[l.from[1] * C + l.from[0]] + 0.02
      const x2 = xOf(l.to[0]), z2 = zOf(l.to[1]), y2 = heights[l.to[1] * C + l.to[0]] + 0.02
      const lift = 0.9 + Math.abs(x2 - x1) * 0.25
      const shown = ease(clamp01(arcOn * 1.4 - k * 0.025)) * arcFade
      const pt = (u) => [lerp(x1, x2, u), lerp(y1, y2, u) + Math.sin(Math.PI * u) * lift, lerp(z1, z2, u)]
      for (let s = 0; s < ARC_SEG; s++) {
        const u0 = Math.min(s / ARC_SEG, shown), u1 = Math.min((s + 1) / ARC_SEG, shown)
        const a0 = pt(u0), a1 = pt(u1)
        arr.set([...a0, ...a1], (k * ARC_SEG + s) * 6)
      }
      const mid = pt(0.5)
      const sp = sprites.leads[k]
      sp.position.set(mid[0], mid[1] + 0.04, mid[2])
      sp.material.opacity = clamp01(shown * 2 - 1)
    })
    geo.arcGeo.attributes.position.needsUpdate = true
    arcLines.current.material.opacity = arcFade

    // evidence pins
    const parr = geo.pinGeo.attributes.position.array
    pins.forEach((a, k) => {
      const x = xOf(a.col), z = zOf(a.row), y0 = heights[a.row * C + a.col]
      const top = y0 + 0.25 + 0.75 * ease(clamp01(pinOn * 1.3 - k * 0.04))
      parr.set([x, y0, z, x, lerp(y0, top, pinOn > 0 ? 1 : 0), z], k * 6)
      const s = sprites.pins[k]
      s.position.set(x, top, z)
      s.material.opacity = clamp01(pinOn * 1.6 - k * 0.06)
    })
    geo.pinGeo.attributes.position.needsUpdate = true
    pinLines.current.material.opacity = pinOn

    // the camera's view: a slow turn with scroll, a tilt for the evidence chapter, pointer parallax
    const g = root.current
    // ~0.64 rad puts the time axis square to this camera; a little less keeps some depth
    g.rotation.y = damp(g.rotation.y, lerp(0.38, 0.56, p) + state.pointer.x * 0.06, 4, dt)
    g.rotation.x = damp(g.rotation.x, lerp(0, 0.28, pinOn) + state.pointer.y * 0.03, 4, dt)
  })

  return (
    <group ref={root} scale={0.64} position={[0.8, 0, 0.3]}>
      <gridHelper args={[Math.max(W, D) + 6, Math.round((Math.max(W, D) + 6) / CELL_X / 2), '#2f6f54', '#2f6f54']}
        material-transparent material-opacity={0.13} position={[0, -0.001, 0]} />
      <instancedMesh ref={mesh} args={[geo.box, undefined, N]}>
        <meshLambertMaterial />
      </instancedMesh>
      <lineSegments ref={outline} geometry={geo.outlineGeo}>
        <lineBasicMaterial color="#1a1c1e" transparent opacity={0.5} depthWrite={false} />
      </lineSegments>
      {data.rows.map((_, r) => (
        <mesh key={r} geometry={geo.band} material={bandMats[r]} position={[0, hOf(derived.baseline[r]), zOf(r)]} renderOrder={5} />
      ))}
      <mesh ref={sweep} geometry={geo.sweepGeo} renderOrder={6}>
        <meshBasicMaterial color="#0e7469" transparent opacity={0} depthWrite={false} side={THREE.DoubleSide} />
      </mesh>
      <lineSegments ref={arcLines} geometry={geo.arcGeo} renderOrder={8}>
        <lineBasicMaterial color="#c06a00" transparent opacity={1} depthTest={false} />
      </lineSegments>
      <lineSegments ref={pinLines} geometry={geo.pinGeo} renderOrder={9}>
        <lineBasicMaterial color="#1a1c1e" transparent opacity={0} depthTest={false} />
      </lineSegments>
      {Object.values(sprites).flat().map((s) => <primitive key={s.uuid} object={s} />)}
    </group>
  )
}

export default function TerrainScene({ data, progress }) {
  const wrap = useRef()
  const [visible, setVisible] = useState(true)
  useEffect(() => {
    const el = wrap.current
    if (!el) return undefined
    const io = new IntersectionObserver(([e]) => setVisible(e.isIntersecting), { rootMargin: '120px' })
    io.observe(el)
    return () => io.disconnect()
  }, [])
  return (
    <div ref={wrap} className="absolute inset-0">
      <Canvas
        frameloop={visible ? 'always' : 'never'}
        dpr={[1, 1.75]}
        gl={{ antialias: true, alpha: true, powerPreference: 'high-performance' }}
        camera={{ position: [7.2, 6.4, 9.6], fov: 34, near: 0.1, far: 100 }}
        onCreated={({ camera }) => camera.lookAt(0, 0.4, 0)}
      >
        <ambientLight intensity={2.1} />
        <directionalLight position={[4, 9, 6]} intensity={1.5} />
        <directionalLight position={[-6, 4, -3]} intensity={0.35} />
        {data && <Terrain data={data} progress={progress} />}
      </Canvas>
    </div>
  )
}
