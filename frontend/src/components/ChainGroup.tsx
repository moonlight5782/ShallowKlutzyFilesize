import { useState } from 'react'
import { ChevronDown, ChevronUp } from 'lucide-react'
import TokenCard from './TokenCard'
import type { TokenItem } from '../types'

interface Props {
  chainName: string
  tokens: TokenItem[]
  defaultOpen?: boolean
}

export default function ChainGroup({ chainName, tokens, defaultOpen = true }: Props) {
  const [open, setOpen] = useState(defaultOpen)

  const totalUsd = tokens.reduce((acc, t) => acc + parseFloat(t.balanceUsd || '0'), 0)

  return (
    <div style={{
      background: 'var(--surface)',
      border: '1px solid var(--border)',
      borderRadius: 'var(--radius)',
      overflow: 'hidden',
    }}>
      <button
        onClick={() => setOpen(o => !o)}
        style={{
          width: '100%',
          background: 'none',
          border: 'none',
          cursor: 'pointer',
          padding: '14px 16px',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          color: 'var(--text)',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <div style={{
            width: 28,
            height: 28,
            borderRadius: 6,
            background: '#6366f122',
            border: '1px solid #6366f133',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            fontSize: 10,
            fontWeight: 700,
            color: '#818cf8',
          }}>
            {chainName.slice(0, 2).toUpperCase()}
          </div>
          <span style={{ fontWeight: 600, fontSize: 15 }}>{chainName}</span>
          <span style={{
            fontSize: 12,
            background: 'var(--border2)',
            color: 'var(--text2)',
            padding: '2px 7px',
            borderRadius: 20,
          }}>
            {tokens.length}
          </span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          {totalUsd > 0.001 && (
            <span style={{ fontSize: 13, color: 'var(--green)', fontWeight: 600 }}>
              ${totalUsd.toLocaleString(undefined, { maximumFractionDigits: 2 })}
            </span>
          )}
          {open ? <ChevronUp size={16} color="var(--text3)" /> : <ChevronDown size={16} color="var(--text3)" />}
        </div>
      </button>

      {open && (
        <div style={{
          padding: '0 12px 12px',
          display: 'flex',
          flexDirection: 'column',
          gap: 6,
        }}>
          {tokens.map((t, i) => <TokenCard key={i} token={t} />)}
        </div>
      )}
    </div>
  )
}
