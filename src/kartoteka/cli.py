"""kartoteka [--live] [--db FILE] [--port 8000] [--actor NAME]"""

import argparse
from pathlib import Path

import uvicorn

from kartoteka.app import create_app
from kartoteka.model import ClaudeCli, Recorded
from kartoteka.plan import RECORDINGS
from kartoteka.store import Store

ROOT = Path(__file__).parents[2]  # the sample club and the results come with the repository


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="kartoteka", description="Three clean tables from a club's files.")
    parser.add_argument("--live", action="store_true", help="ask the model about files that have no saved answer")
    parser.add_argument("--db", type=Path, default=Path("kartoteka.db"), help="the history (default: %(default)s)")
    parser.add_argument("--port", type=int, default=8000, help="default: %(default)s")
    parser.add_argument("--actor", default="operator", help="the name the history keeps (default: %(default)s)")
    args = parser.parse_args(argv)
    model = Recorded(RECORDINGS, ClaudeCli() if args.live else None)
    app = create_app(Store(args.db), model, args.actor, ROOT / "packs" / "dev-1", ROOT / "evals" / "results.json")
    uvicorn.run(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
