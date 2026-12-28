import re, subprocess, sys

PUBLIC_CONSTANTS = {
    "573e0dd9a989194122a8d3b6c5568ca85be4ac3b54a2dc22de25df7325bb2207": "h4-exits artifact SHA-256",
    "547a321f2fb6b238b6a73e90679bdc39e9d588c57a68dd229441b97ef598b873": "round3 artifact SHA-256",
    "8d2c274a17343a7c214caf196bfce5b18a0c3d82549f681c11358d05083e9244": "round3-fixture artifact SHA-256",
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v": "Solana USDC mint",
    "ddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef": "ERC-20 Transfer event topic",
    "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb": "gitleaks 8.30.1 linux_x64 sha256",
    "e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080": "gitleaks 8.30.1 linux_arm64 sha256",
}

EDGE = r"(?<![0-9A-Za-z_]){}(?![0-9A-Za-z_])"
PATTERNS = [
    ("evm-address", re.compile(EDGE.format(r"0x([0-9a-fA-F]{40})"))),
    ("hex-key", re.compile(EDGE.format(r"(?:0x)?([0-9a-fA-F]{64})"))),
    ("base58-address-or-key", re.compile(EDGE.format(r"([1-9A-HJ-NP-Za-km-z]{32,44}|[1-9A-HJ-NP-Za-km-z]{64,90})"))),
    ("bech32-address", re.compile(EDGE.format(r"((?:bc|tb|ltc|cosmos)1[02-9ac-hj-np-z]{20,90})"))),
]


def obviously_fake(kind, value):
    if value in PUBLIC_CONSTANTS:
        return True
    if kind in ("evm-address", "hex-key"):
        return len(set(value.lower())) <= 4
    if kind == "base58-address-or-key":
        return re.search(r"(.)\1{9}", value) is not None
    return False


def findings(text):
    for kind, rx in PATTERNS:
        for m in rx.finditer(text):
            if not obviously_fake(kind, m.group(1)):
                yield kind, m.group(1), text.count("\n", 0, m.start()) + 1


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def sources():
    for path in git("ls-files", "-z").decode().split("\0"):
        if path:
            try:
                with open(path, "rb") as f:
                    yield f"worktree:{path}", f.read()
            except FileNotFoundError:
                pass
    names = {}
    for line in git("rev-list", "--objects", "--all").decode().splitlines():
        sha, _, name = line.partition(" ")
        names.setdefault(sha, name)
    if not names:
        return
    batch = subprocess.run(["git", "cat-file", "--batch-check=%(objectname) %(objecttype)"], input="\n".join(names).encode(),
                           check=True, capture_output=True).stdout.decode().splitlines()
    blobs = [line.split()[0] for line in batch if line.endswith(" blob")]
    for sha in blobs:
        yield f"history:{sha[:12]}:{names[sha]}", git("cat-file", "blob", sha)


def main():
    hits = 0
    for where, data in sources():
        for kind, value, line in findings(data.decode("utf-8", "replace")):
            hits += 1
            print(f"{where}:{line}: {kind} {value[:4]}…REDACTED")
    if hits:
        print(f"scan_wallets: {hits} wallet-like or key-like value(s) found", file=sys.stderr)
        return 1
    print("scan_wallets: clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
