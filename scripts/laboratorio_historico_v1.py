from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd

CSV_PARTIDOS = Path('data/stats_partidos.csv')
DB_PATH = Path('bot_elite.db')
CSV_JUGADORES = Path('stats_jugadores_total.csv')
CSV_JUGADORES_ALT = Path('data/stats_jugadores_total.csv')

OUT_PRED = Path('predicciones_del_bot_partidos.txt')
OUT_TRENDS = Path('tendencias_detectadas.txt')
OUT_PLAYERS = Path('tendencias_jugadores_disparos.txt')
OUT_LOG = Path('BITACORA_LABORATORIO_HISTORICO.md')

VENTANA_PARTIDOS = 10
MIN_MUESTRA = 10
MIN_MUESTRA_CORTA = 8
PESO_RECIENTE = [1.6]*5 + [1.0]*5
MIN_MATCHES_BOT = 5


@dataclass
class Pick:
    mercado: str
    confianza: float
    razon: str
    acerto: Optional[bool]
    detalle_real: str


def _ts_to_dt(value) -> pd.Timestamp:
    try:
        return pd.to_datetime(int(value), unit='s', utc=False)
    except Exception:
        return pd.NaT


def normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    if 'season' not in df.columns:
        if 'fecha' in df.columns:
            fechas = df['fecha'].apply(_ts_to_dt)
            def infer(ts: pd.Timestamp) -> str:
                if pd.isna(ts):
                    return 'SIN_TEMPORADA'
                y = ts.year
                m = ts.month
                if m >= 7:
                    return f"{y}/{str(y+1)[-2:]}"
                return f"{y-1}/{str(y)[-2:]}"
            df['season'] = fechas.apply(infer)
        else:
            df['season'] = 'SIN_TEMPORADA'

    if 'fecha_dt' not in df.columns:
        df['fecha_dt'] = df['fecha'].apply(_ts_to_dt) if 'fecha' in df.columns else pd.NaT

    numeric_cols = [
        'goles_home','goles_away','corners_home','corners_away','disparos_home','disparos_away',
        'al_arco_home','al_arco_away','amarillas_home','amarillas_away','rojas_home','rojas_away',
        'faltas_home','faltas_away','fueras_home','fueras_away','xg_home','xg_away','penales_home',
        'penales_away','penales_fallados_home','penales_fallados_away'
    ]
    for c in numeric_cols:
        if c not in df.columns:
            df[c] = 0.0
        df[c] = pd.to_numeric(df[c], errors='coerce').fillna(0.0)

    return df


def season_sort_key(s: str) -> Tuple[int, int, str]:
    s = str(s or '')
    digits = ''.join(ch if ch.isdigit() or ch == '/' else '' for ch in s)
    if '/' in digits:
        left = digits.split('/')[0]
        try:
            start = int(left)
            if start < 100:
                start += 2000
            return (start, 1, s)
        except Exception:
            pass
    for token in s.replace('-', ' ').split():
        if token.isdigit() and len(token) == 4:
            return (int(token), 0, s)
    return (0, 0, s)


def filtrar_ultimas_3_temporadas(df: pd.DataFrame) -> pd.DataFrame:
    keep = []
    for liga, g in df.groupby('liga'):
        seasons = sorted(g['season'].dropna().astype(str).unique(), key=season_sort_key, reverse=True)
        top = set(seasons[:3])
        keep.append(g[g['season'].astype(str).isin(top)])
    out = pd.concat(keep, ignore_index=True) if keep else df.iloc[0:0].copy()
    return out.sort_values(['fecha_dt','liga','local','visitante']).reset_index(drop=True)


def cargar_partidos() -> pd.DataFrame:
    if CSV_PARTIDOS.exists():
        df = pd.read_csv(CSV_PARTIDOS)
    elif DB_PATH.exists():
        conn = sqlite3.connect(DB_PATH)
        try:
            df = pd.read_sql_query('SELECT * FROM partidos_historicos', conn)
        finally:
            conn.close()
    else:
        raise FileNotFoundError('No encontré data/stats_partidos.csv ni bot_elite.db con partidos_historicos')
    return normalize_columns(df)


