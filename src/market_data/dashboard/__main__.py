from market_data import MarketData
from . import serve


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Market Data dashboard")
    parser.add_argument("--db", default="data/argus.duckdb")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    serve(MarketData(args.db), port=args.port)


if __name__ == "__main__":
    main()
