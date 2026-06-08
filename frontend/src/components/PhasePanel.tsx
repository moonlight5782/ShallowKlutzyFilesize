import { CheckCircle, Circle, Loader, AlertCircle } from 'lucide-react'
import type { PhaseState } from '../types'

interface Props {
  phases: PhaseState[]
  progress3: number
  total3: number
  done3: number
}

const PHASE_COLORS = ['#6366f1', '#22c55e', '#f59e0b', '#ec4899']

export default function PhasePanel({ phases, progress3, total3, done3 }: Props) {
  return (
    <div style={{
      background: 'var(--surface)',
      border: '1px solid var(--border)',
      borderRadius: 'var(--radius)',
      padding: '20px',
      display: 'flex',
      flexDirection: 'column',
      gap: '14px',
    }}>
      <div style={{ fontSize: '12px', fontWeight: 600, color: 'var(--text3)', letterSpacing: '0.08em', textTransform: 'uppercase' }}>
        Scan Progress
      </div>

      {phases.map((p, i) => {
        const color = PHASE_COLORS[i]
        return (
          <div key={i} style={{ display: 'flex', gap: '12px', alignItems: 'flex-start' }}>
            <div style={{ paddingTop: 2, flexShrink: 0 }}>
              {p.status === 'done'    && <CheckCircle size={18} color={color} />}
              {p.status === 'running' && <Loader size={18} color={color} style={{ animation: 'spin 1s linear infinite' }} />}
              {p.status === 'waiting' && <Circle size={18} color="var(--text3)" />}
              {p.status === 'skipped' && <AlertCircle size={18} color="var(--text3)" />}
            </div>

            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: '14px', fontWeight: 500, color: p.status === 'waiting' ? 'var(--text3)' : 'var(--text)' }}>
                  {p.label}
                </span>
                {p.status === 'done' && (
                  <span style={{ fontSize: '12px', color, fontWeight: 600 }}>
                    {p.count} {p.count === 1 ? 'item' : 'found'}
                  </span>
                )}
              </div>

              <div style={{ fontSize: '12px', color: 'var(--text3)', marginTop: 2, lineHeight: 1.4 }}>
                {p.detail}
              </div>

              {/* RPC progress bar */}
              {p.status === 'running' && i === 2 && total3 > 0 && (
                <div style={{ marginTop: 8 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '11px', color: 'var(--text3)', marginBottom: 4 }}>
                    <span>{done3.toLocaleString()} / {total3.toLocaleString()} chains</span>
                    <span>{progress3}%</span>
                  </div>
                  <div style={{ background: 'var(--border2)', borderRadius: 4, height: 4, overflow: 'hidden' }}>
                    <div style={{
                      height: '100%',
                      width: `${progress3}%`,
                      background: color,
                      borderRadius: 4,
                      transition: 'width 0.3s ease',
                    }} />
                  </div>
                </div>
              )}

              {/* Pricing pulse bar */}
              {p.status === 'running' && i === 3 && (
                <div style={{ marginTop: 8 }}>
                  <div style={{ background: 'var(--border2)', borderRadius: 4, height: 4, overflow: 'hidden' }}>
                    <div style={{
                      height: '100%',
                      width: '100%',
                      background: `linear-gradient(90deg, transparent, ${color}, transparent)`,
                      backgroundSize: '200% 100%',
                      animation: 'shimmer 1.5s infinite',
                    }} />
                  </div>
                </div>
              )}

              {p.error && p.status !== 'skipped' && (
                <div style={{ fontSize: '11px', color: 'var(--red)', marginTop: 4 }}>
                  {p.error}
                </div>
              )}
            </div>
          </div>
        )
      })}

      <style>{`
        @keyframes spin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
        @keyframes shimmer { 0% { background-position: -200% 0; } 100% { background-position: 200% 0; } }
      `}</style>
    </div>
  )
}
