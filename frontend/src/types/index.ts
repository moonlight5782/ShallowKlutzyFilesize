export interface TokenItem {
  source: "ankr" | "moralis" | "rpc";
  blockchain?: string;
  chain?: string;
  chainId?: string | number;
  tokenType: string;
  tokenSymbol: string;
  tokenName?: string;
  balance: string;
  balanceUsd?: string;
  contractAddress?: string;
  explorer?: string;
  thumbnail?: string;
  priceUsd?: number;
}

export interface PhaseInfo {
  phase: number;
  label: string;
  detail: string;
}

export interface PhaseDone {
  phase: number;
  count: number;
  error: string | null;
}

export interface ProgressInfo {
  phase: number;
  done: number;
  total: number;
  pct: number;
}

export interface PriceUpdate {
  blockchain: string;
  tokenSymbol: string;
  tokenType: string;
  contractAddress: string;
  priceUsd: number;
  balanceUsd: string;
}

export type ScanStatus = "idle" | "scanning" | "done" | "error";

export interface PhaseState {
  status: "waiting" | "running" | "done" | "skipped";
  label: string;
  detail: string;
  count: number;
  error: string | null;
  progress?: number;
}
