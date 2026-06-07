import json
import asyncio
import aiohttp
import time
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
CHAINS_FILE = Path(__file__).parent.parent / "chains.json"
RPC_TIMEOUT  = 5
CONCURRENCY  = 100

ANKR_URL = "https://rpc.ankr.com/multichain"
ANKR_CHAINS = [
    "eth","bsc","polygon","fantom","arbitrum","optimism","avalanche",
    "base","gnosis","linea","polygon_zkevm","zksync_era","scroll",
    "mantle","blast","celo","moonbeam","moonriver","harmony",
    "bttc","flare","rollux","syscoin","telos","klaytn","iotex",
    "metis","aurora","cronos","fuse","okc","kcc",
    "canto","evmos","astar","neon","oasis_emerald",
]

MORALIS_CHAINS = {
    "0x1":        "Ethereum",
    "0x38":       "BNB Chain",
    "0x89":       "Polygon",
    "0xa4b1":     "Arbitrum",
    "0xa":        "Optimism",
    "0x2105":     "Base",
    "0xa86a":     "Avalanche",
    "0xfa":       "Fantom",
    "0x64":       "Gnosis",
    "0xe708":     "Linea",
    "0x144":      "zkSync Era",
    "0x44d":      "Polygon zkEVM",
    "0x868b":     "Blast",
    "0x1388":     "Mantle",
    "0xa4ec":     "Celo",
    "0x505":      "Moonbeam",
    "0x19":       "Cronos",
    "0x4e454152": "Aurora",
    "0x2019":     "Klaytn",
    "0x4d2":      "Ronin",
    "0x171":      "PulseChain",
    "0x6f":       "Metis",
    "0xa9":       "Scroll",
}

# ── Load chains once at startup ────────────────────────────────────────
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
                "name": c.get("name", "Unknown"),
                "chainId": c.get("chainId"),
                "symbol": c.get("nativeCurrency", {}).get("symbol", "?"),
                "rpc": rpc_url,
                "explorer": next(
                (e.get("url", "") if isinstance(e, dict) else "" for e in (c.get("explorers") or [])),
                ""
            ),
            })

    _chains_cache = result
    return result


@app.on_event("startup")
async def startup():
    load_chains()
    print(f"✅ Loaded {len(_chains_cache)} mainnet chains")


# ── SSE helpers ────────────────────────────────────────────────────────
def sse(event: str, data: dict) -> str:
    payload = json.dumps(data)
    return f"event: {event}\ndata: {payload}\n\n"


# ── Ankr ───────────────────────────────────────────────────────────────
async def ankr_get_tokens(session: aiohttp.ClientSession, address: str):
    results = []
    page_token = None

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
            async with session.post(
                ANKR_URL,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=30)
            ) as resp:
                data = await resp.json()
        except Exception as e:
            return results, str(e)

        if "error" in data:
            err = data["error"]
            msg = err.get("message", "Ankr error") if isinstance(err, dict) else str(err)
            return results, msg

        assets = data.get("result", {}).get("assets", [])
        results.extend(assets)

        next_page = data.get("result", {}).get("nextPageToken")
        if not next_page or next_page == page_token:
            break
        page_token = next_page

    found = [a for a in results if float(a.get("balance", 0)) > 0]
    return found, None


# ── Moralis ────────────────────────────────────────────────────────────
async def moralis_get_tokens(session: aiohttp.ClientSession, address: str, api_key: str):
    if not api_key:
        return [], "No API key"

    results = []
    headers = {"X-API-Key": api_key}

    for chain_id, chain_name in MORALIS_CHAINS.items():
        # Native
        try:
            async with session.get(
                f"https://deep-index.moralis.io/api/v2.2/{address}/balance",
                params={"chain": chain_id},
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    balance_wei = int(data.get("balance", "0"))
                    if balance_wei > 0:
                        results.append({
                            "blockchain": chain_name,
                            "chainId": chain_id,
                            "tokenType": "NATIVE",
                            "tokenSymbol": "NATIVE",
                            "tokenName": "Native",
                            "balance": str(balance_wei / 1e18),
                            "balanceUsd": "0",
                            "contractAddress": "",
                        })
        except Exception:
            pass

        # ERC-20
        try:
            cursor = None
            while True:
                params: dict = {"chain": chain_id, "limit": 100}
                if cursor:
                    params["cursor"] = cursor
                async with session.get(
                    f"https://deep-index.moralis.io/api/v2.2/{address}/erc20",
                    params=params,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=10)
                ) as resp:
                    if resp.status != 200:
                        break
                    data = await resp.json()
                    tokens = data.get("result", [])
                    for t in tokens:
                        decimals = int(t.get("decimals", 18) or 18)
                        raw = int(t.get("balance", "0") or "0")
                        if raw > 0:
                            balance = raw / (10 ** decimals)
                            results.append({
                                "blockchain": chain_name,
                                "chainId": chain_id,
                                "tokenType": "ERC20",
                                "tokenSymbol": t.get("symbol", "?"),
                                "tokenName": t.get("name", ""),
                                "balance": str(balance),
                                "balanceUsd": "0",
                                "contractAddress": t.get("token_address", ""),
                            })
                    cursor = data.get("cursor")
                    if not cursor or not tokens:
                        break
        except Exception:
            pass

    return results, None


