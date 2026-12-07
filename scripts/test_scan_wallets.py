import os, secrets, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scan_wallets import findings

B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
BECH32 = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"


def rand(alphabet, n):
    return "".join(secrets.choice(alphabet) for _ in range(n))


def kinds(text):
    return [k for k, _, _ in findings(text)]


for _ in range(50):
    evm = "0x" + secrets.token_hex(20)
    assert kinds(f'const w = "{evm}";') == ["evm-address"], evm[:6]
    assert "hex-key" in kinds(f"key={secrets.token_hex(32)}\n")
    assert kinds(f'["{rand(B58, 44)}"]') == ["base58-address-or-key"]
    assert kinds(f"{rand(B58, 88)}") == ["base58-address-or-key"]
    assert "bech32-address" in kinds(f"bc1q{rand(BECH32, 38)}")

fixtures = [
    "0x" + "a1" * 20, "0x" + "CE" * 20, "0x" + "ba5e" * 10, "0x" + "0" * 40,
    "PoolVau1t111111111111111111111111111111111", "Fakealpha" + "1" * 35,
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
    "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef",
]
for value in fixtures:
    assert kinds(f'"{value}"') == [], value[:6]
assert kinds("0x" + "abcde" * 8) == ["evm-address"], "five distinct hex digits is not obviously fake"
print("test_scan_wallets: all passed")
