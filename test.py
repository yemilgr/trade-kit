from ib_async import IB

ib = IB()
ib.connect(clientId=2)

ib.accountSummaryEvent += lambda summary: print("ACCOUNT SUMMARY:", summary)
ib.updatePortfolioEvent += lambda item: print("PORTFOLIO UPDATE:", item)
ib.positionEvent += lambda pos: print("POSITION UPDATE:", pos)
ib.orderStatusEvent += lambda order: print("ORDER UPDATE:", order)

# Bucle de evento bloqueante (no uses time.sleep largo aquí)
ib.run()  # o simplemente ib.run() según tu estilo
