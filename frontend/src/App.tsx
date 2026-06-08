import { useState, useRef, useEffect, useMemo } from 'react'
import { Search, Wallet, Settings, X, ChevronDown, AlertCircle } from 'lucide-react'
import type { TokenItem, PhaseState, ScanStatus } from './types'
import PhasePanel from './components/PhasePanel'
import ChainGroup from './components/ChainGroup'
import StatsBar from './components/StatsBar'

const DEFAULT_PHASES: PhaseState[] = [
  { status: 'waiting', label: 'Ankr API',    detail: 'ERC-20 + native on ~38 chains', count: 0, error: null },
  { status: 'waiting', label: 'Moralis API', detail: 'Additional chains (optional)',   count: 0, error: null },
  { status: 'waiting', label: 'RPC Fallback',detail: 'Native balance on 1000+ chains', count: 0, error: null },
  { status: 'waiting', label: 'Pricing',     detail: 'CoinGecko + DexScreener',        count: 0, error: null },
]

const EXAMPLE_ADDRESSES = [
  '0xEd0e1EDcfc16465841b7da35cCfFeebeF09a71b3',
  '0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045',
  '0xbe0eb53f46cd790cd13851d5eff43d12404d33e8',
]

function groupTokens(tokens: TokenItem[]): Record<string, TokenItem[]> {
  const groups: Record<string, TokenItem[]> = {}
  for (const t of tokens) {
    const key = t.blockchain || t.chain || 'Unknown'
    if (!groups[key]) groups[key] = []
    groups[key].push(t)
  }
  return groups
}

