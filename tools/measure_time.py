"""Measure how long the reasoners take on the knowledge base.

It times HermiT (through owlready2) on code.rdf and, when the nmo executable is found,
Nemo on datalog/dietproof.rls. Every run starts from scratch. The times are written to
results/reasoning_times.csv together with the median and the machine description.
"""

import argparse
import csv
import platform
import shutil
import statistics
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from owlready2 import World, sync_reasoner


ROOT = Path(__file__).resolve().parents[1]


def time_hermit(ontology_path):
    """Return (load seconds, reasoning seconds) for one fresh HermiT run."""
    world = World()
    start = time.perf_counter()
    ontology = world.get_ontology("file://" + ontology_path.resolve().as_posix()).load()
    loaded = time.perf_counter()
    with ontology:
        sync_reasoner(world, infer_property_values=True, debug=0)
    done = time.perf_counter()
    return loaded - start, done - loaded


def time_nemo(executable):
    """Return the seconds for one full Nemo run (load CSVs, apply all rules, export)."""
    with TemporaryDirectory(prefix="dietproof-nemo-") as export:
        start = time.perf_counter()
        subprocess.run([executable, "--overwrite-results", "--export-dir", export, "dietproof.rls"],
                       cwd=ROOT / "datalog", check=True, capture_output=True)
        return time.perf_counter() - start


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--ontology", type=Path, default=ROOT / "code.rdf")
    parser.add_argument("--nemo", default="nmo", help="Name or path of the Nemo executable")
    parser.add_argument("--output", type=Path, default=ROOT / "results" / "reasoning_times.csv")
    args = parser.parse_args()

    rows = []
    for run in range(1, args.runs + 1):
        load, reason = time_hermit(args.ontology)
        rows.append(("HermiT", "load ontology", run, load))
        rows.append(("HermiT", "classify and realise", run, reason))
        print(f"HermiT run {run}: load {load:.2f} s, reasoning {reason:.2f} s")
    nemo = shutil.which(args.nemo)
    if nemo:
        for run in range(1, args.runs + 1):
            seconds = time_nemo(nemo)
            rows.append(("Nemo", "full program", run, seconds))
            print(f"Nemo run {run}: {seconds:.2f} s")
    else:
        print(f"Nemo executable '{args.nemo}' not found, skipping the Datalog timing.")

    machine = f"{platform.system()} {platform.release()}, {platform.processor() or platform.machine()}, " \
              f"Python {platform.python_version()}"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as target:
        writer = csv.writer(target)
        writer.writerow(("engine", "step", "run", "seconds"))
        for engine, step, run, seconds in rows:
            writer.writerow((engine, step, run, f"{seconds:.3f}"))
        for engine, step in dict.fromkeys((engine, step) for engine, step, _, _ in rows):
            values = [seconds for e, s, _, seconds in rows if (e, s) == (engine, step)]
            writer.writerow((engine, step, "median", f"{statistics.median(values):.3f}"))
            print(f"{engine}, {step}: median {statistics.median(values):.2f} s over {len(values)} runs")
        writer.writerow(("machine", machine, "", ""))
    print(f"Machine: {machine}")
    print(f"Wrote {args.output.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
