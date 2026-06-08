import type { TokenItem } from '../types'
import { ExternalLink } from 'lucide-react'

interface Props { token: TokenItem }

const SOURCE_COLORS: Record<string, string> = {
  ankr:    '#6366f1',
  moralis: '#22c55e',
  rpc:     '#f59e0b',
}
const SOURCE_LABELS: Record<string, string> = {
  ankr:    'Ankr',
  moralis: 'Moralis',
  rpc:     'RPC',
}

function formatBalance(bal: string): string {
  const n = parseFloat(bal)
  if (isNaN(n)) return bal
  if (n === 0) return '0'
  if (n < 0.000001) return n.toExponential(3)
  if (n < 1) return n.toFixed(8).replace(/\.?0+$/, '')
  if (n < 1000) return n.toFixed(6).replace(/\.?0+$/, '')
  return n.toLocaleString(undefined, { maximumFractionDigits: 4 })
}

function formatUsd(usd: string | undefined): string | null {
  if (!usd) return null
  const n = parseFloat(usd)
  if (isNaN(n) || n < 0.0001) return null
  if (n < 0.01) return `$${n.toFixed(6)}`
  return `$${n.toLocaleString(undefined, { maximumFractionDigits: 2, minimumFractionDigits: 2 })}`
}

function formatPrice(price: number | undefined): string | null {
  if (!price || price <= 0) return null
  if (price < 0.0001) return `$${price.toExponential(3)}`
  if (price < 1) return `$${price.toFixed(6)}`
  return `$${price.toLocaleString(undefined, { maximumFractionDigits: 2 })}`
}

function shortAddress(addr: string): string {
  if (!addr) return ''
  return `${addr.slice(0, 6)}…${addr.slice(-4)}`
}

export default function TokenCard({ token }: Props) {
  const chainName = token.blockchain || token.chain || 'Unknown'
  const usd = formatUsd(token.balanceUsd)
  const price = formatPrice(token.priceUsd)
  const isNative = token.tokenType === 'NATIVE'
  const color = SOURCE_COLORS[token.source] ?? '#64748b'

  return (
    <div style={{
      background: 'var(--surface2)',
      border: '1px solid var(--border)',
      borderRadius: 'var(--radius-sm)',
      padding: '12px 14px',
      display: 'flex',
      justifyContent: 'space-between',
      alignItems: 'center',
      gap: 12,
      transition: 'border-color 0.15s',
    }}
    onMouseEnter={e => (e.currentTarget.style.borderColor = 'var(--border2)')}
    onMouseLeave={e => (e.currentTarget.style.borderColor = 'var(--border)')}
    >
      {/* Left: icon + name */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0 }}>
        <div style={{
          width: 36,
          height: 36,
          borderRadius: '50%',
          background: `${color}22`,
          border: `1.5px solid ${color}55`,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          flexShrink: 0,
          fontSize: 10,
          fontWeight: 700,
          color,
          letterSpacing: '-0.02em',
        }}>
          {token.tokenSymbol.slice(0, 4)}
        </div>
        <div style={{ minWidth: 0 }}>
          <div style={{ fontSize: 14, fontWeight: 600, color: 'var(--text)', display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
            {token.tokenSymbol}
            {isNative && (
              <span style={{ fontSize: 10, background: '#6366f122', color: '#818cf8', padding: '1px 5px', borderRadius: 4, fontWeight: 500 }}>
                NATIVE
              </span>
            )}
          </div>
          <div style={{ fontSize: 12, color: 'var(--text3)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            {token.tokenName && token.tokenName !== token.tokenSymbol ? token.tokenName : chainName}
          </div>
        </div>
      </div>

      {/* Right: balance + USD */}
      <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', flexShrink: 0, gap: 2 }}>
        <div style={{ fontSize: 14, fontWeight: 600, color: 'var(--text)' }}>
          {formatBalance(token.balance)}
        </div>

        {usd ? (
          <div style={{ fontSize: 12, color: 'var(--green)', fontWeight: 600 }}>{usd}</div>
        ) : price ? (
          <div style={{ fontSize: 11, color: 'var(--text3)' }}>{price} / token</div>
        ) : null}

        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <span style={{ fontSize: 10, color, background: `${color}18`, padding: '1px 5px', borderRadius: 3, fontWeight: 500 }}>
            {SOURCE_LABELS[token.source]}
          </span>
          {!isNative && token.contractAddress && (
            <span style={{ fontSize: 10, color: 'var(--text3)' }}>
              {shortAddress(token.contractAddress)}
            </span>
          )}
          {token.explorer && (
            <a href={token.explorer} target="_blank" rel="noopener noreferrer"
               style={{ color: 'var(--text3)', lineHeight: 1 }}>
              <ExternalLink size={11} />
            </a>
          )}
        </div>
      </div>
    </div>
  )
}