export default function App() {
  const [address, setAddress] = useState('')
  const [moralisKey, setMoralisKey] = useState('')
  const [showSettings, setShowSettings] = useState(false)
  const [status, setStatus] = useState<ScanStatus>('idle')
  const [tokens, setTokens] = useState<TokenItem[]>([])
  const [phases, setPhases] = useState<PhaseState[]>(DEFAULT_PHASES)
  const [progress3, setProgress3] = useState(0)
  const [total3, setTotal3] = useState(0)
  const [done3, setDone3] = useState(0)
  const [totalChainsScanned, setTotalChainsScanned] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const [filter, setFilter] = useState('')
  const [filterSource, setFilterSource] = useState<'all' | 'ankr' | 'moralis' | 'rpc'>('all')
  const [sortBy, setSortBy] = useState<'chain' | 'balance'>('chain')
  const [chainsTotal, setChainsTotal] = useState(0)

  const abortRef = useRef<AbortController | null>(null)

  useEffect(() => {
    fetch('/api/chains/count')
      .then(r => r.json())
      .then(d => setChainsTotal(d.count))
      .catch(() => {})

    const params = new URLSearchParams(window.location.search)
    const urlAddr = params.get('address')
    if (urlAddr && /^0x[0-9a-fA-F]{40}$/i.test(urlAddr)) {
      setAddress(urlAddr)
      setTimeout(() => startScan(urlAddr), 50)
    }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  function isValidAddress(addr: string): boolean {
    return /^0x[0-9a-fA-F]{40}$/.test(addr.trim())
  }

  async function startScan(overrideAddr?: string) {
    const addr = (overrideAddr ?? address).trim()
    if (!isValidAddress(addr)) {
      setError('Please enter a valid Ethereum-style address (0x...)')
      return
    }

    if (abortRef.current) abortRef.current.abort()
    abortRef.current = new AbortController()

    setAddress(addr)
    setTokens([])
    setPhases(DEFAULT_PHASES.map(p => ({ ...p })))
    setProgress3(0)
    setTotal3(0)
    setDone3(0)
    setTotalChainsScanned(0)
    setError(null)
    setFilter('')
    setFilterSource('all')
    setStatus('scanning')

    window.history.replaceState(null, '', `?address=${addr}`)

    const params = new URLSearchParams({ address: addr })
    if (moralisKey) params.set('moralis_key', moralisKey)

    try {
      const resp = await fetch(`/api/check?${params}`, { signal: abortRef.current.signal })
      if (!resp.ok || !resp.body) throw new Error('Server error')

      const reader = resp.body.getReader()
      const decoder = new TextDecoder()
      let buf = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buf += decoder.decode(value, { stream: true })
        const lines = buf.split('\n')
        buf = lines.pop() ?? ''

        let event = ''
        for (const line of lines) {
          if (line.startsWith('event: ')) {
            event = line.slice(7).trim()
          } else if (line.startsWith('data: ')) {
            try {
              const data = JSON.parse(line.slice(6))
              handleEvent(event, data)
            } catch {}
          }
        }
      }

      setStatus('done')
    } catch (e: any) {
      if (e?.name !== 'AbortError') {
        setError('Connection error. Is the backend running?')
        setStatus('error')
      }
    }
  }

  function handleEvent(event: string, data: any) {
    if (event === 'phase') {
      const idx = data.phase - 1
      setPhases(prev => prev.map((p, i) =>
        i === idx ? { ...p, status: 'running', label: data.label, detail: data.detail } : p
      ))
    } else if (event === 'phase_done') {
      const idx = data.phase - 1
      setPhases(prev => prev.map((p, i) =>
        i === idx ? {
          ...p,
          status: data.error && data.count === 0 ? 'skipped' : 'done',
          count: data.count,
          error: data.error,
        } : p
      ))
    } else if (event === 'token') {
      setTokens(prev => [...prev, data as TokenItem])
    } else if (event === 'price_update') {
      // Match token by blockchain + symbol + type + contractAddress and apply USD value
      setTokens(prev => prev.map(t => {
        const chainMatch = (t.blockchain || t.chain || '') === data.blockchain
        const symMatch   = t.tokenSymbol === data.tokenSymbol
        const typeMatch  = t.tokenType   === data.tokenType
        const addrMatch  = (t.contractAddress || '').toLowerCase() ===
                           (data.contractAddress || '').toLowerCase()
        if (chainMatch && symMatch && typeMatch && addrMatch) {
          return { ...t, balanceUsd: data.balanceUsd, priceUsd: data.priceUsd }
        }
        return t
      }))
    } else if (event === 'progress') {
      setProgress3(data.pct)
      setTotal3(data.total)
      setDone3(data.done)
    } else if (event === 'done') {
      setTotalChainsScanned(data.total_chains_scanned)
    }
  }

  function stopScan() {
    abortRef.current?.abort()
    setStatus('done')
    setPhases(prev => prev.map(p => p.status === 'running' ? { ...p, status: 'done' } : p))
  }

  const filteredTokens = useMemo(() => {
    let result = tokens
    if (filterSource !== 'all') result = result.filter(t => t.source === filterSource)
    if (filter) {
      const q = filter.toLowerCase()
      result = result.filter(t =>
        (t.tokenSymbol || '').toLowerCase().includes(q) ||
        (t.tokenName || '').toLowerCase().includes(q) ||
        (t.blockchain || t.chain || '').toLowerCase().includes(q)
      )
    }
    return result
  }, [tokens, filter, filterSource])

  const grouped = useMemo(() => groupTokens(filteredTokens), [filteredTokens])
  const sortedChains = useMemo(() => {
    const entries = Object.entries(grouped)
    if (sortBy === 'balance') {
      return entries.sort((a, b) => {
        const sumA = a[1].reduce((acc, t) => acc + parseFloat(t.balanceUsd || '0'), 0)
        const sumB = b[1].reduce((acc, t) => acc + parseFloat(t.balanceUsd || '0'), 0)
        return sumB - sumA
      })
    }
    return entries.sort((a, b) => a[0].localeCompare(b[0]))
  }, [grouped, sortBy])

  const hasResults = tokens.length > 0
  const scanning = status === 'scanning'

  return (
    <div style={{ minHeight: '100vh', background: 'var(--bg)' }}>
      {/* Header */}
      <header style={{
        borderBottom: '1px solid var(--border)',
        background: 'var(--surface)',
        position: 'sticky',
        top: 0,
        zIndex: 50,
      }}>
        <div style={{
          maxWidth: 1200,
          margin: '0 auto',
          padding: '0 20px',
          height: 60,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 16,
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <div style={{
              width: 32,
              height: 32,
              borderRadius: 8,
              background: 'linear-gradient(135deg, #6366f1, #818cf8)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
            }}>
              <Wallet size={16} color="white" />
            </div>
            <span style={{ fontWeight: 700, fontSize: 18, color: 'var(--text)' }}>ChainScan</span>
            <span style={{ fontSize: 12, color: 'var(--text3)', padding: '2px 7px', background: 'var(--border)', borderRadius: 4 }}>
              {chainsTotal > 0 ? `${chainsTotal.toLocaleString()} chains` : 'Multi-Chain'}
            </span>
          </div>

          <button
            onClick={() => setShowSettings(s => !s)}
            title="Settings"
            style={{
              background: showSettings ? 'var(--border2)' : 'none',
              border: '1px solid var(--border)',
              borderRadius: 8,
              padding: '6px 10px',
              cursor: 'pointer',
              color: 'var(--text2)',
              display: 'flex',
              alignItems: 'center',
              gap: 6,
              fontSize: 13,
            }}
          >
            <Settings size={14} />
            API Keys
          </button>
        </div>
      </header>

      {/* Settings drawer */}
      {showSettings && (
        <div style={{
          background: 'var(--surface)',
          borderBottom: '1px solid var(--border)',
          padding: '16px 20px',
        }}>
          <div style={{ maxWidth: 1200, margin: '0 auto' }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 12 }}>
              <span style={{ fontWeight: 600, fontSize: 14 }}>Optional API Keys</span>
              <button onClick={() => setShowSettings(false)} style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text3)' }}>
                <X size={16} />
              </button>
            </div>
            <label style={{ display: 'block', marginBottom: 6, fontSize: 12, color: 'var(--text3)' }}>
              Moralis API Key — enables extra chains beyond Ankr's coverage
            </label>
            <input
              type="password"
              value={moralisKey}
              onChange={e => setMoralisKey(e.target.value)}
              placeholder="eyJhbGciOi... (optional)"
              style={{
                width: '100%',
                maxWidth: 500,
                background: 'var(--surface2)',
                border: '1px solid var(--border2)',
                borderRadius: 8,
                padding: '8px 12px',
                color: 'var(--text)',
                fontSize: 13,
                outline: 'none',
              }}
            />
            <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 6 }}>
              Free at <a href="https://moralis.io" target="_blank" rel="noopener noreferrer">moralis.io</a> — 40k requests/day
            </div>
          </div>
        </div>
      )}

      {/* Main */}
      <main style={{ maxWidth: 1200, margin: '0 auto', padding: '32px 20px 60px' }}>
        {/* Search */}
        <div style={{ textAlign: 'center', marginBottom: 40 }}>
          <h1 style={{
            fontSize: 'clamp(24px, 5vw, 42px)',
            fontWeight: 800,
            background: 'linear-gradient(135deg, #e2e8f0, #818cf8)',
            WebkitBackgroundClip: 'text',
            WebkitTextFillColor: 'transparent',
            marginBottom: 10,
          }}>
            Multi-Chain Wallet Scanner
          </h1>
          <p style={{ color: 'var(--text3)', fontSize: 15, marginBottom: 28 }}>
            Check balances across 1000+ EVM networks instantly
          </p>

          <div style={{ maxWidth: 680, margin: '0 auto' }}>
            <div style={{
              display: 'flex',
              gap: 10,
              background: 'var(--surface)',
              border: `1px solid ${error ? 'var(--red)' : 'var(--border)'}`,
              borderRadius: 'var(--radius)',
              padding: '6px 6px 6px 16px',
              alignItems: 'center',
            }}>
              <Search size={18} color="var(--text3)" style={{ flexShrink: 0 }} />
              <input
                value={address}
                onChange={e => { setAddress(e.target.value); setError(null) }}
                onKeyDown={e => e.key === 'Enter' && !scanning && startScan()}
                placeholder="0x... wallet address"
                style={{
                  flex: 1,
                  background: 'none',
                  border: 'none',
                  outline: 'none',
                  color: 'var(--text)',
                  fontSize: 15,
                  fontFamily: 'monospace',
                }}
              />
              {scanning ? (
                <button onClick={stopScan} style={{
                  background: 'var(--red)',
                  border: 'none',
                  borderRadius: 8,
                  padding: '10px 18px',
                  color: 'white',
                  fontWeight: 600,
                  cursor: 'pointer',
                  fontSize: 14,
                  flexShrink: 0,
                }}>
                  Stop
                </button>
              ) : (
                <button onClick={() => startScan()} style={{
                  background: 'linear-gradient(135deg, #6366f1, #818cf8)',
                  border: 'none',
                  borderRadius: 8,
                  padding: '10px 22px',
                  color: 'white',
                  fontWeight: 600,
                  cursor: 'pointer',
                  fontSize: 14,
                  flexShrink: 0,
                }}>
                  Scan
                </button>
              )}
            </div>

            {error && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, color: 'var(--red)', fontSize: 13, marginTop: 8, textAlign: 'left' }}>
                <AlertCircle size={14} />
                {error}
              </div>
            )}

            {/* Example addresses */}
            {status === 'idle' && (
              <div style={{ marginTop: 12, display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', justifyContent: 'center' }}>
                <span style={{ fontSize: 12, color: 'var(--text3)' }}>Try:</span>
                {EXAMPLE_ADDRESSES.map(a => (
                  <button
                    key={a}
                    onClick={() => { setAddress(a); setError(null) }}
                    style={{
                      background: 'var(--surface)',
                      border: '1px solid var(--border)',
                      borderRadius: 6,
                      padding: '3px 8px',
                      color: 'var(--text3)',
                      fontSize: 11,
                      cursor: 'pointer',
                      fontFamily: 'monospace',
                    }}
                  >
                    {a.slice(0, 10)}…
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Body — side by side when scanning/done */}
        {status !== 'idle' && (
          <div style={{
            display: 'grid',
            gridTemplateColumns: scanning || hasResults ? '280px 1fr' : '1fr',
            gap: 20,
            alignItems: 'start',
          }}>
            {/* Left: phases */}
            <div style={{ position: 'sticky', top: 80 }}>
              <PhasePanel
                phases={phases}
                progress3={progress3}
                total3={total3}
                done3={done3}
              />
            </div>

            {/* Right: results */}
            <div>
              {hasResults && (
                <>
                  <StatsBar
                    tokens={tokens}
                    chainsCount={Object.keys(groupTokens(tokens)).length}
                    totalChainsScanned={totalChainsScanned}
                  />

                  {/* Filter toolbar */}
                  <div style={{
                    display: 'flex',
                    gap: 10,
                    marginTop: 16,
                    marginBottom: 16,
                    flexWrap: 'wrap',
                    alignItems: 'center',
                  }}>
                    <div style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 8,
                      background: 'var(--surface)',
                      border: '1px solid var(--border)',
                      borderRadius: 8,
                      padding: '6px 10px',
                      flex: 1,
                      minWidth: 180,
                    }}>
                      <Search size={14} color="var(--text3)" />
                      <input
                        value={filter}
                        onChange={e => setFilter(e.target.value)}
                        placeholder="Filter tokens, chains..."
                        style={{
                          background: 'none',
                          border: 'none',
                          outline: 'none',
                          color: 'var(--text)',
                          fontSize: 13,
                          width: '100%',
                        }}
                      />
                    </div>

                    {/* Source filter */}
                    {(['all', 'ankr', 'moralis', 'rpc'] as const).map(s => (
                      <button
                        key={s}
                        onClick={() => setFilterSource(s)}
                        style={{
                          background: filterSource === s ? 'var(--accent)' : 'var(--surface)',
                          border: `1px solid ${filterSource === s ? 'var(--accent)' : 'var(--border)'}`,
                          borderRadius: 7,
                          padding: '6px 12px',
                          color: filterSource === s ? 'white' : 'var(--text2)',
                          fontSize: 12,
                          fontWeight: 500,
                          cursor: 'pointer',
                          textTransform: 'capitalize',
                        }}
                      >
                        {s}
                      </button>
                    ))}

                    {/* Sort */}
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginLeft: 'auto' }}>
                      <span style={{ fontSize: 12, color: 'var(--text3)' }}>Sort:</span>
                      <button
                        onClick={() => setSortBy(s => s === 'chain' ? 'balance' : 'chain')}
                        style={{
                          background: 'var(--surface)',
                          border: '1px solid var(--border)',
                          borderRadius: 7,
                          padding: '6px 10px',
                          color: 'var(--text2)',
                          fontSize: 12,
                          cursor: 'pointer',
                          display: 'flex',
                          alignItems: 'center',
                          gap: 4,
                        }}
                      >
                        {sortBy === 'chain' ? 'Chain name' : 'USD value'}
                        <ChevronDown size={12} />
                      </button>
                    </div>
                  </div>

                  {filteredTokens.length === 0 ? (
                    <div style={{ textAlign: 'center', padding: '40px 20px', color: 'var(--text3)' }}>
                      No tokens match your filter
                    </div>
                  ) : (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                      {sortedChains.map(([chainName, chainTokens]) => (
                        <ChainGroup
                          key={chainName}
                          chainName={chainName}
                          tokens={chainTokens}
                          defaultOpen={chainTokens.length <= 10}
                        />
                      ))}
                    </div>
                  )}
                </>
              )}

              {scanning && !hasResults && (
                <div style={{
                  background: 'var(--surface)',
                  border: '1px solid var(--border)',
                  borderRadius: 'var(--radius)',
                  padding: '60px 20px',
                  textAlign: 'center',
                }}>
                  <div style={{ fontSize: 32, marginBottom: 12 }}>🔍</div>
                  <div style={{ color: 'var(--text2)', fontSize: 15 }}>Scanning chains...</div>
                  <div style={{ color: 'var(--text3)', fontSize: 13, marginTop: 6 }}>Results appear as they are found</div>
                </div>
              )}

              {status === 'done' && !hasResults && (
                <div style={{
                  background: 'var(--surface)',
                  border: '1px solid var(--border)',
                  borderRadius: 'var(--radius)',
                  padding: '60px 20px',
                  textAlign: 'center',
                }}>
                  <div style={{ fontSize: 32, marginBottom: 12 }}>🌐</div>
                  <div style={{ color: 'var(--text2)', fontSize: 15 }}>No balances found</div>
                  <div style={{ color: 'var(--text3)', fontSize: 13, marginTop: 6 }}>This address has no activity on any scanned chain</div>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Landing state */}
        {status === 'idle' && (
          <div style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))',
            gap: 16,
            maxWidth: 900,
            margin: '0 auto',
          }}>
            {[
              { icon: '🔗', title: 'Ankr API', desc: '38+ chains — ERC-20 & native tokens, no key required' },
              { icon: '🌿', title: 'Moralis API', desc: 'Additional coverage, optional free API key' },
              { icon: '📡', title: 'RPC Fallback', desc: `Native balance on all ${chainsTotal > 0 ? chainsTotal.toLocaleString() : '1000+'} mainnet chains` },
              { icon: '⚡', title: 'Live Streaming', desc: 'Results stream in as they are discovered' },
            ].map(f => (
              <div key={f.title} style={{
                background: 'var(--surface)',
                border: '1px solid var(--border)',
                borderRadius: 'var(--radius)',
                padding: '20px',
              }}>
                <div style={{ fontSize: 24, marginBottom: 10 }}>{f.icon}</div>
                <div style={{ fontWeight: 600, fontSize: 14, marginBottom: 6 }}>{f.title}</div>
                <div style={{ fontSize: 13, color: 'var(--text3)', lineHeight: 1.5 }}>{f.desc}</div>
              </div>
            ))}
          </div>
        )}
      </main>
    </div>
  )
}