def cargar_jugadores() -> pd.DataFrame:
    source = None
    for p in [CSV_JUGADORES, CSV_JUGADORES_ALT]:
        if p.exists():
            source = p
            break
    if source is None and DB_PATH.exists():
        conn = sqlite3.connect(DB_PATH)
        try:
            df = pd.read_sql_query('SELECT * FROM backtest_jugadores', conn)
            source = DB_PATH
        finally:
            conn.close()
    elif source is not None:
        df = pd.read_csv(source)
    else:
        return pd.DataFrame()

    if 'fecha_dt' not in df.columns:
        if 'match_id' in df.columns and DB_PATH.exists():
            # enriquecer con fecha desde partidos_historicos si existe
            try:
                conn = sqlite3.connect(DB_PATH)
                fechas = pd.read_sql_query('SELECT match_id, fecha_ts as fecha FROM partidos_historicos', conn)
                conn.close()
                fechas['fecha_dt'] = fechas['fecha'].apply(_ts_to_dt)
                df = df.merge(fechas[['match_id','fecha_dt']], on='match_id', how='left')
            except Exception:
                df['fecha_dt'] = pd.NaT
        else:
            df['fecha_dt'] = pd.NaT
    if 'season' not in df.columns:
        df['season'] = 'SIN_TEMPORADA'
    for c in ['totalShots','shotsOnTarget','tarjetas_amarillas','tarjetas_rojas','minutesPlayed']:
        if c not in df.columns:
            df[c] = 0.0
        df[c] = pd.to_numeric(df[c], errors='coerce').fillna(0.0)
    return df


def weighted_mean(values: List[float]) -> float:
    if not values:
        return 0.0
    weights = PESO_RECIENTE[:len(values)]
    vals = list(values)[:len(weights)]
    # values expected most recent first
    if len(vals) < len(weights):
        weights = weights[:len(vals)]
    s = sum(v*w for v, w in zip(vals, weights))
    w = sum(weights)
    return s / w if w else 0.0


def team_prev_matches(df: pd.DataFrame, team: str, fecha: pd.Timestamp, n: int = VENTANA_PARTIDOS) -> pd.DataFrame:
    prior = df[(df['fecha_dt'] < fecha) & ((df['local'] == team) | (df['visitante'] == team))].copy()
    prior = prior.sort_values('fecha_dt', ascending=False).head(n)
    return prior


def build_team_context(prior: pd.DataFrame, team: str) -> Dict[str, float]:
    rows = []
    for _, r in prior.iterrows():
        is_home = r['local'] == team
        gf = r['goles_home'] if is_home else r['goles_away']
        ga = r['goles_away'] if is_home else r['goles_home']
        corners_f = r['corners_home'] if is_home else r['corners_away']
        corners_a = r['corners_away'] if is_home else r['corners_home']
        cards_f = r['amarillas_home'] if is_home else r['amarillas_away']
        cards_a = r['amarillas_away'] if is_home else r['amarillas_home']
        reds_f = r['rojas_home'] if is_home else r['rojas_away']
        pens_f = r.get('penales_home', 0.0) if is_home else r.get('penales_away', 0.0)
        shots_ot = r['al_arco_home'] if is_home else r['al_arco_away']
        rows.append({
            'gf': gf, 'ga': ga,
            'total_goals': r['goles_home'] + r['goles_away'],
            'btts_yes': 1.0 if r['goles_home'] > 0 and r['goles_away'] > 0 else 0.0,
            'corners_total': r['corners_home'] + r['corners_away'],
            'cards_total': r['amarillas_home'] + r['amarillas_away'],
            'red_any': 1.0 if (r['rojas_home'] + r['rojas_away']) > 0 else 0.0,
            'penalty_any': 1.0 if (r.get('penales_home', 0.0) + r.get('penales_away', 0.0)) > 0 else 0.0,
            'corners_f': corners_f,
            'cards_f': cards_f,
            'reds_f': reds_f,
            'pens_f': pens_f,
            'shots_ot': shots_ot,
        })
    if not rows:
        return {'muestra': 0}
    # most recent first already
    out = {'muestra': len(rows)}
    for key in rows[0].keys():
        vals = [row[key] for row in rows]
        out[key] = weighted_mean(vals)
    return out


def confidence_from_score(score: float) -> float:
    return max(50.0, min(92.0, round(score, 1)))


