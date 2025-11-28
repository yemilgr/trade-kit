import pandas as pd
import numpy as np

def score_option_for_day_trading(option, direction='call'):
    """
    Puntúa una opción según criterios de day trading.
    
    Args:
        option: dict con los datos de la opción
        direction: 'call' o 'put'
    
    Returns:
        dict con score total y desglose de puntuaciones
    """
    scores = {}
    
    # 1. LIQUIDEZ (0-25 puntos)
    # Volumen y open interest son críticos para entrar/salir rápido
    volume = option.get('volume', 0)
    open_interest = option.get('open_interest', 0)
    
    # Normalizar liquidez (logarítmico porque crece exponencialmente)
    liquidity_score = min(25, np.log1p(volume + open_interest * 0.5) * 3)
    scores['liquidity'] = liquidity_score
    
    # 2. SPREAD BID-ASK (0-15 puntos)
    # Spread más ajustado = mejor
    ask = option.get('ask', 0)
    bid = option.get('bid', 0)
    
    if ask > 0 and bid > 0:
        spread_pct = (ask - bid) / ask * 100
        # Penalizar spreads > 5%
        if spread_pct < 2:
            spread_score = 15
        elif spread_pct < 5:
            spread_score = 10
        elif spread_pct < 10:
            spread_score = 5
        else:
            spread_score = 0
    else:
        spread_score = 0
    scores['spread'] = spread_score
    
    # 3. DELTA (0-20 puntos)
    # Queremos delta óptimo: ni muy alto (caro/ITM) ni muy bajo (no se mueve)
    delta = abs(option.get('delta', 0))
    
    # Sweet spot: 0.30-0.60 (ATM o ligeramente OTM)
    if 0.40 <= delta <= 0.60:
        delta_score = 20
    elif 0.30 <= delta < 0.40 or 0.60 < delta <= 0.70:
        delta_score = 15
    elif 0.20 <= delta < 0.30 or 0.70 < delta <= 0.80:
        delta_score = 10
    else:
        delta_score = 5
    scores['delta'] = delta_score
    
    # 4. GAMMA (0-25 puntos)
    # Gamma alto = aceleración de ganancias en movimientos rápidos
    gamma = option.get('gamma', 0)
    
    # Normalizar gamma (típicamente entre 0.001 y 0.1)
    gamma_score = min(25, gamma * 250)
    scores['gamma'] = gamma_score
    
    # 5. THETA (0-15 puntos)
    # Queremos theta bajo (poco decaimiento por tiempo)
    theta = abs(option.get('theta', 0))
    ask_price = option.get('ask', 1)
    
    # Theta como % del precio de la opción
    if ask_price > 0:
        theta_pct = (theta / ask_price) * 100
        
        # Penalizar theta alto
        if theta_pct < 5:
            theta_score = 15
        elif theta_pct < 10:
            theta_score = 10
        elif theta_pct < 20:
            theta_score = 5
        else:
            theta_score = 0
    else:
        theta_score = 0
    scores['theta'] = theta_score
    
    # 6. PRECIO vs POTENCIAL (0-15 puntos)
    # Opciones baratas con buen potencial (ROI)
    # Potencial = gamma * 1% movimiento del subyacente
    potential_gain = gamma * delta * 1  # Movimiento 1% estimado
    
    if ask_price > 0:
        roi = (potential_gain / ask_price) * 100
        roi_score = min(15, roi * 30)
    else:
        roi_score = 0
    scores['roi_potential'] = roi_score
    
    # SCORE TOTAL
    total_score = sum(scores.values())
    
    return {
        'total_score': total_score,
        'breakdown': scores,
        'strike': option.get('strike'),
        'ask': ask,
        'delta': option.get('delta'),
        'gamma': gamma,
        'theta': option.get('theta')
    }


def find_best_option(options_chain, direction='call', top_n=3):
    """
    Encuentra las mejores opciones de una chain.
    
    Args:
        options_chain: lista de dicts con datos de opciones
        direction: 'call' o 'put'
        top_n: número de opciones a devolver
    
    Returns:
        DataFrame con las mejores opciones rankeadas
    """
    if not options_chain:
        return pd.DataFrame()
    
    # Puntuar todas las opciones
    scored_options = []
    for option in options_chain:
        score_data = score_option_for_day_trading(option, direction)
        
        # Combinar datos originales con score
        result = {**option, **score_data}
        scored_options.append(result)
    
    # Convertir a DataFrame y ordenar
    df = pd.DataFrame(scored_options)
    df = df.sort_values('total_score', ascending=False)
    
    # Mostrar top N
    return df.head(top_n)


