import json
import asyncio
import aiohttp
from pathlib import Path
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from typing import AsyncGenerator

app = FastAPI(title="ChainScan API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Config ─────────────────────────────────────────────────────────────
CHAINS_FILE  = Path(__file__).parent.parent / "chains.json"
RPC_TIMEOUT  = 5
CONCURRENCY  = 100
MIN_LIQUIDITY_USD = 5_000   # DexScreener: ignore pools with < $5k liquidity

# ── Ankr ────────────────────────────────────────────────────────────────
ANKR_URL = "https://rpc.ankr.com/multichain"
ANKR_CHAINS = [
    "eth","bsc","polygon","fantom","arbitrum","optimism","avalanche",
    "base","gnosis","linea","polygon_zkevm","zksync_era","scroll",
    "mantle","blast","celo","moonbeam","moonriver","harmony",
    "bttc","flare","rollux","syscoin","telos","klaytn","iotex",
    "metis","aurora","cronos","fuse","okc","kcc",
    "canto","evmos","astar","neon","oasis_emerald",
]

# ── Moralis ──────────────────────────────────────────────────────────────
# (chain_hex → (display_name, native_symbol))
MORALIS_CHAINS: dict[str, tuple[str, str]] = {
    "0x1":        ("Ethereum",      "ETH"),
    "0x38":       ("BNB Chain",     "BNB"),
    "0x89":       ("Polygon",       "MATIC"),
    "0xa4b1":     ("Arbitrum",      "ETH"),
    "0xa":        ("Optimism",      "ETH"),
    "0x2105":     ("Base",          "ETH"),
    "0xa86a":     ("Avalanche",     "AVAX"),
    "0xfa":       ("Fantom",        "FTM"),
    "0x64":       ("Gnosis",        "xDAI"),
    "0xe708":     ("Linea",         "ETH"),
    "0x144":      ("zkSync Era",    "ETH"),
    "0x44d":      ("Polygon zkEVM", "ETH"),
    "0x868b":     ("Blast",         "ETH"),
    "0x1388":     ("Mantle",        "MNT"),
    "0xa4ec":     ("Celo",          "CELO"),
    "0x505":      ("Moonbeam",      "GLMR"),
    "0x19":       ("Cronos",        "CRO"),
    "0x4e454152": ("Aurora",        "ETH"),
    "0x2019":     ("Klaytn",        "KLAY"),
    "0x4d2":      ("Ronin",         "RON"),
    "0x171":      ("PulseChain",    "PLS"),
    "0x6f":       ("Metis",         "METIS"),
    "0xa9":       ("Scroll",        "ETH"),
}

# ── CoinGecko: native token symbol → CoinGecko coin ID ─────────────────
COINGECKO_SYMBOL_MAP: dict[str, str | None] = {
    "ETH":   "ethereum",
    "BNB":   "binancecoin",
    "MATIC": "matic-network",
    "POL":   "matic-network",
    "AVAX":  "avalanche-2",
    "FTM":   "fantom",
    "CRO":   "crypto-com-chain",
    "GLMR":  "moonbeam",
    "MOVR":  "moonriver",
    "CELO":  "celo",
    "KLAY":  "klay-token",
    "METIS": "metis-token",
    "ROSE":  "oasis-network",
    "ASTR":  "astar",
    "OKT":   "oec-token",
    "KCS":   "kucoin-shares",
    "FUSE":  "fuse-network-token",
    "MNT":   "mantle",
    "xDAI":  "dai",
    "DAI":   "dai",
    "BTTC":  "bittorrent",
    "SYS":   "syscoin",
    "TLOS":  "telos",
    "IOTX":  "iotex",
    "EVMOS": "evmos",
    "CANTO": "canto",
    "ONE":   "harmony",
    "PLS":   "pulsechain",
    "NEON":  "neon",
    "ARB":   "arbitrum",
    "OP":    "optimism",
    "RON":   "ronin",
    "FLR":   "flare-networks",
    "FLARE": "flare-networks",
    "WAN":   "wanchain",
    "BOBA":  "boba-network",
    "TOMO":  "tomochain",
    "HMY":   "harmony",
    "BTT":   "bittorrent",
    "ETC":   "ethereum-classic",
    "CORE":  "coredaoorg",
    "MANTA": "manta-network",
    "MODE":  "mode",
    "ZETA":  "zetachain",
    "TAIKO": "taiko",
    "SONIC": "sonic-3",
    "S":     "sonic-3",
    "POL":   "matic-network",
    "CFX":   "conflux-token",
    "KON":   "kronos-dao",
    "ELA":   "elastos",
    "OAS":   "oasys",
    "BONE":  "bone-shibaswap",
    "DOGE":  "dogecoin",
}

# ── Chain cache ─────────────────────────────────────────────────────────
_chains_cache: list[dict] = []

def load_chains() -> list[dict]:
    global _chains_cache
    if _chains_cache:
        return _chains_cache
    with open(CHAINS_FILE) as f:
        raw = json.load(f)
    result = []
    for c in raw:
        if c.get("testnet") or c.get("isTestnet"):
            continue
        name_lower = c.get("name", "").lower()
        if any(x in name_lower for x in ["testnet", "test net", "devnet", "staging"]):
            continue
        rpc_url = None
        for rpc in c.get("rpc", []):
            url = rpc.get("url", "") if isinstance(rpc, dict) else rpc
            if isinstance(url, str) and url.startswith("https://") and "${" not in url:
                rpc_url = url
                break
        if rpc_url:
            result.append({
                "name":     c.get("name", "Unknown"),
                "chainId":  c.get("chainId"),
                "symbol":   c.get("nativeCurrency", {}).get("symbol", "?"),
                "rpc":      rpc_url,
                "explorer": next(
                    (e.get("url", "") if isinstance(e, dict) else ""
                     for e in (c.get("explorers") or [])),
                    ""
                ),
            })
    _chains_cache = result
    return result


@app.on_event("startup")
async def startup():
    load_chains()
    print(f"✅ Loaded {len(_chains_cache)} mainnet chains")


# ── SSE helper ──────────────────────────────────────────────────────────
def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


# ══════════════════════════════════════════════════════════════════════════
# SCAN SOURCES
# ══════════════════════════════════════════════════════════════════════════

async def ankr_get_tokens(session: aiohttp.ClientSession, address: str):
    results, page_token = [], None
    while True:
        payload = {
            "jsonrpc": "2.0",
            "method": "ankr_getAccountBalance",
            "params": {
                "walletAddress": address,
                "blockchain": ANKR_CHAINS,
                "onlyWhitelisted": False,
            },
            "id": 1,
        }
        if page_token:
            payload["params"]["pageToken"] = page_token
        try:
            async with session.post(ANKR_URL, json=payload,
                                    timeout=aiohttp.ClientTimeout(total=30)) as resp:
                data = await resp.json()
        except Exception as e:
            return results, str(e)

        if "error" in data:
            err = data["error"]
            msg = err.get("message", "Ankr error") if isinstance(err, dict) else str(err)
            return results, msg

        results.extend(data.get("result", {}).get("assets", []))
        next_page = data.get("result", {}).get("nextPageToken")
        if not next_page or next_page == page_token:
            break
        page_token = next_page

    found = [a for a in results if float(a.get("balance", 0)) > 0]
    return found, None


async def moralis_get_tokens(session: aiohttp.ClientSession, address: str, api_key: str):
    if not api_key:
        return [], "No API key"
    results = []
    headers = {"X-API-Key": api_key}

    for chain_id, (chain_name, native_symbol) in MORALIS_CHAINS.items():
        # Native balance
        try:
            async with session.get(
                f"https://deep-index.moralis.io/api/v2.2/{address}/balance",
                params={"chain": chain_id}, headers=headers,
                timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status == 200:
                    d = await resp.json()
                    bal_wei = int(d.get("balance", "0"))
                    if bal_wei > 0:
                        results.append({
                            "blockchain":      chain_name,
                            "chainId":         chain_id,
                            "tokenType":       "NATIVE",
                            "tokenSymbol":     native_symbol,
                            "tokenName":       "Native",
                            "balance":         str(bal_wei / 1e18),
                            "balanceUsd":      "0",
                            "contractAddress": "",
                        })
        except Exception:
            pass

        # ERC-20 tokens
        try:
            cursor = None
            while True:
                params: dict = {"chain": chain_id, "limit": 100}
                if cursor:
                    params["cursor"] = cursor
                async with session.get(
                    f"https://deep-index.moralis.io/api/v2.2/{address}/erc20",
                    params=params, headers=headers,
                    timeout=aiohttp.ClientTimeout(total=10)
                ) as resp:
                    if resp.status != 200:
                        break
                    d = await resp.json()
                    tokens = d.get("result", [])
                    for t in tokens:
                        decimals = int(t.get("decimals", 18) or 18)
                        raw = int(t.get("balance", "0") or "0")
                        if raw > 0:
                            results.append({
                                "blockchain":      chain_name,
                                "chainId":         chain_id,
                                "tokenType":       "ERC20",
                                "tokenSymbol":     t.get("symbol", "?"),
                                "tokenName":       t.get("name", ""),
                                "balance":         str(raw / (10 ** decimals)),
                                "balanceUsd":      "0",
                                "contractAddress": t.get("token_address", ""),
                            })
                    cursor = d.get("cursor")
                    if not cursor or not tokens:
                        break
        except Exception:
            pass

    return results, None


async def check_native(session: aiohttp.ClientSession, chain: dict,
                       address: str, sem: asyncio.Semaphore):
    async with sem:
        try:
            async with session.post(
                chain["rpc"],
                json={"jsonrpc":"2.0","method":"eth_getBalance",
                      "params":[address,"latest"],"id":1},
                timeout=aiohttp.ClientTimeout(total=RPC_TIMEOUT)
            ) as resp:
                data = await resp.json(content_type=None)
                result = data.get("result", "0x0") or "0x0"
                if result not in ("0x", "0x0", ""):
                    balance_wei = int(result, 16)
                    if balance_wei > 0:
                        return {
                            "chain":           chain["name"],
                            "chainId":         chain["chainId"],
                            "tokenSymbol":     chain["symbol"],
                            "tokenType":       "NATIVE",
                            "tokenName":       "Native",
                            "balance":         str(balance_wei / 1e18),
                            "balanceUsd":      "0",
                            "contractAddress": "",
                            "explorer":        chain.get("explorer", ""),
                        }
        except Exception:
            pass
        return None


# ══════════════════════════════════════════════════════════════════════════
# PRICING SERVICES
# ══════════════════════════════════════════════════════════════════════════

async def coingecko_native_prices(session: aiohttp.ClientSession,
                                   symbols: list[str]) -> dict[str, float]:
    """Batch-fetch USD prices for native token symbols via CoinGecko (free API)."""
    sym_to_id = {s: COINGECKO_SYMBOL_MAP[s]
                 for s in symbols if COINGECKO_SYMBOL_MAP.get(s)}
    if not sym_to_id:
        return {}

    ids_unique = list(set(sym_to_id.values()))
    try:
        async with session.get(
            "https://api.coingecko.com/api/v3/simple/price",
            params={"ids": ",".join(ids_unique), "vs_currencies": "usd"},
            timeout=aiohttp.ClientTimeout(total=15),
            headers={"Accept": "application/json"},
        ) as resp:
            if resp.status != 200:
                return {}
            data = await resp.json()
    except Exception:
        return {}

    result: dict[str, float] = {}
    for sym, cg_id in sym_to_id.items():
        price = data.get(cg_id, {}).get("usd", 0)
        if price:
            result[sym] = float(price)
    return result


async def dexscreener_prices(session: aiohttp.ClientSession,
                              tokens: list[dict]) -> dict[str, float]:
    """
    Fetch USD prices for ERC-20 tokens from DexScreener.
    tokens: list of {contractAddress, tokenSymbol}
    Returns: {contractAddress.lower() → price_usd}
    """
    addrs = list({t["contractAddress"].lower()
                  for t in tokens if t.get("contractAddress")})
    if not addrs:
        return {}

    prices: dict[str, float] = {}
    batch_size = 30
    sem = asyncio.Semaphore(5)

    async def fetch_batch(batch: list[str]):
        async with sem:
            try:
                url = "https://api.dexscreener.com/latest/dex/tokens/" + ",".join(batch)
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                    if resp.status != 200:
                        return
                    data = await resp.json()
                    pairs = data.get("pairs") or []
                    # group by baseToken address, pick pair with highest liquidity
                    by_addr: dict[str, list] = {}
                    for p in pairs:
                        liq = float((p.get("liquidity") or {}).get("usd", 0))
                        if liq < MIN_LIQUIDITY_USD:
                            continue
                        addr = (p.get("baseToken") or {}).get("address", "").lower()
                        if addr:
                            by_addr.setdefault(addr, []).append((liq, float(p.get("priceUsd") or 0)))
                    for addr, candidates in by_addr.items():
                        best_price = max(candidates, key=lambda x: x[0])[1]
                        if best_price > 0:
                            prices[addr] = best_price
            except Exception:
                pass

    tasks = [fetch_batch(addrs[i:i+batch_size])
             for i in range(0, len(addrs), batch_size)]
    await asyncio.gather(*tasks)
    return prices


# ══════════════════════════════════════════════════════════════════════════
# MAIN SSE STREAM
# ══════════════════════════════════════════════════════════════════════════

@app.get("/api/check")
async def check_balances(
    address: str = Query(...),
    moralis_key: str = Query(default=""),
):
    async def stream() -> AsyncGenerator[str, None]:
        chains = load_chains()
        connector = aiohttp.TCPConnector(limit=CONCURRENCY, ssl=False)

        # Keep track of every token emitted for the pricing phase
        all_tokens: list[dict] = []

        async with aiohttp.ClientSession(connector=connector) as session:

            # ── Phase 1 — Ankr ────────────────────────────────────────────
            yield sse("phase", {"phase": 1, "label": "Ankr API",
                                "detail": f"Checking {len(ANKR_CHAINS)} chains — ERC-20 + native tokens..."})
            ankr_found, ankr_err = await ankr_get_tokens(session, address)
            for item in ankr_found:
                tok = {**item, "source": "ankr"}
                all_tokens.append(tok)
                yield sse("token", tok)
            yield sse("phase_done", {"phase": 1, "count": len(ankr_found), "error": ankr_err})

            # ── Phase 2 — Moralis ─────────────────────────────────────────
            if moralis_key:
                yield sse("phase", {"phase": 2, "label": "Moralis API",
                                    "detail": f"Checking {len(MORALIS_CHAINS)} additional chains..."})
                moralis_found, moralis_err = await moralis_get_tokens(session, address, moralis_key)
                ankr_chain_names = {a.get("blockchain","").lower() for a in ankr_found}
                deduped = []
                for item in moralis_found:
                    if item.get("blockchain","").lower() not in ankr_chain_names:
                        deduped.append(item)
                        tok = {**item, "source": "moralis"}
                        all_tokens.append(tok)
                        yield sse("token", tok)
                yield sse("phase_done", {"phase": 2, "count": len(deduped), "error": moralis_err})
            else:
                yield sse("phase", {"phase": 2, "label": "Moralis API", "detail": "Skipped (no API key)"})
                yield sse("phase_done", {"phase": 2, "count": 0, "error": "No key provided"})

            # ── Phase 3 — RPC fallback ────────────────────────────────────
            ankr_chain_names = {a.get("blockchain","").lower() for a in ankr_found}
            remaining_chains = [c for c in chains if c["name"].lower() not in ankr_chain_names]

            yield sse("phase", {"phase": 3, "label": "RPC Fallback",
                                "detail": f"Native balances on {len(remaining_chains)} chains..."})

            sem = asyncio.Semaphore(CONCURRENCY)
            done_count = rpc_found = 0
            batch_size = 50
            total_remaining = len(remaining_chains)

            for i in range(0, total_remaining, batch_size):
                batch = remaining_chains[i:i+batch_size]
                batch_tasks = [check_native(session, c, address, sem) for c in batch]
                results = await asyncio.gather(*batch_tasks, return_exceptions=True)
                done_count += len(results)
                for r in results:
                    if r and not isinstance(r, Exception):
                        rpc_found += 1
                        tok = {**r, "source": "rpc"}
                        all_tokens.append(tok)
                        yield sse("token", tok)
                pct = round(done_count / max(total_remaining, 1) * 100)
                yield sse("progress", {"phase": 3, "done": done_count,
                                       "total": total_remaining, "pct": pct})

            yield sse("phase_done", {"phase": 3, "count": rpc_found, "error": None})

            # ── Phase 4 — Pricing ─────────────────────────────────────────
            yield sse("phase", {"phase": 4, "label": "Pricing",
                                "detail": "Fetching USD values via CoinGecko & DexScreener..."})

            priced_count = 0

            # 4a. CoinGecko — native tokens without a USD price
            native_unpriced = [
                t for t in all_tokens
                if t.get("tokenType") == "NATIVE"
                and float(t.get("balanceUsd", 0)) == 0
            ]
            native_symbols = list({t["tokenSymbol"] for t in native_unpriced
                                    if t.get("tokenSymbol")})

            if native_symbols:
                cg_prices = await coingecko_native_prices(session, native_symbols)
                for tok in native_unpriced:
                    sym = tok.get("tokenSymbol", "")
                    price = cg_prices.get(sym, 0)
                    if price > 0:
                        bal = float(tok.get("balance", 0))
                        usd_val = str(round(bal * price, 6))
                        # identify token for frontend
                        yield sse("price_update", {
                            "blockchain":      tok.get("blockchain") or tok.get("chain"),
                            "tokenSymbol":     sym,
                            "tokenType":       "NATIVE",
                            "contractAddress": "",
                            "priceUsd":        price,
                            "balanceUsd":      usd_val,
                        })
                        priced_count += 1

            # 4b. DexScreener — ERC-20 tokens without a USD price
            erc20_unpriced = [
                t for t in all_tokens
                if t.get("tokenType") == "ERC20"
                and float(t.get("balanceUsd", 0)) == 0
                and t.get("contractAddress")
            ]

            if erc20_unpriced:
                ds_prices = await dexscreener_prices(session, erc20_unpriced)
                for tok in erc20_unpriced:
                    addr = tok.get("contractAddress", "").lower()
                    price = ds_prices.get(addr, 0)
                    if price > 0:
                        bal = float(tok.get("balance", 0))
                        usd_val = str(round(bal * price, 6))
                        yield sse("price_update", {
                            "blockchain":      tok.get("blockchain") or tok.get("chain"),
                            "tokenSymbol":     tok.get("tokenSymbol"),
                            "tokenType":       "ERC20",
                            "contractAddress": tok.get("contractAddress"),
                            "priceUsd":        price,
                            "balanceUsd":      usd_val,
                        })
                        priced_count += 1

            yield sse("phase_done", {"phase": 4, "count": priced_count, "error": None})

        yield sse("done", {"total_chains_scanned": len(chains)})

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/chains/count")
def chains_count():
    return {"count": len(load_chains())}