def simular_pick_bot(df: pd.DataFrame, row: pd.Series) -> Optional[Pick]:
    fecha = row['fecha_dt']
    home = row['local']
    away = row['visitante']
    home_prev = team_prev_matches(df, home, fecha)
    away_prev = team_prev_matches(df, away, fecha)
    if len(home_prev) < MIN_MATCHES_BOT or len(away_prev) < MIN_MATCHES_BOT:
        return None

    hc = build_team_context(home_prev, home)
    ac = build_team_context(away_prev, away)

    total_goals_est = (hc['gf'] + ac['ga'] + ac['gf'] + hc['ga']) / 2.0
    btts_est = (hc['btts_yes'] + ac['btts_yes']) / 2.0
    corners_est = (hc['corners_total'] + ac['corners_total']) / 2.0
    cards_est = (hc['cards_total'] + ac['cards_total']) / 2.0
    red_est = (hc['red_any'] + ac['red_any']) / 2.0
    pen_est = (hc['penalty_any'] + ac['penalty_any']) / 2.0

    candidates: List[Tuple[float, str, str, bool, str]] = []

    over25_score = ((total_goals_est - 2.35) * 18) + ((btts_est - 0.52) * 22)
    under25_score = ((2.55 - total_goals_est) * 18) + ((0.54 - btts_est) * 10)
    btts_yes_score = ((btts_est - 0.56) * 25) + ((total_goals_est - 2.4) * 12)
    btts_no_score = ((0.46 - btts_est) * 24) + ((2.3 - total_goals_est) * 12)
    corners_score = (corners_est - 8.6) * 9
    cards_score = (cards_est - 3.6) * 10
    red_score = (red_est - 0.18) * 55
    pen_score = (pen_est - 0.17) * 55

    actual_total_goals = row['goles_home'] + row['goles_away']
    actual_btts = row['goles_home'] > 0 and row['goles_away'] > 0
    actual_corners = row['corners_home'] + row['corners_away']
    actual_cards = row['amarillas_home'] + row['amarillas_away']
    actual_red = (row['rojas_home'] + row['rojas_away']) > 0
    actual_pen = (row.get('penales_home', 0.0) + row.get('penales_away', 0.0)) > 0

    candidates.append((abs(over25_score), 'Over 2.5 Goles', f'xG hist≈{total_goals_est:.2f} | BTTS hist≈{btts_est*100:.1f}%', actual_total_goals > 2.5, f'total_goles={actual_total_goals}'))
    candidates.append((abs(under25_score), 'Under 2.5 Goles', f'xG hist≈{total_goals_est:.2f} | BTTS hist≈{btts_est*100:.1f}%', actual_total_goals < 2.5, f'total_goles={actual_total_goals}'))
    candidates.append((abs(btts_yes_score), 'BTTS Sí', f'BTTS hist≈{btts_est*100:.1f}% | goles est≈{total_goals_est:.2f}', actual_btts, f'btts={"SI" if actual_btts else "NO"}'))
    candidates.append((abs(btts_no_score), 'BTTS No', f'BTTS hist≈{btts_est*100:.1f}% | goles est≈{total_goals_est:.2f}', not actual_btts, f'btts={"SI" if actual_btts else "NO"}'))
    candidates.append((abs(corners_score), 'Corners Over 8.5', f'corners hist≈{corners_est:.2f}', actual_corners > 8.5, f'corners={actual_corners}'))
    candidates.append((abs(cards_score), 'Tarjetas Over 3.5', f'tarjetas hist≈{cards_est:.2f}', actual_cards > 3.5, f'tarjetas={actual_cards}'))
    candidates.append((abs(red_score), 'Arriesgada Roja Sí', f'roja hist≈{red_est*100:.1f}%', actual_red, f'roja={"SI" if actual_red else "NO"}'))
    candidates.append((abs(pen_score), 'Arriesgada Penal Sí', f'penal hist≈{pen_est*100:.1f}%', actual_pen, f'penal={"SI" if actual_pen else "NO"}'))

    best = max(candidates, key=lambda x: x[0])
    conf = confidence_from_score(best[0])
    return Pick(mercado=best[1], confianza=conf, razon=best[2], acerto=bool(best[3]), detalle_real=best[4])


def formato_muestra(n: int) -> str:
    if n >= MIN_MUESTRA:
        return f'{n} partidos'
    if n >= MIN_MUESTRA_CORTA:
        return f'{n} partidos (muestra corta)'
    return f'{n} partidos'


