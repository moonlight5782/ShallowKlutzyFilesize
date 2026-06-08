import os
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

# ── Config ──────────────────────────────────────────────────────────────────
CHAINS_FILE       = Path(__file__).parent.parent / "chains.json"
RPC_TIMEOUT       = 5        # seconds per RPC call
CONCURRENCY       = 100      # parallel RPC semaphore slots
BATCH_SIZE        = 50       # chains per gather batch
LOGS_BLOCK_RANGE  = 100_000  # blocks back to search for Transfer events
MIN_LIQUIDITY_USD = 5_000    # DexScreener: ignore pools below this

MORALIS_KEY = os.environ.get("MORALIS_KEY", "")

# ERC-20 Transfer event topic + balanceOf selector
TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
BALANCE_OF_SIG = "0x70a08231"

# ── Ankr ────────────────────────────────────────────────────────────────────
ANKR_URL    = "https://rpc.ankr.com/multichain"
ANKR_CHAINS = [
    "eth","bsc","polygon","fantom","arbitrum","optimism","avalanche",
    "base","gnosis","linea","polygon_zkevm","zksync_era","scroll",
    "mantle","blast","celo","moonbeam","moonriver","harmony",
    "bttc","flare","rollux","syscoin","telos","klaytn","iotex",
    "metis","aurora","cronos","fuse","okc","kcc",
    "canto","evmos","astar","neon","oasis_emerald","xlayer","xai",
]

# Ankr slug → canonical chainId (int) for deduplication
ANKR_CHAIN_IDS: dict[str, int] = {
    "eth": 1, "bsc": 56, "polygon": 137, "fantom": 250,
    "arbitrum": 42161, "optimism": 10, "avalanche": 43114, "base": 8453,
    "gnosis": 100, "linea": 59144, "polygon_zkevm": 1101, "zksync_era": 324,
    "scroll": 534352, "mantle": 5000, "blast": 81457, "celo": 42220,
    "moonbeam": 1284, "moonriver": 1285, "harmony": 1666600000, "bttc": 199,
    "flare": 14, "rollux": 570, "syscoin": 57, "telos": 40, "klaytn": 8217,
    "iotex": 4689, "metis": 1088, "aurora": 1313161554, "cronos": 25,
    "fuse": 122, "okc": 66, "kcc": 321, "canto": 7700, "evmos": 9001,
    "astar": 592, "neon": 245022934, "oasis_emerald": 42262, "xlayer": 196,
    "xai": 660279,
}

# ── CoinGecko: native symbol → coin ID ──────────────────────────────────────
COINGECKO_SYMBOL_MAP: dict[str, str] = {
    "ETH":"ethereum","BNB":"binancecoin","MATIC":"matic-network",
    "POL":"matic-network","AVAX":"avalanche-2","FTM":"fantom",
    "CRO":"crypto-com-chain","GLMR":"moonbeam","MOVR":"moonriver",
    "CELO":"celo","KLAY":"klay-token","METIS":"metis-token",
    "ROSE":"oasis-network","ASTR":"astar","OKT":"oec-token",
    "KCS":"kucoin-shares","FUSE":"fuse-network-token","MNT":"mantle",
    "xDAI":"dai","DAI":"dai","BTTC":"bittorrent","SYS":"syscoin",
    "TLOS":"telos","IOTX":"iotex","EVMOS":"evmos","CANTO":"canto",
    "ONE":"harmony","PLS":"pulsechain","NEON":"neon","ARB":"arbitrum",
    "OP":"optimism","RON":"ronin","FLR":"flare-networks",
    "FLARE":"flare-networks","WAN":"wanchain","BOBA":"boba-network",
    "TOMO":"tomochain","HMY":"harmony","BTT":"bittorrent",
    "ETC":"ethereum-classic","CORE":"coredaoorg","MANTA":"manta-network",
    "MODE":"mode","ZETA":"zetachain","TAIKO":"taiko","SONIC":"sonic-3",
    "S":"sonic-3","CFX":"conflux-token","ELA":"elastos","OAS":"oasys",
    "BONE":"bone-shibaswap","DOGE":"dogecoin","XDC":"xdc-network",
    "KAVA":"kava","CELO":"celo","LUKSO":"lukso-token",
}

