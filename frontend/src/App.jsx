import { useEffect } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { Shell } from './components/Shell'
import { Empty } from './components/ui'
import { useRoute } from './lib/hooks'
import { useStore } from './store/useStore'
import Overview from './views/Overview'
import LiveRun from './views/LiveRun'

const VIEWS = { overview: Overview, live: LiveRun }

export default function App() {
  const { ds, view } = useRoute()
  const datasets = useStore((s) => s.datasets)
  const loadDatasets = useStore((s) => s.loadDatasets)
  const connect = useStore((s) => s.connect)

  useEffect(() => {
    loadDatasets()
    connect()
  }, [loadDatasets, connect])

  // no dataset in the URL: open the first analysed one
  useEffect(() => {
    if (!ds && datasets.length) {
      const first = datasets.find((d) => d.analyzed) || datasets[0]
      window.location.replace(`#/${first.id}/overview`)
    }
  }, [ds, datasets])

  if (!ds) return null
  const View = VIEWS[view] || Overview
  return (
    <Shell ds={ds} view={view}>
      {datasets.length === 0 ? (
        <Empty title="Backend not reachable">Start the API: .venv/Scripts/python -m uvicorn backend.main:app --port 8000</Empty>
      ) : (
        <AnimatePresence mode="wait" initial={false}>
          <motion.div key={`${ds}/${view}`} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }} transition={{ duration: 0.22, ease: [0.16, 1, 0.3, 1] }}>
            <View ds={ds} />
          </motion.div>
        </AnimatePresence>
      )}
    </Shell>
  )
}