def clasificar_tendencia(pct: float, n: int, arriesgada: bool = False) -> Optional[str]:
    if arriesgada:
        return 'ARRIESGADA' if n >= MIN_MUESTRA_CORTA else None
    if n < MIN_MUESTRA_CORTA:
        return None
    if pct >= 75 and n >= MIN_MUESTRA:
        return 'ORO'
    if pct >= 65 and n >= MIN_MUESTRA:
        return 'PLATA'
    if pct >= 55 and n >= MIN_MUESTRA:
        return 'BRONCE'
    if pct >= 55 and n >= MIN_MUESTRA_CORTA:
        return 'BRONCE (muestra corta)'
    return None


def generar_tendencias(df: pd.DataFrame) -> Dict[str, List[Dict[str, object]]]:
    registros = {'ORO': [], 'PLATA': [], 'BRONCE': [], 'ARRIESGADA': []}
    metrics = [
        ('Over 2.5 Goles', lambda g: (g['goles_home'] + g['goles_away']) > 2.5, False),
        ('Under 2.5 Goles', lambda g: (g['goles_home'] + g['goles_away']) < 2.5, False),
        ('BTTS Sí', lambda g: (g['goles_home'] > 0) & (g['goles_away'] > 0), False),
        ('BTTS No', lambda g: ~((g['goles_home'] > 0) & (g['goles_away'] > 0)), False),
        ('Corners Over 8.5', lambda g: (g['corners_home'] + g['corners_away']) > 8.5, False),
        ('Corners Over 9.5', lambda g: (g['corners_home'] + g['corners_away']) > 9.5, False),
        ('Tarjetas Over 3.5', lambda g: (g['amarillas_home'] + g['amarillas_away']) > 3.5, False),
        ('Tarjetas Over 4.5', lambda g: (g['amarillas_home'] + g['amarillas_away']) > 4.5, False),
        ('Roja Sí', lambda g: (g['rojas_home'] + g['rojas_away']) > 0, True),
        ('Penal Sí', lambda g: (g.get('penales_home', 0.0) + g.get('penales_away', 0.0)) > 0, True),
    ]

    for liga, g in df.groupby('liga'):
        g = g.sort_values('fecha_dt')
        seasons = sorted(g['season'].astype(str).unique(), key=season_sort_key, reverse=True)
        seasons_txt = ', '.join(seasons)
        for name, func, arr in metrics:
            cond = func(g)
            n = int(cond.shape[0])
            pct = round(float(cond.mean() * 100), 2) if n else 0.0
            tier = clasificar_tendencia(pct, n, arriesgada=arr)
            if tier:
                bucket = 'ARRIESGADA' if arr else tier.split(' ')[0]
                registros[bucket].append({
                    'liga': liga,
                    'mercado': name,
                    'porcentaje': pct,
                    'muestra': n,
                    'detalle': f'temporadas usadas: {seasons_txt}',
                    'tier': tier,
                })

    for k in registros:
        registros[k] = sorted(registros[k], key=lambda x: (-x['porcentaje'], -x['muestra'], x['liga']))
    return registros


def generar_tendencias_jugadores(df_players: pd.DataFrame, partidos_filtrados: pd.DataFrame) -> List[Dict[str, object]]:
    if df_players.empty:
        return []
    valid_match_ids = set(partidos_filtrados['match_id'].astype(int).tolist()) if 'match_id' in partidos_filtrados.columns else set()
    df = df_players.copy()
    if valid_match_ids:
        df = df[df['match_id'].astype(int).isin(valid_match_ids)]
    if df.empty:
        return []
    if 'liga' not in df.columns:
        df['liga'] = 'SIN_LIGA'
    rows = []
    for (liga, season, jugador, equipo), g in df.groupby(['liga','season','jugador','equipo']):
        g = g.sort_values('fecha_dt')
        n = len(g)
        if n < MIN_MUESTRA_CORTA:
            continue
        avg_shots = round(float(g['totalShots'].mean()), 2)
        avg_sot = round(float(g['shotsOnTarget'].mean()), 2)
        p_sot05 = round(float((g['shotsOnTarget'] >= 1).mean() * 100), 2)
        p_shots15 = round(float((g['totalShots'] >= 2).mean() * 100), 2)
        p_cards = round(float((g['tarjetas_amarillas'] >= 1).mean() * 100), 2)
        first_date = g['fecha_dt'].min()
        last_date = g['fecha_dt'].max()

        for mercado, pct in [
            ('Jugador +0.5 Disparos a Puerta', p_sot05),
            ('Jugador +1.5 Disparos', p_shots15),
            ('Jugador Tarjeta Sí', p_cards),
        ]:
            tier = clasificar_tendencia(pct, n, arriesgada=False)
            if tier:
                rows.append({
                    'liga': liga,
                    'season': season,
                    'jugador': jugador,
                    'equipo': equipo,
                    'mercado': mercado,
                    'porcentaje': pct,
                    'muestra': n,
                    'avg_shots': avg_shots,
                    'avg_sot': avg_sot,
                    'desde': '' if pd.isna(first_date) else first_date.strftime('%Y-%m-%d'),
                    'hasta': '' if pd.isna(last_date) else last_date.strftime('%Y-%m-%d'),
                    'tier': tier,
                })
    rows.sort(key=lambda x: (-x['porcentaje'], -x['muestra'], x['jugador']))
    return rows


