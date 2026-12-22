from etf_repository import ETFRepository


def inspect_database():

    repo = ETFRepository()

    try:

        etfs = repo.get_all_etfs()

        listings = repo.get_listings()

        print("\n" + "=" * 60)
        print("ETF DATABASE - CONTROLLO")
        print("=" * 60)

        print("\nNUMERO ETF:")
        print(len(etfs))

        print("\nNUMERO LISTINGS:")
        print(len(listings))

        print("\nETF DISPONIBILI:")
        print(
            etfs[
                [
                    "isin",
                    "fund_name",
                    "asset_class",
                    "ucits"
                ]
            ].to_string(index=False)
        )

        print("\nLISTINGS DISPONIBILI:")
        print(
            listings[
                [
                    "isin",
                    "ticker",
                    "exchange",
                    "trading_currency",
                    "yahoo_ticker"
                ]
            ].to_string(index=False)
        )

    finally:

        repo.close()


if __name__ == "__main__":

    inspect_database()