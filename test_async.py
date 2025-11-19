import asyncio
from ib_async import IB

ib = IB()

async def main():
    await ib.connectAsync(clientId=3)

    ib.accountSummaryEvent += lambda summary: print("ACCOUNT SUMMARY:", summary)
    ib.updatePortfolioEvent += lambda item: print("PORTFOLIO UPDATE:", item)
    ib.positionEvent += lambda pos: print("POSITION UPDATE:", pos)
    ib.orderStatusEvent += lambda order: print("ORDER UPDATE:", order)

    while True:
        # Deja respirar al loop y a ib_async
        await asyncio.sleep(1)

if __name__ == "__main__":
    asyncio.run(main())