def escribir_predicciones(df: pd.DataFrame) -> Tuple[int, int]:
    total = 0
    aciertos = 0
    lines = []
    lines.append('PREDICCIONES DEL BOT DE PARTIDOS\n')
    lines.append('Laboratorio histórico v1 | Opción A: últimas 3 temporadas por liga\n')
    lines.append(f'Ventana previa del bot: últimos {VENTANA_PARTIDOS} partidos | mínimo operativo: {MIN_MATCHES_BOT}\n')
    lines.append('='*90 + '\n\n')

    for _, row in df.sort_values('fecha_dt').iterrows():
        pick = simular_pick_bot(df, row)
        if pick is None:
            continue
        total += 1
        if pick.acerto:
            aciertos += 1
        fecha_txt = '' if pd.isna(row['fecha_dt']) else row['fecha_dt'].strftime('%Y-%m-%d')
        estado = 'ACIERTO' if pick.acerto else 'FALLO'
        lines.extend([
            f'Partido: {row["local"]} vs {row["visitante"]}\n',
            f'Fecha: {fecha_txt} | Liga: {row["liga"]} | Temporada: {row["season"]}\n',
            f'Predicción del bot: {pick.mercado}\n',
            f'Probabilidad/Confianza estimada: {pick.confianza:.1f}%\n',
            f'Respaldo: {pick.razon}\n',
            f'Qué terminó pasando: {pick.detalle_real}\n',
            f'Resultado del test: {estado}\n',
            '-'*90 + '\n'
        ])

    hit_rate = (aciertos / total * 100) if total else 0.0
    resumen = [
        'RESUMEN EJECUTIVO\n',
        f'Predicciones evaluadas: {total}\n',
        f'Aciertos: {aciertos}\n',
        f'Hit rate: {hit_rate:.2f}%\n',
        '\n' + '='*90 + '\n\n'
    ]
    OUT_PRED.write_text(''.join(resumen + lines), encoding='utf-8')
    return total, aciertos


def escribir_tendencias(registros: Dict[str, List[Dict[str, object]]]) -> None:
    lines = []
    lines.append('TENDENCIAS DETECTADAS\n')
    lines.append('Clasificación aprobada: Oro 75%+ | Plata 65-74% | Bronce 55-64% | Arriesgadas = rojas y penales\n')
    lines.append(f'Muestra mínima base: {MIN_MUESTRA} partidos | 8-9 = muestra corta\n')
    lines.append('='*100 + '\n\n')

    for sec in ['ORO','PLATA','BRONCE','ARRIESGADA']:
        lines.append(f'## {sec}\n')
        if not registros.get(sec):
            lines.append('Sin registros para esta categoría.\n\n')
            continue
        for item in registros[sec]:
            lines.append(
                f"- {item['liga']} | {item['mercado']} | {item['porcentaje']:.2f}% | "
                f"{formato_muestra(int(item['muestra']))} | {item['detalle']} | {item['tier']}\n"
            )
        lines.append('\n')

    OUT_TRENDS.write_text(''.join(lines), encoding='utf-8')


