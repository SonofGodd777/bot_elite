from __future__ import annotations

import os
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime
from typing import Optional, Tuple

import pandas as pd

CSV_CANDIDATOS = [
    os.path.join('data', 'stats_partidos.csv'),
    'stats_partidos.csv',
]
DB_PATH = 'bot_elite.db'
TABLE_DB = 'partidos_historicos'

OUT_TXT = 'DIAGNOSTICO_LABORATORIO_V1_1.txt'
OUT_CSV = 'diagnostico_descartes_muestra.csv'

ESSENTIAL_COLS = [
    'match_id', 'liga', 'local', 'visitante', 'fecha',
    'goles_home', 'goles_away', 'season'
]


def find_source() -> Tuple[str, str]:
    for path in CSV_CANDIDATOS:
        if os.path.isfile(path):
            return 'csv', path
    if os.path.isfile(DB_PATH):
        try:
            conn = sqlite3.connect(DB_PATH)
            exists = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                (TABLE_DB,),
            ).fetchone()
            conn.close()
            if exists:
                return 'db', DB_PATH
        except Exception:
            pass
    raise FileNotFoundError('No encontré data/stats_partidos.csv ni tabla partidos_historicos en bot_elite.db')


def load_df() -> Tuple[pd.DataFrame, str]:
    source_type, path = find_source()
    if source_type == 'csv':
        df = pd.read_csv(path)
        return df, f'CSV: {path}'

    conn = sqlite3.connect(path)
    df = pd.read_sql_query(f'SELECT * FROM {TABLE_DB}', conn)
    conn.close()
    return df, f'DB: {path} -> {TABLE_DB}'


def parse_fecha(value) -> Optional[pd.Timestamp]:
    if pd.isna(value):
        return None

    # timestamp unix
    try:
        if isinstance(value, (int, float)) or (isinstance(value, str) and re.fullmatch(r'\d{10,13}', value.strip())):
            iv = int(float(value))
            if iv > 10**12:
                iv = iv // 1000
            return pd.to_datetime(iv, unit='s', errors='coerce')
    except Exception:
        pass

    try:
        ts = pd.to_datetime(value, errors='coerce')
        if pd.isna(ts):
            return None
        return ts
    except Exception:
        return None


SEASON_PATTERNS = [
    re.compile(r'^(\d{2})/(\d{2})$'),
    re.compile(r'^(\d{4})/(\d{4})$'),
    re.compile(r'^(\d{4})-(\d{4})$'),
    re.compile(r'^(\d{4})$'),
]


def season_sort_key(season_value) -> Optional[int]:
    if pd.isna(season_value):
        return None
    s = str(season_value).strip()
    if not s:
        return None

    m = SEASON_PATTERNS[0].match(s)
    if m:
        a, b = m.groups()
        start = 2000 + int(a)
        end = 2000 + int(b)
        if end < start:
            end += 100
        return start * 10000 + end

    m = SEASON_PATTERNS[1].match(s)
    if m:
        start, end = map(int, m.groups())
        return start * 10000 + end

    m = SEASON_PATTERNS[2].match(s)
    if m:
        start, end = map(int, m.groups())
        return start * 10000 + end

    m = SEASON_PATTERNS[3].match(s)
    if m:
        year = int(m.group(1))
        return year * 10000 + (year + 1)

    # intenta extraer un año base si viene sucio
    years = re.findall(r'\d{4}', s)
    if len(years) >= 2:
        start, end = int(years[0]), int(years[1])
        return start * 10000 + end
    if len(years) == 1:
        year = int(years[0])
        return year * 10000 + (year + 1)

    return None


def normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    rename_map = {}
    for c in df.columns:
        lc = c.lower().strip()
        if lc == 'home':
            rename_map[c] = 'local'
        elif lc == 'away':
            rename_map[c] = 'visitante'
        elif lc == 'fecha_ts':
            rename_map[c] = 'fecha'
    if rename_map:
        df = df.rename(columns=rename_map)
    return df