# EJEMPLO DE USO
if __name__ == "__main__":
    # DATASET 3: Joya escondida - Poca liquidez pero alguna opción perfecta
    dataset_2 = {
        'name': '⚠️  Trampa de Liquidez - Meme Stock',
        'description': 'Mucho volumen pero opciones caras con theta brutal. Subyacente: $45',
        'chain': [
            # CALLS
            {
                'type': 'C',
                'strike': 40,  # ITM profundo, cara
                'ask': 7.20,
                'bid': 6.80,
                'volume': 15000,
                'delta': 0.82,
                'gamma': 0.015,
                'theta': -0.35,
                'implied_volatility': 0.55,
                'open_interest': 28000
            },
            {
                'type': 'C',
                'strike': 42,
                'ask': 5.40,
                'bid': 5.00,
                'volume': 12500,
                'delta': 0.71,
                'gamma': 0.022,
                'theta': -0.30,
                'implied_volatility': 0.52,
                'open_interest': 22000
            },
            {
                'type': 'C',
                'strike': 45,  # ATM pero spread malo
                'ask': 3.80,
                'bid': 3.40,
                'volume': 18000,
                'delta': 0.53,
                'gamma': 0.035,
                'theta': -0.25,
                'implied_volatility': 0.58,
                'open_interest': 35000
            },
            {
                'type': 'C',
                'strike': 47,  # Mejor opción - menos volumen pero mejores grecas
                'ask': 2.20,
                'bid': 2.10,
                'volume': 4200,
                'delta': 0.41,
                'gamma': 0.048,
                'theta': -0.14,
                'implied_volatility': 0.60,
                'open_interest': 8500
            },
            {
                'type': 'C',
                'strike': 50,
                'ask': 0.85,
                'bid': 0.75,
                'volume': 8500,
                'delta': 0.24,
                'gamma': 0.041,
                'theta': -0.08,
                'implied_volatility': 0.68,
                'open_interest': 12000
            },
            # PUTS
            {
                'type': 'P',
                'strike': 40,
                'ask': 0.75,
                'bid': 0.65,
                'volume': 6500,
                'delta': -0.18,
                'gamma': 0.015,
                'theta': -0.05,
                'implied_volatility': 0.55,
                'open_interest': 9200
            },
            {
                'type': 'P',
                'strike': 45,
                'ask': 3.70,
                'bid': 3.30,
                'volume': 16000,
                'delta': -0.47,
                'gamma': 0.035,
                'theta': -0.25,
                'implied_volatility': 0.58,
                'open_interest': 32000
            }
        ]
    }
    # Buscar mejores opciones
    mejores = find_best_option(dataset_2.get('chain'), direction='put', top_n=1)
    
    print("🎯 Bet option for trade\n")
    print("="*80)
    
    for idx, row in mejores.iterrows():
        print(f"\n#{mejores.index.get_loc(idx) + 1}")
        print(f"Strike: ${row['strike']}")
        print(f"Ask: ${row['ask']:.2f} | Delta: {row['delta']:.3f} | Gamma: {row['gamma']:.3f}")
        print(f"Volume: {row['volume']} | OI: {row['open_interest']}")
        print(f"\n📊 SCORE TOTAL: {row['total_score']:.1f}/115 puntos")
        print(f"   - Liquidez: {row['breakdown']['liquidity']:.1f}/25")
        print(f"   - Spread: {row['breakdown']['spread']:.1f}/15")
        print(f"   - Delta: {row['breakdown']['delta']:.1f}/20")
        print(f"   - Gamma: {row['breakdown']['gamma']:.1f}/25")
        print(f"   - Theta: {row['breakdown']['theta']:.1f}/15")
        print(f"   - ROI Potencial: {row['breakdown']['roi_potential']:.1f}/15")
        print("-"*80)