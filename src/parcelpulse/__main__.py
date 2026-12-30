import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from parcelpulse.batch import cloud_batch, local_batch
from parcelpulse.data import simulate
from parcelpulse.model import train


def run_demo(directory: Path, seed: int):
    simulate(directory, seed)
    releases = directory / "releases"
    result = train(directory / "history.jsonl", releases)
    if not result["approved"]:
        raise SystemExit("Model failed its holdout gate")
    source = releases / f"{result['version']}.json"
    for scenario in ("dispatch", "storm"):
        result[scenario] = local_batch(
            source, directory / f"{scenario}.jsonl", directory / f"{scenario}-report.json"
        )
    # Switch the local serving pointer only after both reports are complete.
    with TemporaryDirectory(dir=directory) as temp:
        staged = Path(temp) / "release.json"
        staged.write_bytes(source.read_bytes())
        staged.replace(directory / "release.json")
    print(json.dumps(result, indent=2))


def main():
    cli = argparse.ArgumentParser(prog="python -m parcelpulse")
    commands = cli.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("simulate", "Generate synthetic dispatch and delivery events"),
        ("demo", "Simulate, train and score two batches in a local workspace"),
    ):
        demo = commands.add_parser(name, help=help_text)
        demo.add_argument("--output", type=Path, default=Path("runs"))
        demo.add_argument("--seed", type=int, default=17)
    fit = commands.add_parser("train", help="Compare two recipes and qualify the winner")
    fit.add_argument("--history", type=Path, default=Path("runs/history.jsonl"))
    fit.add_argument("--output", type=Path, default=Path("runs/releases"))
    batch = commands.add_parser("batch", help="Rank dispatches and measure drift")
    batch.add_argument("--release", required=True, type=Path)
    batch.add_argument("--input", required=True, type=Path)
    batch.add_argument("--output", required=True, type=Path)
    cloud = commands.add_parser("cloud-batch", help="Score the current Cloud Storage generation")
    cloud.add_argument("--release", type=Path, default=Path("release.json"))
    cloud.add_argument("--inbox", required=True)
    cloud.add_argument("--outbox", required=True)
    args = cli.parse_args()
    if args.command == "simulate":
        simulate(args.output, args.seed)
    elif args.command == "demo":
        run_demo(args.output, args.seed)
    elif args.command == "train":
        result = train(args.history, args.output)
        print(json.dumps(result, indent=2))
        if not result["approved"]:
            raise SystemExit(1)
    elif args.command == "batch":
        print(json.dumps(local_batch(args.release, args.input, args.output), indent=2))
    elif args.command == "cloud-batch":
        print(json.dumps(cloud_batch(args.release, args.inbox, args.outbox)))


if __name__ == "__main__":
    main()