# ── Chain cache ──────────────────────────────────────────────────────────────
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
        if any(x in name_lower for x in ["testnet","test net","devnet","staging"]):
            continue
        rpc_url = None
        for rpc in c.get("rpc", []):
            url = rpc.get("url","") if isinstance(rpc, dict) else rpc
            if isinstance(url, str) and url.startswith("https://") and "${" not in url:
                rpc_url = url
                break
        if rpc_url:
            result.append({
                "name":     c.get("name","Unknown"),
                "chainId":  c.get("chainId"),
                "symbol":   c.get("nativeCurrency",{}).get("symbol","?"),
                "rpc":      rpc_url,
                "explorer": next(
                    (e.get("url","") if isinstance(e, dict) else ""
                     for e in (c.get("explorers") or [])), ""
                ),
            })
    _chains_cache = result
    return result


@app.on_event("startup")
async def startup():
    load_chains()
    print(f"✅ Loaded {len(_chains_cache)} mainnet chains")


# ── SSE helper ───────────────────────────────────────────────────────────────
def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


# ══════════════════════════════════════════════════════════════════════════════
# SCAN SOURCES
# ══════════════════════════════════════════════════════════════════════════════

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
            msg = err.get("message","Ankr error") if isinstance(err, dict) else str(err)
            return results, msg

        results.extend(data.get("result",{}).get("assets",[]))
        next_page = data.get("result",{}).get("nextPageToken")
        if not next_page or next_page == page_token:
            break
        page_token = next_page

    found = [a for a in results if float(a.get("balance",0)) > 0]
    return found, None


