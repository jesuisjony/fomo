#!/usr/bin/env python3
import os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "src")
ENTRY = "index.js"
OUT = os.path.join(HERE, "worker.js")
IMPORT = re.compile(r'^import \{ ([\w$, ]+) \} from "\./([\w]+\.js)";\n', re.M)
REEXPORT = re.compile(r'^export \{ ([\w$, ]+) \} from "\./([\w]+\.js)";\n', re.M)
DECL = re.compile(r"^export (?=(?:async )?(?:function|const|let) )", re.M)


def bundle(named_exports=True):
    order, names, state = [], [], {}

    def visit(mod):
        if state.get(mod) == "done":
            return
        if state.get(mod) == "open":
            sys.exit(f"import cycle through src/{mod}")
        state[mod] = "open"
        with open(os.path.join(SRC, mod)) as f:
            text = f.read()
        for m in IMPORT.finditer(text):
            if " as " in m.group(1):
                sys.exit(f"src/{mod}: renamed imports are not supported")
            visit(m.group(2))
        for m in REEXPORT.finditer(text):
            visit(m.group(2))
            if " as " in m.group(1) or mod != ENTRY:
                sys.exit(f"src/{mod}: only src/{ENTRY} may re-export, without renaming")
            names.extend(n.strip() for n in m.group(1).split(","))
        body = DECL.sub("", REEXPORT.sub("", IMPORT.sub("", text))).strip("\n")
        if re.findall(r"^(?:import|export) .*", body, re.M) != (["export default {"] if mod == ENTRY else []):
            sys.exit(f"src/{mod}: unsupported import or export form")
        order.append(body)
        state[mod] = "done"

    visit(ENTRY)
    if named_exports:
        order.append(f"export {{ {', '.join(names)} }};")
    return "\n\n".join(order) + "\n"


if __name__ == "__main__":
    src = bundle()
    with open(OUT) if os.path.exists(OUT) else open(os.devnull) as f:
        current = f.read()
    if "--check" in sys.argv:
        if current != src:
            sys.exit("worker.js is out of date with src/. Run: python3 bundle.py")
        print("worker.js matches src/")
    elif current != src:
        with open(OUT, "w") as f:
            f.write(src)
        print("wrote worker.js")
