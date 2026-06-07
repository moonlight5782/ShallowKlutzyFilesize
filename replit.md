# ChainScan — Multi-Chain Wallet Balance Checker

## Overview
Full-stack web app that checks EVM wallet balances across 1000+ blockchain networks.

### Architecture
- **Backend**: FastAPI (Python) on port 8000 — streams results via Server-Sent Events
- **Frontend**: React + Vite (TypeScript) on port 5173 — proxies /api to backend
- **Data**: `chains.json` — 1500+ EVM chain definitions with RPC endpoints

### Data Sources
1. **Ankr API** — ERC-20 + native tokens on 38 chains (no key needed)
2. **Moralis API** — Additional chains (optional free key at moralis.io)
3. **RPC Fallback** — Native balance on all remaining mainnet chains

### Running
- Start backend: `cd backend && uvicorn main:app --reload --port 8000`
- Start frontend: `cd frontend && npm run dev`

## User Preferences
- Dark-themed modern UI