async def moralis_get_tokens(session: aiohttp.ClientSession, address: str, api_key: str):
    """
    Moralis v1 API — all mainnets in one paginated request.
    Returns (results, error_str|None).
    """
    if not api_key:
        return [], "No API key"

    results = []
    cursor = None
    headers = {"X-Api-Key": api_key}

    while True:
        params: dict = {
            "chains": "mainnets",
            "excludeSpam": "false",
            "excludeUnverifiedContracts": "false",
            "excludeNative": "false",
            "limit": 1000,
        }
        if cursor:
            params["cursor"] = cursor

        try:
            async with session.get(
                f"https://api.moralis.com/v1/wallets/{address}/tokens",
                params=params, headers=headers,
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                if resp.status == 401:
                    return results, "Invalid API key (401)"
                if resp.status not in (200, 206):
                    txt = await resp.text()
                    return results, f"HTTP {resp.status}: {txt[:200]}"
                data = await resp.json()
        except Exception as e:
            return results, str(e)

        for t in data.get("result", []):
            raw = int(t.get("balanceRaw","0") or "0")
            if raw <= 0:
                continue

            decimals     = t.get("decimals") or 18
            is_native    = t.get("nativeToken", False)
            chain_id_hex = t.get("chainId","")

            # Look up display name + native symbol from our chain list
            chain_name    = chain_id_hex
            native_symbol = t.get("symbol","?")
            if chain_id_hex.startswith("0x"):
                cid_int = int(chain_id_hex, 16)
                for c in _chains_cache:
                    if c["chainId"] == cid_int:
                        chain_name = c["name"]
                        if is_native:
                            native_symbol = c["symbol"]
                        break

            results.append({
                "blockchain":      chain_name,
                "chainId":         chain_id_hex,
                "tokenType":       "NATIVE" if is_native else "ERC20",
                "tokenSymbol":     native_symbol if is_native else t.get("symbol","?"),
                "tokenName":       t.get("name",""),
                "balance":         str(raw / (10 ** decimals)),
                "balanceUsd":      str(t.get("usdValue") or "0"),
                "contractAddress": t.get("tokenAddress") or "",
                "possibleSpam":    t.get("possibleSpam", False),
            })

        cursor = data.get("cursor")
        if not cursor or not data.get("result"):
            break

    return results, None


def _decode_symbol(hex_str: str) -> str:
    """Try ABI string decode, then bytes32 fallback."""
    if not hex_str or hex_str in ("0x",""):
        return "?"
    raw = hex_str[2:]
    # ABI-encoded string: offset (32B) + length (32B) + data
    if len(raw) >= 128:
        try:
            str_len = min(int(raw[64:128], 16), 100)
            str_hex = raw[128:128 + str_len * 2]
            s = bytes.fromhex(str_hex).decode("utf-8", errors="ignore").strip("\x00").strip()
            if s:
                return s
        except Exception:
            pass
    # bytes32 fallback
    if len(raw) >= 64:
        try:
            s = bytes.fromhex(raw[:64]).decode("utf-8", errors="ignore").strip("\x00").strip()
            if s and all(32 <= ord(ch) < 127 for ch in s):
                return s
        except Exception:
            pass
    return "?"


async def scan_chain_full(session: aiohttp.ClientSession, chain: dict,
                          address: str, sem: asyncio.Semaphore) -> list[dict]:
    """
    Full scan of one chain:
      1. eth_getBalance  — native token
      2. eth_blockNumber → eth_getLogs (Transfer to=address) → unique contracts
      3. balanceOf + symbol() + decimals() for each contract
    Returns list of found token dicts.
    """
    found: list[dict] = []
    rpc          = chain["rpc"]
    addr_padded  = "0x000000000000000000000000" + address[2:].lower()
    data_field   = BALANCE_OF_SIG + "000000000000000000000000" + address[2:].lower()

    async with sem:
        # 1. Native balance ─────────────────────────────────────────────────
        try:
            async with session.post(
                rpc,
                json={"jsonrpc":"2.0","method":"eth_getBalance",
                      "params":[address,"latest"],"id":1},
                timeout=aiohttp.ClientTimeout(total=RPC_TIMEOUT),
            ) as resp:
                d   = await resp.json(content_type=None)
                res = d.get("result","0x0") or "0x0"
                if res not in ("0x","0x0",""):
                    wei = int(res, 16)
                    if wei > 0:
                        found.append({
                            "blockchain":      chain["name"],
                            "chainId":         chain["chainId"],
                            "tokenSymbol":     chain["symbol"],
                            "tokenType":       "NATIVE",
                            "tokenName":       "Native",
                            "balance":         str(wei / 1e18),
                            "balanceUsd":      "0",
                            "contractAddress": "",
                            "explorer":        chain.get("explorer",""),
                        })
        except Exception:
            return found   # RPC unreachable — give up on this chain

        # 2. Current block number ───────────────────────────────────────────
        try:
            async with session.post(
                rpc,
                json={"jsonrpc":"2.0","method":"eth_blockNumber","params":[],"id":2},
                timeout=aiohttp.ClientTimeout(total=RPC_TIMEOUT),
            ) as resp:
                d  = await resp.json(content_type=None)
                bn = d.get("result")
                if not bn:
                    return found
                current_block = int(bn, 16)
        except Exception:
            return found

        # 3. eth_getLogs: Transfer events where topic[2] = our address ──────
        from_block = max(0, current_block - LOGS_BLOCK_RANGE)
        try:
            async with session.post(
                rpc,
                json={
                    "jsonrpc":"2.0","method":"eth_getLogs","id":3,
                    "params":[{
                        "fromBlock": hex(from_block),
                        "toBlock":   hex(current_block),
                        "topics":    [TRANSFER_TOPIC, None, addr_padded],
                    }],
                },
                timeout=aiohttp.ClientTimeout(total=RPC_TIMEOUT * 2),
            ) as resp:
                d    = await resp.json(content_type=None)
                logs = d.get("result")
                if not logs or not isinstance(logs, list):
                    return found
        except Exception:
            return found

        # Unique contract addresses that sent us tokens
        contracts = list({log.get("address","").lower()
                          for log in logs if log.get("address")})
        if not contracts:
            return found

        # 4. balanceOf for all contracts in parallel ─────────────────────────
        async def bal_of(contract: str) -> tuple[str, str]:
            try:
                async with session.post(
                    rpc,
                    json={"jsonrpc":"2.0","method":"eth_call","id":4,
                          "params":[{"to": contract,"data": data_field},"latest"]},
                    timeout=aiohttp.ClientTimeout(total=RPC_TIMEOUT),
                ) as resp:
                    d = await resp.json(content_type=None)
                    return contract, d.get("result","0x0") or "0x0"
            except Exception:
                return contract, "0x0"

        bal_results = await asyncio.gather(*[bal_of(c) for c in contracts])

        # 5. For each non-zero balance: fetch symbol + decimals ──────────────
        ZERO_RESULTS = {"0x","0x0","","0x" + "0"*64}
        for contract, bal_hex in bal_results:
            if bal_hex in ZERO_RESULTS:
                continue
            try:
                bal = int(bal_hex, 16)
            except Exception:
                continue
            if bal <= 0:
                continue

            symbol   = "?"
            decimals = 18

            # symbol()
            try:
                async with session.post(
                    rpc,
                    json={"jsonrpc":"2.0","method":"eth_call","id":5,
                          "params":[{"to":contract,"data":"0x95d89b41"},"latest"]},
                    timeout=aiohttp.ClientTimeout(total=RPC_TIMEOUT),
                ) as resp:
                    d = await resp.json(content_type=None)
                    symbol = _decode_symbol(d.get("result","")) or "?"
            except Exception:
                pass

            # decimals()
            try:
                async with session.post(
                    rpc,
                    json={"jsonrpc":"2.0","method":"eth_call","id":6,
                          "params":[{"to":contract,"data":"0x313ce567"},"latest"]},
                    timeout=aiohttp.ClientTimeout(total=RPC_TIMEOUT),
                ) as resp:
                    d      = await resp.json(content_type=None)
                    dec_h  = d.get("result","")
                    if dec_h and dec_h not in ("0x",""):
                        dec = int(dec_h, 16)
                        decimals = dec if 0 < dec <= 30 else 18
            except Exception:
                pass

            found.append({
                "blockchain":      chain["name"],
                "chainId":         chain["chainId"],
                "tokenSymbol":     symbol,
                "tokenType":       "ERC20",
                "tokenName":       symbol,
                "balance":         str(bal / (10 ** decimals)),
                "balanceUsd":      "0",
                "contractAddress": contract,
                "explorer":        chain.get("explorer",""),
            })

    return found


# ══════════════════════════════════════════════════════════════════════════════
# PRICING SERVICES
# ══════════════════════════════════════════════════════════════════════════════

async def coingecko_native_prices(session: aiohttp.ClientSession,
                                   symbols: list[str]) -> dict[str, float]:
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
        price = data.get(cg_id,{}).get("usd",0)
        if price:
            result[sym] = float(price)
    return result


async def dexscreener_prices(session: aiohttp.ClientSession,
                              tokens: list[dict]) -> dict[str, float]:
    addrs = list({t["contractAddress"].lower()
                  for t in tokens if t.get("contractAddress")})
    if not addrs:
        return {}

    prices: dict[str, float] = {}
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
                    by_addr: dict[str, list] = {}
                    for p in pairs:
                        liq = float((p.get("liquidity") or {}).get("usd",0))
                        if liq < MIN_LIQUIDITY_USD:
                            continue
                        addr = (p.get("baseToken") or {}).get("address","").lower()
                        if addr:
                            by_addr.setdefault(addr,[]).append(
                                (liq, float(p.get("priceUsd") or 0))
                            )
                    for addr, candidates in by_addr.items():
                        best = max(candidates, key=lambda x: x[0])[1]
                        if best > 0:
                            prices[addr] = best
            except Exception:
                pass

    batch_size = 30
    await asyncio.gather(*[fetch_batch(addrs[i:i+batch_size])
                           for i in range(0, len(addrs), batch_size)])
    return prices


# ══════════════════════════════════════════════════════════════════════════════
# MAIN SSE STREAM
# ══════════════════════════════════════════════════════════════════════════════

@app.get("/api/check")
async def check_balances(address: str = Query(...)):
    async def stream() -> AsyncGenerator[str, None]:
        chains    = load_chains()
        connector = aiohttp.TCPConnector(limit=CONCURRENCY, ssl=False)
        all_tokens: list[dict] = []

        async with aiohttp.ClientSession(connector=connector) as session:

            # ── Phase 1 — Ankr ────────────────────────────────────────────
            yield sse("phase", {"phase": 1, "label": "Ankr API",
                                "detail": f"Checking {len(ANKR_CHAINS)} chains — ERC-20 + native..."})
            ankr_found, ankr_err = await ankr_get_tokens(session, address)
            for item in ankr_found:
                tok = {**item, "source": "ankr"}
                all_tokens.append(tok)
                yield sse("token", tok)
            yield sse("phase_done", {"phase": 1, "count": len(ankr_found), "error": ankr_err})

            # Ankr covered chain IDs (for deduplication)
            ankr_covered: set[int] = {ANKR_CHAIN_IDS[s] for s in ANKR_CHAINS
                                      if s in ANKR_CHAIN_IDS}

            # ── Phase 2 — Moralis v1 (all mainnets, one request) ──────────
            moralis_covered: set[int] = set()
            if MORALIS_KEY:
                yield sse("phase", {"phase": 2, "label": "Moralis API",
                                    "detail": "All mainnets — ERC-20 + native (one request)..."})
                moralis_found, moralis_err = await moralis_get_tokens(
                    session, address, MORALIS_KEY)

                # Deduplicate against Ankr (skip chains Ankr already covered)
                emitted = 0
                for item in moralis_found:
                    chain_id_hex = item.get("chainId","")
                    if chain_id_hex.startswith("0x"):
                        cid = int(chain_id_hex, 16)
                        moralis_covered.add(cid)
                        if cid in ankr_covered:
                            continue   # Ankr already has this chain
                    tok = {**item, "source": "moralis"}
                    all_tokens.append(tok)
                    yield sse("token", tok)
                    emitted += 1
                yield sse("phase_done", {"phase": 2, "count": emitted, "error": moralis_err})
            else:
                yield sse("phase", {"phase": 2, "label": "Moralis API",
                                    "detail": "Skipped (no API key configured)"})
                yield sse("phase_done", {"phase": 2, "count": 0, "error": "No key"})

            # ── Phase 3 — RPC Full Scan (native + ERC-20 via logs) ────────
            covered = ankr_covered | moralis_covered
            remaining = [c for c in chains
                         if c["chainId"] not in covered]

            yield sse("phase", {"phase": 3, "label": "RPC Full Scan",
                                "detail": f"Native + ERC-20 via logs on {len(remaining)} chains..."})

            sem = asyncio.Semaphore(CONCURRENCY)
            done_count = rpc_token_count = 0
            total_remaining = len(remaining)

            for i in range(0, total_remaining, BATCH_SIZE):
                batch      = remaining[i:i+BATCH_SIZE]
                batch_tasks = [scan_chain_full(session, c, address, sem) for c in batch]
                results    = await asyncio.gather(*batch_tasks, return_exceptions=True)
                done_count += len(results)
                for chain_results in results:
                    if not isinstance(chain_results, list):
                        continue
                    for r in chain_results:
                        rpc_token_count += 1
                        tok = {**r, "source": "rpc"}
                        all_tokens.append(tok)
                        yield sse("token", tok)
                pct = round(done_count / max(total_remaining, 1) * 100)
                yield sse("progress", {"phase": 3, "done": done_count,
                                       "total": total_remaining, "pct": pct})

            yield sse("phase_done", {"phase": 3, "count": rpc_token_count, "error": None})

            # ── Phase 4 — Pricing ─────────────────────────────────────────
            yield sse("phase", {"phase": 4, "label": "Pricing",
                                "detail": "CoinGecko (native) + DexScreener (ERC-20)..."})
            priced_count = 0

            # 4a. CoinGecko — unpriced native tokens
            native_unpriced = [
                t for t in all_tokens
                if t.get("tokenType") == "NATIVE"
                and float(t.get("balanceUsd","0")) == 0
            ]
            native_symbols = list({t["tokenSymbol"] for t in native_unpriced
                                   if t.get("tokenSymbol")})
            if native_symbols:
                cg_prices = await coingecko_native_prices(session, native_symbols)
                for tok in native_unpriced:
                    sym   = tok.get("tokenSymbol","")
                    price = cg_prices.get(sym, 0)
                    if price > 0:
                        bal     = float(tok.get("balance",0))
                        usd_val = str(round(bal * price, 6))
                        yield sse("price_update", {
                            "blockchain":      tok.get("blockchain") or tok.get("chain"),
                            "tokenSymbol":     sym,
                            "tokenType":       "NATIVE",
                            "contractAddress": "",
                            "priceUsd":        price,
                            "balanceUsd":      usd_val,
                        })
                        priced_count += 1

            # 4b. DexScreener — unpriced ERC-20 tokens
            erc20_unpriced = [
                t for t in all_tokens
                if t.get("tokenType") == "ERC20"
                and float(t.get("balanceUsd","0")) == 0
                and t.get("contractAddress")
            ]
            if erc20_unpriced:
                ds_prices = await dexscreener_prices(session, erc20_unpriced)
                for tok in erc20_unpriced:
                    addr  = tok.get("contractAddress","").lower()
                    price = ds_prices.get(addr, 0)
                    if price > 0:
                        bal     = float(tok.get("balance",0))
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
        headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"},
    )


@app.get("/api/chains/count")
def chains_count():
    return {"count": len(load_chains())}


@app.get("/api/moralis/status")
def moralis_status():
    return {"configured": bool(MORALIS_KEY)}
