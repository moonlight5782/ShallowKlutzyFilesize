import type { TokenItem } from '../types'

interface Props {
  tokens: TokenItem[]
  chainsCount: number
  totalChainsScanned: number
}

export default function StatsBar({ tokens, chainsCount, totalChainsScanned }: Props) {
  const totalUsd = tokens.reduce((a, t) => a + parseFloat(t.balanceUsd || '0'), 0)
  const nativeCount = tokens.filter(t => t.tokenType === 'NATIVE').length
  const erc20Count  = tokens.filter(t => t.tokenType === 'ERC20').length
  const hasUsd = totalUsd > 0.001

  const stats = [
    { label: 'Chains Found',    value: chainsCount },
    { label: 'Total Tokens',    value: tokens.length },
    { label: 'Native',          value: nativeCount },
    { label: 'ERC-20',          value: erc20Count },
    {
      label: 'Total Value',
      value: hasUsd
        ? `$${totalUsd.toLocaleString(undefined, { maximumFractionDigits: 2, minimumFractionDigits: 2 })}`
        : '—',
      highlight: hasUsd,
    },
    { label: 'Chains Scanned',  value: totalChainsScanned > 0 ? totalChainsScanned.toLocaleString() : '—' },
  ]

  return (
    <div style={{
      display: 'grid',
      gridTemplateColumns: 'repeat(auto-fit, minmax(110px, 1fr))',
      gap: 10,
    }}>
      {stats.map(s => (
        <div key={s.label} style={{
          background: 'var(--surface)',
          border: `1px solid ${s.highlight ? '#22c55e44' : 'var(--border)'}`,
          borderRadius: 'var(--radius-sm)',
          padding: '12px 14px',
          textAlign: 'center',
        }}>
          <div style={{ fontSize: 20, fontWeight: 700, color: s.highlight ? 'var(--green)' : 'var(--text)' }}>
            {s.value}
          </div>
          <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 3, textTransform: 'uppercase', letterSpacing: '0.06em' }}>
            {s.label}
          </div>
        </div>
      ))}
    </div>
  )
}
