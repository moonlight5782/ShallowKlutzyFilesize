#!/usr/bin/env python3
"""
Multi-chain balance checker v2
- Ankr Advanced API: все токены (ERC-20 + нативные) на ~40 сетях
- Moralis API: все токены на ещё ~30 сетях (бесплатный ключ)
- RPC fallback: нативный баланс на всех 1500+ сетях из File.json
"""

import json
import asyncio
import aiohttp
import time
from pathlib import Path

# ============================================================
# НАСТРОЙКИ
# ============================================================
ADDRESS   = "0xEd0e1EDcfc16465841b7da35cCfFeebeF09a71b3"
CHAINS_FILE = "File.json"

# Moralis API ключ (бесплатный на moralis.io, 40k запросов/день)
# Зарегистрируйся на https://moralis.io и вставь ключ сюда:
MORALIS_KEY = ""   # <-- вставь свой ключ или оставь пустым

RPC_TIMEOUT  = 5
CONCURRENCY  = 150

# ============================================================
# Ankr: поддерживаемые сети
# ============================================================
ANKR_URL    = "https://rpc.ankr.com/multichain"
ANKR_CHAINS = [
    "eth", "bsc", "polygon", "fantom", "arbitrum", "optimism", "avalanche",
    "base", "gnosis", "linea", "polygon_zkevm", "zksync_era", "scroll",
    "mantle", "blast", "celo", "moonbeam", "moonriver", "harmony",
    "bttc", "flare", "rollux", "syscoin", "telos", "klaytn", "iotex",
    "metis", "aurora", "cronos", "fuse", "okc", "kcc",
    "canto", "evmos", "astar", "neon", "oasis_emerald",
]

# ============================================================
# Moralis: chainId hex для поддерживаемых сетей
# (те что не покрыты Ankr)
# ============================================================
MORALIS_CHAINS = {
    "0x1":     "Ethereum",
    "0x38":    "BNB Chain",
    "0x89":    "Polygon",
    "0xa4b1":  "Arbitrum",
    "0xa":     "Optimism",
    "0x2105":  "Base",
    "0xa86a":  "Avalanche",
    "0xfa":    "Fantom",
    "0x64":    "Gnosis",
    "0xe708":  "Linea",
    "0x144":   "zkSync Era",
    "0x44d":   "Polygon zkEVM",
    "0x868b":  "Blast",
    "0x1388":  "Mantle",
    "0xa4ec":  "Celo",
    "0x505":   "Moonbeam",
    "0x505":   "Moonriver",
    "0x19":    "Cronos",
    "0x4e454152": "Aurora",
    "0x2019":  "Klaytn",
    "0x4d2":   "Ronin",
    "0x171":   "PulseChain",
    "0x7e4":   "Lisk",
    "0x6f":    "Metis",
    "0xa9":    "Scroll",
}


# ============================================================
# 1. ANKR — все токены
# ============================================================
async def ankr_get_tokens(session, address):
    print("📡 [1/3] Ankr API: ERC-20 + нативные на ~40 сетях...")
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
            print(f"  ⚠️  Ankr ошибка: {e}")
            break

        if "error" in data:
            print(f"  ⚠️  Ankr ответил ошибкой: {data['error'].get('message','')}")
            break

        assets = data.get("result", {}).get("assets", [])
        results.extend(assets)

        next_page = data.get("result", {}).get("nextPageToken")
        if not next_page or next_page == page_token:
            break
        page_token = next_page

    found = [a for a in results if float(a.get("balance", 0)) > 0]
    print(f"  ✅ Ankr: найдено {len(found)} позиций с ненулевым балансом")
    return found