def main():
    df, source_desc = load_df()
    df = normalize_columns(df)

    total_raw = len(df)
    original_cols = list(df.columns)

    report = []
    report.append('=== DIAGNOSTICO LABORATORIO HISTORICO v1.1 ===')
    report.append(f'Fuente: {source_desc}')
    report.append(f'Filas brutas: {total_raw:,}')
    report.append(f'Columnas detectadas: {len(original_cols)}')
    report.append('')

    missing_cols = [c for c in ESSENTIAL_COLS if c not in df.columns]
    if missing_cols:
        report.append('⚠️ Columnas esenciales faltantes: ' + ', '.join(missing_cols))
        # crea vacías para seguir diagnosticando
        for c in missing_cols:
            df[c] = pd.NA
    else:
        report.append('✅ Están las columnas esenciales base.')
    report.append('')

    # duplicados por match_id
    dup_match = 0
    if 'match_id' in df.columns:
        dup_match = int(df['match_id'].duplicated(keep='first').sum())
    report.append(f'Duplicados por match_id: {dup_match:,}')

    # parse fecha
    df['_fecha_parsed'] = df['fecha'].apply(parse_fecha)
    bad_fecha = int(df['_fecha_parsed'].isna().sum())
    report.append(f'Fechas no parseadas: {bad_fecha:,}')

    # season parsing
    df['_season_key'] = df['season'].apply(season_sort_key)
    bad_season = int(df['_season_key'].isna().sum())
    report.append(f'Seasons no interpretadas: {bad_season:,}')
    report.append('')

    # nulos esenciales por columna
    report.append('=== NULOS / VACIOS EN COLUMNAS ESENCIALES ===')
    null_stats = {}
    for c in ESSENTIAL_COLS:
        if c in df.columns:
            n = int(df[c].isna().sum() + (df[c].astype(str).str.strip() == '').sum())
            null_stats[c] = n
            report.append(f'- {c}: {n:,}')
    report.append('')

    # razones de descarte fila a fila
    reason_counter = Counter()
    sample_rows = []

    for _, row in df.iterrows():
        reasons = []
        for c in ['match_id', 'liga', 'local', 'visitante', 'fecha', 'goles_home', 'goles_away', 'season']:
            v = row.get(c, pd.NA)
            if pd.isna(v) or str(v).strip() == '':
                reasons.append(f'falta_{c}')

        if pd.isna(row.get('_fecha_parsed')):
            reasons.append('fecha_no_parseada')
        if pd.isna(row.get('_season_key')):
            reasons.append('season_no_interpretable')

        if reasons:
            reason_counter.update(reasons)
            if len(sample_rows) < 300:
                sample_rows.append({
                    'match_id': row.get('match_id'),
                    'liga': row.get('liga'),
                    'season': row.get('season'),
                    'fecha': row.get('fecha'),
                    'local': row.get('local'),
                    'visitante': row.get('visitante'),
                    'reasons': ' | '.join(reasons),
                })

    report.append('=== RAZONES DE DESCARTE / PROBLEMAS ===')
    if reason_counter:
        for k, v in reason_counter.most_common():
            report.append(f'- {k}: {v:,}')
    else:
        report.append('No se detectaron razones fuertes de descarte base.')
    report.append('')

    # versión “usable” base
    usable_base = df[
        df['_fecha_parsed'].notna() &
        df['_season_key'].notna() &
        df['match_id'].notna() &
        df['liga'].astype(str).str.strip().ne('') &
        df['local'].astype(str).str.strip().ne('') &
        df['visitante'].astype(str).str.strip().ne('') &
        df['goles_home'].notna() &
        df['goles_away'].notna()
    ].copy()

    before_dup = len(usable_base)
    usable_base = usable_base.drop_duplicates(subset=['match_id'], keep='last')
    after_dup = len(usable_base)

    report.append('=== FILTRO BASE USABLE ===')
    report.append(f'Usables antes de deduplicar: {before_dup:,}')
    report.append(f'Usables después de deduplicar: {after_dup:,}')
    report.append('')

    # top ligas / temporadas
    report.append('=== TOP LIGAS (USABLES) ===')
    liga_counts = usable_base['liga'].astype(str).value_counts().head(20)
    for liga, cnt in liga_counts.items():
        report.append(f'- {liga}: {cnt:,}')
    report.append('')

    report.append('=== TOP SEASONS (USABLES) ===')
    season_counts = usable_base['season'].astype(str).value_counts().head(20)
    for season, cnt in season_counts.items():
        report.append(f'- {season}: {cnt:,}')
    report.append('')

    # últimas 3 temporadas por liga
    final_parts = []
    per_liga_info = []
    for liga, g in usable_base.groupby('liga', dropna=False):
        seasons_sorted = sorted(g['_season_key'].dropna().unique().tolist(), reverse=True)
        top3 = set(seasons_sorted[:3])
        g2 = g[g['_season_key'].isin(top3)].copy()
        final_parts.append(g2)
        per_liga_info.append({
            'liga': liga,
            'rows_usable': len(g),
            'seasons_detected': len(seasons_sorted),
            'rows_top3': len(g2),
            'top3_keys': ', '.join(map(str, seasons_sorted[:3]))
        })

    final_df = pd.concat(final_parts, ignore_index=True) if final_parts else usable_base.iloc[0:0].copy()

    report.append('=== ULTIMAS 3 TEMPORADAS POR LIGA ===')
    report.append(f'Partidos finales usados: {len(final_df):,}')
    report.append(f'Ligas consideradas: {len(per_liga_info):,}')
    report.append('')

    report.append('=== DETALLE POR LIGA ===')
    for item in sorted(per_liga_info, key=lambda x: x['rows_top3'], reverse=True)[:30]:
        report.append(
            f"- {item['liga']}: usables={item['rows_usable']:,}, "
            f"seasons={item['seasons_detected']}, top3={item['rows_top3']:,}, keys={item['top3_keys']}"
        )
    report.append('')

    # rango fechas
    if not usable_base.empty:
        report.append('=== RANGO FECHAS USABLES ===')
        report.append(f"- Min: {usable_base['_fecha_parsed'].min()}")
        report.append(f"- Max: {usable_base['_fecha_parsed'].max()}")
        report.append('')

    # ejemplos de season raras
    raw_season_counts = df['season'].astype(str).value_counts().head(40)
    report.append('=== MUESTRA DE VALORES DE SEASON ===')
    for s, cnt in raw_season_counts.items():
        report.append(f'- {s}: {cnt:,} | key={season_sort_key(s)}')

    with open(OUT_TXT, 'w', encoding='utf-8') as f:
        f.write('\n'.join(report))

    if sample_rows:
        pd.DataFrame(sample_rows).to_csv(OUT_CSV, index=False, encoding='utf-8')
    else:
        pd.DataFrame(columns=['match_id','liga','season','fecha','local','visitante','reasons']).to_csv(OUT_CSV, index=False, encoding='utf-8')

    print('=== DIAGNOSTICO COMPLETADO ===')
    print(f'Fuente: {source_desc}')
    print(f'Filas brutas: {total_raw:,}')
    print(f'Usables base: {after_dup:,}')
    print(f'Final últimas 3 temporadas por liga: {len(final_df):,}')
    print(f'Reporte: {OUT_TXT}')
    print(f'Muestra descartes: {OUT_CSV}')


if __name__ == '__main__':
    main()
