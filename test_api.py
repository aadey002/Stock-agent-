import os
import requests


def main():
    token = os.environ.get("TIINGO_TOKEN")
    if not token:
        raise SystemExit("Set TIINGO_TOKEN in your environment or .env first (never in this file).")

    url = f"https://api.tiingo.com/tiingo/daily/SPY/prices?startDate=2022-01-01&token={token}"

    print("Testing Tiingo API...")
    response = requests.get(url)

    print(f"Status: {response.status_code}")

    if response.status_code == 200:
        data = response.json()
        print(f"Rows received: {len(data)}")
        if len(data) > 0:
            latest = data[-1]
            print(f"Latest date: {latest['date']}")
            print(f"Latest close: ${latest['close']:.2f}")
            print("API is working!")
    else:
        print(f"Error: {response.text}")


if __name__ == "__main__":
    main()