# ============================================================
# 2. MORALIS — все токены (нативные + ERC-20 раздельно)
# ============================================================
async def moralis_get_tokens(session, address, api_key):
    if not api_key:
        print("📡 [2/3] Moralis: пропущен (нет API ключа)")
        return []

    print("📡 [2/3] Moralis API: ERC-20 + нативные на ~25 сетях...")
    results = []
    headers = {"X-API-Key": api_key}

    for chain_id, chain_name in MORALIS_CHAINS.items():
        # Нативный баланс
        try:
            url = f"https://deep-index.moralis.io/api/v2.2/{address}/balance"
            async with session.get(
                url,
                params={"chain": chain_id},
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    balance_wei = int(data.get("balance", "0"))
                    if balance_wei > 0:
                        results.append({
                            "source": "moralis",
                            "blockchain": chain_name,
                            "chainId": chain_id,
                            "tokenType": "NATIVE",
                            "tokenSymbol": "NATIVE",
                            "balance": str(balance_wei / 1e18),
                            "balanceUsd": "0",
                            "contractAddress": "",
                        })
        except Exception:
            pass

        # ERC-20 токены
        try:
            url = f"https://deep-index.moralis.io/api/v2.2/{address}/erc20"
            cursor = None
            while True:
                params = {"chain": chain_id, "limit": 100}
                if cursor:
                    params["cursor"] = cursor
                async with session.get(
                    url,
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
                                "source": "moralis",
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

    print(f"  ✅ Moralis: найдено {len(results)} позиций с ненулевым балансом")
    return results


# ============================================================
# 3. RPC fallback — нативный баланс по всем сетям из файла
# ============================================================
def load_chains(path):
    with open(path, "r") as f:
        chains = json.load(f)

    mainnet = []
    for c in chains:
        if c.get("testnet") or c.get("isTestnet"):
            continue
        name_lower = c.get("name", "").lower()
        if any(x in name_lower for x in ["testnet", "test net", "devnet", "staging"]):
            continue

        rpc_url = None
        for rpc in c.get("rpc", []):
            url = rpc.get("url", "") if isinstance(rpc, dict) else rpc
            if url.startswith("https://") and "${" not in url:
                rpc_url = url
                break

        if rpc_url:
            mainnet.append({
                "name": c.get("name", "Unknown"),
                "chainId": c.get("chainId"),
                "symbol": c.get("nativeCurrency", {}).get("symbol", "?"),
                "rpc": rpc_url,
            })
    return mainnet


async def check_native(session, chain, address, semaphore):
    async with semaphore:
        try:
            payload = {
                "jsonrpc": "2.0",
                "method": "eth_getBalance",
                "params": [address, "latest"],
                "id": 1,
            }
            async with session.post(
                chain["rpc"],
                json=payload,
                timeout=aiohttp.ClientTimeout(total=RPC_TIMEOUT)
            ) as resp:
                data = await resp.json(content_type=None)
                result = data.get("result", "0x0") or "0x0"
                if result not in ("0x", "0x0", ""):
                    balance_wei = int(result, 16)
                    if balance_wei > 0:
                        return {
                            "chain": chain["name"],
                            "chainId": chain["chainId"],
                            "symbol": chain["symbol"],
                            "balance": balance_wei / 1e18,
                            "rpc": chain["rpc"],
                        }
        except Exception:
            pass
        return None


# ============================================================
# ВЫВОД
# ============================================================
def print_section(title, items, source):
    if not items:
        print(f"  Ничего не найдено")
        return

    by_chain = {}
    for a in items:
        key = a.get("blockchain") or a.get("chain", "?")
        by_chain.setdefault(key, []).append(a)

    for chain_name, assets in sorted(by_chain.items()):
        print(f"\n  🔗 {chain_name}")
        for a in assets:
            symbol   = a.get("tokenSymbol") or a.get("symbol", "?")
            balance  = float(a.get("balance", 0))
            usd      = float(a.get("balanceUsd", 0))
            ttype    = a.get("tokenType", "")
            contract = a.get("contractAddress", "")
            usd_str  = f"  (~${usd:.2f})" if usd > 0.001 else ""
            con_str  = f"  [{contract[:12]}...]" if contract else ""
            print(f"     {symbol}: {balance:.8f}{usd_str}{con_str} [{ttype}]")


# ============================================================
# MAIN
# ============================================================
async def main():
    print(f"\n🔍 Адрес: {ADDRESS}")
    print("=" * 60)

    # Загружаем сети
    chains_path = Path(CHAINS_FILE)
    if not chains_path.exists():
        for p in Path(".").rglob("*.json"):
            try:
                d = json.load(open(p))
                if isinstance(d, list) and len(d) > 100 and "chainId" in d[0]:
                    chains_path = p
                    break
            except Exception:
                pass

    print(f"📂 Сети из: {chains_path}")
    chains = load_chains(str(chains_path))
    print(f"✅ Mainnet сетей с RPC: {len(chains)}")
    print()

    connector = aiohttp.TCPConnector(limit=CONCURRENCY, ssl=False)
    async with aiohttp.ClientSession(connector=connector) as session:

        # 1. Ankr
        ankr_found = await ankr_get_tokens(session, ADDRESS)

        # 2. Moralis
        moralis_found = await moralis_get_tokens(session, ADDRESS, MORALIS_KEY)

        # 3. RPC fallback
        print(f"📡 [3/3] RPC fallback: нативные балансы на {len(chains)} сетях...")
        sem = asyncio.Semaphore(CONCURRENCY)
        tasks = [check_native(session, c, ADDRESS, sem) for c in chains]
        t0 = time.time()
        rpc_results = await asyncio.gather(*tasks, return_exceptions=True)
        rpc_found = [r for r in rpc_results if r and not isinstance(r, Exception)]
        print(f"  ✅ RPC: найдено {len(rpc_found)} сетей с балансом  ({time.time()-t0:.1f}с)")

    # ---- Вывод ----
    print("\n" + "=" * 60)

    print("\n💰 ANKR — ERC-20 и нативные токены:")
    print("-" * 60)
    print_section("ankr", ankr_found, "ankr")

    if MORALIS_KEY:
        print("\n💰 MORALIS — ERC-20 и нативные токены:")
        print("-" * 60)
        print_section("moralis", moralis_found, "moralis")

    print("\n💰 RPC FALLBACK — нативные балансы:")
    print("-" * 60)
    if rpc_found:
        for r in sorted(rpc_found, key=lambda x: x["balance"], reverse=True):
            print(f"  🔗 {r['chain']} (chainId: {r['chainId']})")
            print(f"     {r['balance']:.8f} {r['symbol']}")
    else:
        print("  Нативных балансов не найдено")

    # Итог
    total_usd = sum(float(a.get("balanceUsd", 0)) for a in ankr_found + moralis_found)
    print("\n" + "=" * 60)
    print("📊 ИТОГ:")
    print(f"  Ankr токены:    {len(ankr_found)} позиций")
    print(f"  Moralis токены: {len(moralis_found)} позиций")
    print(f"  RPC нативные:   {len(rpc_found)} сетей")
    print(f"  Итого USD:      ~${total_usd:.2f}")

    if not ankr_found and not moralis_found and not rpc_found:
        print("\n  🪹 Адрес пустой — ничего не найдено")

    # Сохраняем
    output = {
        "address": ADDRESS,
        "ankr_tokens": ankr_found,
        "moralis_tokens": moralis_found,
        "rpc_native": rpc_found,
    }
    with open("results.json", "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    print(f"\n💾 Сохранено в results.json")


if __name__ == "__main__":
    asyncio.run(main())
