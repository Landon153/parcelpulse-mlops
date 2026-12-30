import argparse
import json
from pathlib import Path

from parcelpulse.data import simulate
from parcelpulse.model import train


def main():
    cli = argparse.ArgumentParser(prog="python -m parcelpulse")
    commands = cli.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("simulate", help="Generate synthetic dispatch and delivery events")
    demo.add_argument("--output", type=Path, default=Path("runs"))
    demo.add_argument("--seed", type=int, default=17)
    fit = commands.add_parser("train", help="Compare two recipes and qualify the winner")
    fit.add_argument("--history", type=Path, default=Path("runs/history.jsonl"))
    fit.add_argument("--output", type=Path, default=Path("runs/releases"))
    args = cli.parse_args()
    if args.command == "simulate":
        simulate(args.output, args.seed)
    elif args.command == "train":
        result = train(args.history, args.output)
        print(json.dumps(result, indent=2))
        if not result["approved"]:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
