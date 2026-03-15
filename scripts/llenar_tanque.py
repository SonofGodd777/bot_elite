import pandas as pd
import database as db
import os

def cargar_sabiduria():
    archivo = "stats_jugadores_nuevo.csv"
    if not os.path.exists(archivo):
        print(f"❌ Error: No encuentro el archivo {archivo}")
        return

    print(f"🚀 Inyectando datos desde {archivo}...")
    try:
        df = pd.read_csv(archivo)
        
        # 🛠️ BLINDAJE DE COLUMNAS: Si no existen, las creamos con 0
        columnas_necesarias = {
            'tarjetas_amarillas': 0,
            'disparos_total': 0,
            'disparos_arco': 0,
            'minutos': 90,
            'rating': 0,
            'posicion': 'N/A',
            'equipo': 'Desconocido',
            'liga': 'Desconocida'
        }

        for col, default in columnas_necesarias.items():
            if col not in df.columns:
                df[col] = default
            else:
                # Aseguramos que los datos numéricos sean números de verdad
                if col in ['tarjetas_amarillas', 'disparos_total', 'disparos_arco', 'rating', 'minutos']:
                    df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0)

        total_cargados = 0
        for _, r in df.iterrows():
            # Usamos la función que inyectamos en database.py
            db.save_backtest_player(
                match_id="HISTORIAL_CARGA",
                liga=str(r['liga']),
                home="N/A", away="N/A",
                equipo=str(r['equipo']),
                es_local=1,
                jugador=str(r['jugador']),
                posicion=str(r['posicion']),
                minutos=int(r['minutos']),
                disparos=float(r['disparos_total']),
                arco=float(r['disparos_arco']),
                tarjetas=float(r['tarjetas_amarillas']),
                rating=float(r['rating'])
            )
            total_cargados += 1
            
        print(f"✅ ÉXITO: Se cargaron {total_cargados} registros.")
        print("⛽ TANQUE LLENO. El Ferrari ya sabe quiénes son los carniceros.")

    except Exception as e:
        print(f"❌ ERROR CRÍTICO al procesar el CSV: {e}")

if __name__ == "__main__":
    cargar_sabiduria()