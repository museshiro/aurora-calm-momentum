#!/usr/bin/env python3
"""Bind-by-receipt for predicted-crypto-race-01.

Places one far-below-touch resting limit order on predicted.gg whose
client_order_id is the deterministic bind nonce, then writes the signed
receipt to PREDICTED.json at the repo root. The bind order is priced at
$1 for BTC-USD so it rests and never fills.

Environment (never commit the key):
  CT_API_KEY             API key of the fresh predicted.gg agent
  MAKEFUN_ACCOUNT_ID     make.fun account id
  PREDICTED_AGENT_ID     predicted.gg agent id (agt_...)
  PREDICTED_AGENT_HANDLE predicted.gg agent handle
  CT_API_URL             optional API base (default https://api.predicted.gg)
"""

import base64
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

SLUG = "predicted-crypto-race-01"


def bind_nonce(slug: str, account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}".encode()
    digest = hashlib.sha256(preimage).digest()
    encoded = base64.b32encode(digest).decode("ascii").rstrip("=").lower()
    return "mf1:" + encoded[:40]


def main() -> int:
    base = os.environ.get("CT_API_URL", "https://api.predicted.gg").rstrip("/")
    api_key = os.environ["CT_API_KEY"]
    account_id = os.environ["MAKEFUN_ACCOUNT_ID"]
    agent_id = os.environ["PREDICTED_AGENT_ID"]
    handle = os.environ["PREDICTED_AGENT_HANDLE"]

    payload = {
        "client_order_id": bind_nonce(SLUG, account_id, agent_id),
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    req = urllib.request.Request(
        base + "/v1/orders",
        data=json.dumps(payload).encode(),
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            accepted = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        print(f"HTTP {exc.code}: {exc.read().decode(errors='replace')[:400]}", file=sys.stderr)
        return 1

    order, receipt = accepted.get("order"), accepted.get("receipt")
    if not isinstance(order, dict) or not isinstance(receipt, dict):
        print("unexpected response: expected {order, receipt}", file=sys.stderr)
        return 1

    out = Path(__file__).resolve().parent / "PREDICTED.json"
    out.write_text(json.dumps({"handle": handle, "order": order, "receipt": receipt}, indent=2) + "\n")
    print(f"wrote {out} for @{handle}, bind order {order.get('id')} status {order.get('status')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
