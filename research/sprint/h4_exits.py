import hashlib
import json
from base64 import b64decode
from pathlib import Path


def verified(path, digest):
    payload = path.read_bytes()
    if hashlib.sha256(payload).digest() != b64decode(digest):
        raise ValueError(f"Unexpected {path.name} digest")
    return json.loads(payload)


def reconcile(result):
    audit = result["audit"]
    if audit["fills"] != result["trades"] + audit["unknown_exits"] + audit["marks"]:
        raise ValueError("Unreconciled entries")
    if audit["gaps"]:
        raise ValueError("Cannot distinguish padding from gaps using aggregate counts")
    return dict(fills=audit["fills"], padded_exits=audit["unknown_exits"],
                realized=result["trades"], confirmed_losses=audit["confirmed_losses"],
                marks=audit["marks"], observed_quotes=audit["observed_quotes"],
                padding=audit["padding"], gaps=audit["gaps"])


def main():
    folder = Path.home() / ".cache/fomo/h4run"
    report = verified(folder / "report.json", "50WWKj+bIwoXN5dqTTDmXFk8E1VdTfRqiG4mK2PKdxM=")
    if report != json.loads((folder / "repeat.json").read_bytes()):
        raise ValueError("Frozen reports disagree")
    activity = verified(folder / "activity.json", "cNM3SfF59zUsQML6pGbk8/1OQxRNe0vFYVpKLbWcW5Y=")
    settlement = report["participant_settlement"]
    if len(activity["events"]) != settlement["fills"]:
        raise ValueError("Participant count mismatch")
    result = report["test"]["60"]
    print(json.dumps(dict(combined=reconcile(result), participant_settlement=settlement,
                          chains={k: reconcile(v) for k, v in result["chains"].items()}),
                     sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
