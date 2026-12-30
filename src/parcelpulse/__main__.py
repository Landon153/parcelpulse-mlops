import argparse
from pathlib import Path

from parcelpulse.data import simulate


def main():
    cli = argparse.ArgumentParser(prog="python -m parcelpulse")
    commands = cli.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("simulate", help="Generate synthetic dispatch and delivery events")
    demo.add_argument("--output", type=Path, default=Path("runs"))
    demo.add_argument("--seed", type=int, default=17)
    args = cli.parse_args()
    if args.command == "simulate":
        simulate(args.output, args.seed)


if __name__ == "__main__":
    main()