def escribir_tendencias_jugadores(rows: List[Dict[str, object]]) -> None:
    lines = []
    lines.append('TENDENCIAS JUGADORES DISPAROS\n')
    lines.append('Separado por jugador, liga, temporada y muestra real por partido.\n')
    lines.append('='*100 + '\n\n')
    if not rows:
        lines.append('No hubo tendencias de jugadores con muestra suficiente.\n')
        OUT_PLAYERS.write_text(''.join(lines), encoding='utf-8')
        return

    for item in rows:
        lines.append(
            f"- {item['jugador']} | {item['equipo']} | {item['liga']} | {item['season']} | "
            f"{item['mercado']} | {item['porcentaje']:.2f}% | {formato_muestra(int(item['muestra']))} | "
            f"avg shots={item['avg_shots']} | avg sot={item['avg_sot']} | rango={item['desde']} a {item['hasta']} | {item['tier']}\n"
        )
    OUT_PLAYERS.write_text(''.join(lines), encoding='utf-8')


def escribir_bitacora(df_full: pd.DataFrame, df_filtrado: pd.DataFrame, pred_total: int, pred_hits: int, tendencias: Dict[str, List[Dict[str, object]]], players_rows: List[Dict[str, object]]) -> None:
    fechas = df_filtrado['fecha_dt'].dropna()
    first_date = fechas.min().strftime('%Y-%m-%d') if not fechas.empty else 'N/D'
    last_date = fechas.max().strftime('%Y-%m-%d') if not fechas.empty else 'N/D'
    text = f"""# Bitácora laboratorio histórico v1

## Decisión aplicada
- Estrategia: **Opción A**
- Regla: usar solo las **últimas 3 temporadas por liga**.
- Razón: primera versión más limpia, menos ruido de contextos viejos y menor riesgo de sesgo.

## Fuentes
- Partidos cargados totales: {len(df_full):,}
- Partidos usados en laboratorio: {len(df_filtrado):,}
- Ligas usadas: {df_filtrado['liga'].nunique()}
- Rango usado: {first_date} -> {last_date}

## Reglas activas
- Ventana previa del bot: {VENTANA_PARTIDOS} partidos
- Muestra mínima base: {MIN_MUESTRA}
- Muestra corta: {MIN_MUESTRA_CORTA}-{MIN_MUESTRA-1}
- Oro: 75%+
- Plata: 65%-74%
- Bronce: 55%-64%
- Arriesgadas: rojas y penales

## Resultados v1
- Predicciones evaluadas: {pred_total}
- Aciertos: {pred_hits}
- Hit rate: {(pred_hits / pred_total * 100) if pred_total else 0.0:.2f}%
- Tendencias ORO: {len(tendencias.get('ORO', []))}
- Tendencias PLATA: {len(tendencias.get('PLATA', []))}
- Tendencias BRONCE: {len(tendencias.get('BRONCE', []))}
- Tendencias ARRIESGADAS: {len(tendencias.get('ARRIESGADA', []))}
- Tendencias jugadores: {len(players_rows)}

## Pendientes recomendados
1. Comparar este laboratorio v1 con el motor real del bot para medir brecha.
2. Añadir cuotas históricas si luego aparecen fuentes fiables.
3. Ajustar ponderación por recencia en una v2 (opción B) solo después de validar esta base.
4. Integrar penales más fino si tu CSV final ya trae ese dato completo en todas las ligas.
"""
    OUT_LOG.write_text(text, encoding='utf-8')


def main() -> None:
    partidos_full = cargar_partidos()
    partidos_filtrados = filtrar_ultimas_3_temporadas(partidos_full)
    tendencias = generar_tendencias(partidos_filtrados)
    pred_total, pred_hits = escribir_predicciones(partidos_filtrados)
    escribir_tendencias(tendencias)
    jugadores = cargar_jugadores()
    players_rows = generar_tendencias_jugadores(jugadores, partidos_filtrados)
    escribir_tendencias_jugadores(players_rows)
    escribir_bitacora(partidos_full, partidos_filtrados, pred_total, pred_hits, tendencias, players_rows)

    print('✅ Laboratorio histórico v1 completado')
    print(f'   Partidos cargados: {len(partidos_full):,}')
    print(f'   Partidos usados (últimas 3 temporadas por liga): {len(partidos_filtrados):,}')
    print(f'   Predicciones guardadas: {OUT_PRED}')
    print(f'   Tendencias guardadas: {OUT_TRENDS}')
    print(f'   Tendencias jugadores: {OUT_PLAYERS}')
    print(f'   Bitácora: {OUT_LOG}')


if __name__ == '__main__':
    main()
