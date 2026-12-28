import json
from pathlib import Path

from strategies import data, gate
from strategies.h2 import fit_h2
from strategies.h3 import fit_h3
from strategies.h5 import fit_h5


POOLS = ("c37bbfead0c2f1aeab84f6ea9234d544"
         "174cc1cbef2f01536b631b7a557b6c23")
REFERENCES = ("3d2426d865cb203c318382452f88f3d8"
              "13b632d99d718562026b649091342317")


def inputs():
    folder = Path.home() / ".cache/fomo/round2"
    references = folder / "refs" / f"{REFERENCES}.json"
    snapshot = json.loads(references.read_bytes())
    bars = data.load(folder / f"{POOLS}.json") + data.load(references)
    return bars, snapshot["start"], snapshot["end"]


def main():
    sample = inputs()
    for name, fit in (("H2", fit_h2), ("H3", fit_h3), ("H5", fit_h5)):
        report = gate.evaluate(*sample, fit, adverse=name == "H3")
        print(json.dumps({name: report}, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