# ── RPC native balance ─────────────────────────────────────────────────
async def check_native(session: aiohttp.ClientSession, chain: dict, address: str, sem: asyncio.Semaphore):
    async with sem:
        try:
            async with session.post(
                chain["rpc"],
                json={"jsonrpc":"2.0","method":"eth_getBalance","params":[address,"latest"],"id":1},
                timeout=aiohttp.ClientTimeout(total=RPC_TIMEOUT)
            ) as resp:
                data = await resp.json(content_type=None)
                result = data.get("result","0x0") or "0x0"
                if result not in ("0x","0x0",""):
                    balance_wei = int(result, 16)
                    if balance_wei > 0:
                        return {
                            "chain": chain["name"],
                            "chainId": chain["chainId"],
                            "tokenSymbol": chain["symbol"],
                            "tokenType": "NATIVE",
                            "tokenName": "Native",
                            "balance": str(balance_wei / 1e18),
                            "balanceUsd": "0",
                            "contractAddress": "",
                            "rpc": chain["rpc"],
                            "explorer": chain.get("explorer",""),
                        }
        except Exception:
            pass
        return None


# ── Main streaming endpoint ────────────────────────────────────────────
@app.get("/api/check")
async def check_balances(
    address: str = Query(...),
    moralis_key: str = Query(default=""),
):
    async def stream() -> AsyncGenerator[str, None]:
        chains = load_chains()
        connector = aiohttp.TCPConnector(limit=CONCURRENCY, ssl=False)

        async with aiohttp.ClientSession(connector=connector) as session:

            # Phase 1 — Ankr
            yield sse("phase", {"phase": 1, "label": "Ankr API", "detail": f"Checking ~{len(ANKR_CHAINS)} chains for all tokens..."})
            ankr_found, ankr_err = await ankr_get_tokens(session, address)
            for item in ankr_found:
                yield sse("token", {**item, "source": "ankr"})
            yield sse("phase_done", {
                "phase": 1,
                "count": len(ankr_found),
                "error": ankr_err,
            })

            # Phase 2 — Moralis
            if moralis_key:
                yield sse("phase", {"phase": 2, "label": "Moralis API", "detail": f"Checking {len(MORALIS_CHAINS)} chains..."})
                moralis_found, moralis_err = await moralis_get_tokens(session, address, moralis_key)

                ankr_chains_lower = {a.get("blockchain","").lower() for a in ankr_found}
                deduped = []
                for item in moralis_found:
                    if item.get("blockchain","").lower() not in ankr_chains_lower:
                        deduped.append(item)
                        yield sse("token", {**item, "source": "moralis"})

                yield sse("phase_done", {
                    "phase": 2,
                    "count": len(deduped),
                    "error": moralis_err,
                })
            else:
                yield sse("phase", {"phase": 2, "label": "Moralis API", "detail": "Skipped (no API key)"})
                yield sse("phase_done", {"phase": 2, "count": 0, "error": "No key provided"})

            # Phase 3 — RPC fallback
            yield sse("phase", {
                "phase": 3,
                "label": "RPC Fallback",
                "detail": f"Scanning native balances on {len(chains)} chains...",
            })

            ankr_chain_names = {a.get("blockchain","").lower() for a in ankr_found}
            remaining_chains = [
                c for c in chains
                if c["name"].lower() not in ankr_chain_names
            ]

            sem = asyncio.Semaphore(CONCURRENCY)
            tasks = [check_native(session, c, address, sem) for c in remaining_chains]

            done_count = 0
            rpc_found = 0
            batch_size = 50

            for i in range(0, len(tasks), batch_size):
                batch = tasks[i:i+batch_size]
                results = await asyncio.gather(*batch, return_exceptions=True)
                done_count += len(batch)

                for r in results:
                    if r and not isinstance(r, Exception):
                        rpc_found += 1
                        yield sse("token", {**r, "source": "rpc"})

                progress = round((done_count / max(len(tasks), 1)) * 100)
                yield sse("progress", {"phase": 3, "done": done_count, "total": len(remaining_chains), "pct": progress})

            yield sse("phase_done", {"phase": 3, "count": rpc_found, "error": None})

        yield sse("done", {"total_chains_scanned": len(chains)})

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/chains/count")
def chains_count():
    chains = load_chains()
    return {"count": len(chains)}
