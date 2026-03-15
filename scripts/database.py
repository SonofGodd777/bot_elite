"""
💾 DATABASE v1.1 — SQLite local
Cache + Tracking + Backtest tables
"""
import os
import json
import sqlite3
from datetime import datetime, timedelta

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(ROOT_DIR, "bot_elite.db")


def _conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    conn = _conn()
    conn.executescript("""
        -- ═══ CACHE API ═══
        CREATE TABLE IF NOT EXISTS team_stats (
            team_id INTEGER, league_id INTEGER, season INTEGER,
            data TEXT, updated_at TEXT,
            PRIMARY KEY (team_id, league_id, season)
        );
        CREATE TABLE IF NOT EXISTS standings (
            league_id INTEGER, season INTEGER,
            data TEXT, updated_at TEXT,
            PRIMARY KEY (league_id, season)
        );
        CREATE TABLE IF NOT EXISTS players (
            team_id INTEGER, league_id INTEGER, season INTEGER,
            data TEXT, updated_at TEXT,
            PRIMARY KEY (team_id, league_id, season)
        );
        CREATE TABLE IF NOT EXISTS h2h (
            team1_id INTEGER, team2_id INTEGER,
            data TEXT, updated_at TEXT,
            PRIMARY KEY (team1_id, team2_id)
        );
        CREATE TABLE IF NOT EXISTS last_fixtures (
            team_id INTEGER, count INTEGER DEFAULT 5,
            data TEXT, updated_at TEXT,
            PRIMARY KEY (team_id, count)
        );
        CREATE TABLE IF NOT EXISTS predictions (
            fixture_id INTEGER PRIMARY KEY,
            data TEXT, updated_at TEXT
        );
        CREATE TABLE IF NOT EXISTS update_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tipo TEXT, registros INTEGER, calls_usadas INTEGER,
            duracion_seg REAL, fecha TEXT
        );

        -- ═══ BET TRACKING ═══
        CREATE TABLE IF NOT EXISTS bet_tracking (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fixture_id INTEGER,
            home TEXT,
            away TEXT,
            liga TEXT,
            fecha_partido TEXT,
            mercado TEXT,
            seleccion TEXT,
            cuota REAL,
            prob_bot REAL,
            confianza_rango TEXT,
            tipo_mercado TEXT,
            es_vivo INTEGER DEFAULT 0,
            resultado TEXT DEFAULT 'pendiente',
            gano INTEGER DEFAULT -1,
            goles_home INTEGER DEFAULT -1,
            goles_away INTEGER DEFAULT -1,
            fecha_registro TEXT,
            fecha_verificado TEXT,
            usuario TEXT DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_tracking_fixture ON bet_tracking(fixture_id);
        CREATE INDEX IF NOT EXISTS idx_tracking_resultado ON bet_tracking(resultado);
        CREATE INDEX IF NOT EXISTS idx_tracking_tipo ON bet_tracking(tipo_mercado);

        -- ═══ BACKTEST — Motor Poisson ═══
        CREATE TABLE IF NOT EXISTS backtest_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fixture_id INTEGER,
            liga TEXT,
            home TEXT,
            away TEXT,
            fecha TEXT,
            mercado TEXT,
            prob_poisson REAL,
            cuota REAL,
            valor REAL,
            resultado TEXT,
            gano INTEGER DEFAULT -1,
            goles_home INTEGER DEFAULT -1,
            goles_away INTEGER DEFAULT -1,
            fecha_evaluado TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_br_liga ON backtest_results(liga);
        CREATE INDEX IF NOT EXISTS idx_br_mercado ON backtest_results(mercado);

        -- ═══ BACKTEST JUGADORES ═══
        CREATE TABLE IF NOT EXISTS backtest_jugadores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id TEXT,
            liga TEXT,
            home TEXT,
            away TEXT,
            equipo TEXT,
            es_local INTEGER,
            jugador TEXT,
            posicion TEXT,
            minutos INTEGER DEFAULT 0,
            disparos_total REAL DEFAULT 0,
            disparos_arco REAL DEFAULT 0,
            tarjetas_amarillas REAL DEFAULT 0, -- 🟨 ESTA ES LA COLUMNA NUEVA
            rating REAL DEFAULT 0,
            fecha_carga TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_bj_jugador ON backtest_jugadores(jugador);
        CREATE INDEX IF NOT EXISTS idx_bj_equipo ON backtest_jugadores(equipo);
        CREATE INDEX IF NOT EXISTS idx_bj_liga ON backtest_jugadores(liga);

        -- ═══ BACKTEST TENDENCIAS ═══
        CREATE TABLE IF NOT EXISTS backtest_tendencias (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            liga TEXT,
            mercado TEXT,
            total INTEGER DEFAULT 0,
            aciertos INTEGER DEFAULT 0,
            precision_pct REAL DEFAULT 0,
            nota TEXT DEFAULT '',
            fecha_actualizado TEXT,
            UNIQUE(liga, mercado)
        );
        CREATE INDEX IF NOT EXISTS idx_bt_liga ON backtest_tendencias(liga);
    """)
    conn.commit()
    conn.close()


def _is_fresh(updated_at_str, max_hours):
    if not updated_at_str:
        return False
    try:
        updated = datetime.fromisoformat(updated_at_str)
        return datetime.now() - updated < timedelta(hours=max_hours)
    except Exception:
        return False


def _now():
    return datetime.now().isoformat()


# ═══ TEAM STATS (24h) ═══
def get_team_stats(team_id, league_id, season, max_hours=24):
    conn = _conn()
    row = conn.execute(
        "SELECT data, updated_at FROM team_stats WHERE team_id=? AND league_id=? AND season=?",
        (team_id, league_id, season)).fetchone()
    conn.close()
    if row and _is_fresh(row["updated_at"], max_hours):
        return json.loads(row["data"])
    return None

def save_team_stats(team_id, league_id, season, data):
    conn = _conn()
    conn.execute(
        "INSERT OR REPLACE INTO team_stats VALUES (?,?,?,?,?)",
        (team_id, league_id, season, json.dumps(data), _now()))
    conn.commit()
    conn.close()


# ═══ STANDINGS (24h) ═══
def get_standings(league_id, season, max_hours=24):
    conn = _conn()
    row = conn.execute(
        "SELECT data, updated_at FROM standings WHERE league_id=? AND season=?",
        (league_id, season)).fetchone()
    conn.close()
    if row and _is_fresh(row["updated_at"], max_hours):
        return json.loads(row["data"])
    return None

def save_standings(league_id, season, data):
    conn = _conn()
    conn.execute(
        "INSERT OR REPLACE INTO standings VALUES (?,?,?,?)",
        (league_id, season, json.dumps(data), _now()))
    conn.commit()
    conn.close()


# ═══ PLAYERS (48h) ═══
def get_players(team_id, league_id, season, max_hours=48):
    conn = _conn()
    row = conn.execute(
        "SELECT data, updated_at FROM players WHERE team_id=? AND league_id=? AND season=?",
        (team_id, league_id, season)).fetchone()
    conn.close()
    if row and _is_fresh(row["updated_at"], max_hours):
        return json.loads(row["data"])
    return None

def save_players(team_id, league_id, season, data):
    conn = _conn()
    conn.execute(
        "INSERT OR REPLACE INTO players VALUES (?,?,?,?,?)",
        (team_id, league_id, season, json.dumps(data), _now()))
    conn.commit()
    conn.close()


# ═══ H2H (720h = 30 días) ═══
def get_h2h(team1_id, team2_id, max_hours=720):
    t1, t2 = min(team1_id, team2_id), max(team1_id, team2_id)
    conn = _conn()
    row = conn.execute(
        "SELECT data, updated_at FROM h2h WHERE team1_id=? AND team2_id=?",
        (t1, t2)).fetchone()
    conn.close()
    if row and _is_fresh(row["updated_at"], max_hours):
        return json.loads(row["data"])
    return None

def save_h2h(team1_id, team2_id, data):
    t1, t2 = min(team1_id, team2_id), max(team1_id, team2_id)
    conn = _conn()
    conn.execute(
        "INSERT OR REPLACE INTO h2h VALUES (?,?,?,?)",
        (t1, t2, json.dumps(data), _now()))
    conn.commit()
    conn.close()


# ═══ LAST FIXTURES (24h) ═══
def get_last_fixtures(team_id, count=5, max_hours=24):
    conn = _conn()
    row = conn.execute(
        "SELECT data, updated_at FROM last_fixtures WHERE team_id=? AND count=?",
        (team_id, count)).fetchone()
    conn.close()
    if row and _is_fresh(row["updated_at"], max_hours):
        return json.loads(row["data"])
    return None

def save_last_fixtures(team_id, count, data):
    conn = _conn()
    conn.execute(
        "INSERT OR REPLACE INTO last_fixtures VALUES (?,?,?,?)",
        (team_id, count, json.dumps(data), _now()))
    conn.commit()
    conn.close()


# ═══ PREDICTIONS (12h) ═══
def get_predictions(fixture_id, max_hours=12):
    conn = _conn()
    row = conn.execute(
        "SELECT data, updated_at FROM predictions WHERE fixture_id=?",
        (fixture_id,)).fetchone()
    conn.close()
    if row and _is_fresh(row["updated_at"], max_hours):
        return json.loads(row["data"])
    return None

def save_predictions(fixture_id, data):
    conn = _conn()
    conn.execute(
        "INSERT OR REPLACE INTO predictions VALUES (?,?,?)",
        (fixture_id, json.dumps(data), _now()))
    conn.commit()
    conn.close()


# ═══ UPDATE LOG ═══
def log_update(tipo, registros, calls_usadas, duracion_seg):
    conn = _conn()
    conn.execute(
        "INSERT INTO update_log (tipo, registros, calls_usadas, duracion_seg, fecha) VALUES (?,?,?,?,?)",
        (tipo, registros, calls_usadas, duracion_seg, _now()))
    conn.commit()
    conn.close()

def get_last_update(tipo):
    conn = _conn()
    row = conn.execute(
        "SELECT fecha, registros, calls_usadas FROM update_log WHERE tipo=? ORDER BY id DESC LIMIT 1",
        (tipo,)).fetchone()
    conn.close()
    if row:
        return {"fecha": row["fecha"], "registros": row["registros"], "calls": row["calls_usadas"]}
    return None


# ═══ DB STATS ═══
def db_stats():
    conn = _conn()
    stats = {}
    tablas = ["team_stats", "standings", "players", "h2h", "last_fixtures",
              "predictions", "bet_tracking", "backtest_results", "backtest_jugadores", "backtest_tendencias"]
    for tabla in tablas:
        try:
            row = conn.execute(f"SELECT COUNT(*) as c FROM {tabla}").fetchone()
            stats[tabla] = row["c"]
        except Exception:
            stats[tabla] = 0
    conn.close()
    return stats


# ═══════════════════════════════════════════
# BET TRACKING — Sistema de calibración
# ═══════════════════════════════════════════

def save_bet_tracking(fixture_id, home, away, liga, fecha_partido,
                      mercado, seleccion, cuota, prob_bot, tipo_mercado,
                      es_vivo=False, usuario=""):
    if prob_bot >= 80:
        rango = "80+"
    elif prob_bot >= 70:
        rango = "70-79"
    elif prob_bot >= 60:
        rango = "60-69"
    elif prob_bot >= 50:
        rango = "50-59"
    else:
        rango = "<50"

    conn = _conn()
    conn.execute("""
        INSERT INTO bet_tracking
        (fixture_id, home, away, liga, fecha_partido, mercado, seleccion,
         cuota, prob_bot, confianza_rango, tipo_mercado, es_vivo,
         fecha_registro, usuario)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (fixture_id, home, away, liga, fecha_partido,
          mercado, seleccion, cuota, prob_bot, rango,
          tipo_mercado, 1 if es_vivo else 0, _now(), usuario))
    conn.commit()
    conn.close()


def get_pending_verifications():
    conn = _conn()
    rows = conn.execute(
        "SELECT * FROM bet_tracking WHERE resultado = 'pendiente' ORDER BY fecha_partido"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_bet_result(bet_id, resultado, gano, goles_home=-1, goles_away=-1):
    conn = _conn()
    conn.execute("""
        UPDATE bet_tracking
        SET resultado = ?, gano = ?, goles_home = ?, goles_away = ?, fecha_verificado = ?
        WHERE id = ?
    """, (resultado, 1 if gano else 0, goles_home, goles_away, _now(), bet_id))
    conn.commit()
    conn.close()


def get_calibration_stats():
    conn = _conn()
    total = conn.execute(
        "SELECT COUNT(*) as c FROM bet_tracking WHERE gano >= 0"
    ).fetchone()["c"]

    if total == 0:
        conn.close()
        return {"total": 0}

    ganadas = conn.execute(
        "SELECT COUNT(*) as c FROM bet_tracking WHERE gano = 1"
    ).fetchone()["c"]

    rangos = {}
    for rango in ["50-59", "60-69", "70-79", "80+"]:
        row = conn.execute(
            "SELECT COUNT(*) as total, SUM(CASE WHEN gano=1 THEN 1 ELSE 0 END) as wins FROM bet_tracking WHERE confianza_rango=? AND gano >= 0",
            (rango,)
        ).fetchone()
        t = row["total"] or 0
        w = row["wins"] or 0
        rangos[rango] = {"total": t, "wins": w, "pct": round(w/t*100, 1) if t > 0 else 0}

    mercados = {}
    rows = conn.execute("""
        SELECT tipo_mercado,
               COUNT(*) as total,
               SUM(CASE WHEN gano=1 THEN 1 ELSE 0 END) as wins,
               AVG(cuota) as avg_cuota,
               AVG(prob_bot) as avg_prob
        FROM bet_tracking WHERE gano >= 0
        GROUP BY tipo_mercado
        ORDER BY total DESC
    """).fetchall()

    for row in rows:
        t = row["total"]
        w = row["wins"] or 0
        avg_c = row["avg_cuota"] or 0
        pct = round(w/t*100, 1) if t > 0 else 0
        roi = round(((w * avg_c) - t) / t * 100, 1) if t > 0 else 0
        mercados[row["tipo_mercado"]] = {
            "total": t, "wins": w, "pct": pct, "roi": roi,
            "avg_cuota": round(avg_c, 2), "avg_prob": round(row["avg_prob"] or 0, 1)
        }

    prematch = conn.execute(
        "SELECT COUNT(*) as t, SUM(CASE WHEN gano=1 THEN 1 ELSE 0 END) as w FROM bet_tracking WHERE es_vivo=0 AND gano>=0"
    ).fetchone()
    envivo = conn.execute(
        "SELECT COUNT(*) as t, SUM(CASE WHEN gano=1 THEN 1 ELSE 0 END) as w FROM bet_tracking WHERE es_vivo=1 AND gano>=0"
    ).fetchone()

    conn.close()
    return {
        "total": total,
        "ganadas": ganadas,
        "perdidas": total - ganadas,
        "pct_global": round(ganadas/total*100, 1),
        "rangos": rangos,
        "mercados": mercados,
        "prematch": {"total": prematch["t"] or 0, "wins": prematch["w"] or 0},
        "envivo": {"total": envivo["t"] or 0, "wins": envivo["w"] or 0},
    }


def get_tracking_resumen():
    conn = _conn()
    total = conn.execute("SELECT COUNT(*) as c FROM bet_tracking").fetchone()["c"]
    pendientes = conn.execute("SELECT COUNT(*) as c FROM bet_tracking WHERE resultado='pendiente'").fetchone()["c"]
    verificados = conn.execute("SELECT COUNT(*) as c FROM bet_tracking WHERE gano >= 0").fetchone()["c"]
    ganadas = conn.execute("SELECT COUNT(*) as c FROM bet_tracking WHERE gano = 1").fetchone()["c"]
    conn.close()
    return {
        "total": total, "pendientes": pendientes,
        "verificados": verificados, "ganadas": ganadas
    }


def get_historial(limit=20):
    conn = _conn()
    rows = conn.execute("""
        SELECT home, away, liga, mercado, cuota, prob_bot,
               tipo_mercado, gano, resultado, fecha_registro
        FROM bet_tracking
        ORDER BY fecha_registro DESC
        LIMIT ?
    """, (limit,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ═══════════════════════════════════════════
# TENDENCIAS — Sistema de aprendizaje histórico
# ═══════════════════════════════════════════

def _normalizar_mercado(mercado: str, tipo: str = "") -> str:
    """Convierte variantes de nombre a un nombre canónico para acumular tendencias."""
    m = mercado.lower()
    # Goles
    if any(k in m for k in ["over 4.5", "mas de 4.5"]): return "Over 4.5 Goles"
    if any(k in m for k in ["under 4.5", "menos de 4.5"]): return "Under 4.5 Goles"
    if any(k in m for k in ["over 3.5", "mas de 3.5"]): return "Over 3.5 Goles"
    if any(k in m for k in ["under 3.5", "menos de 3.5"]): return "Under 3.5 Goles"
    if any(k in m for k in ["over 2.5", "mas de 2.5"]): return "Over 2.5 Goles"
    if any(k in m for k in ["under 2.5", "menos de 2.5"]): return "Under 2.5 Goles"
    if any(k in m for k in ["over 1.5", "mas de 1.5"]): return "Over 1.5 Goles"
    if any(k in m for k in ["under 1.5", "menos de 1.5"]): return "Under 1.5 Goles"
    if any(k in m for k in ["over 0.5", "mas de 0.5"]): return "Over 0.5 Goles"
    # BTTS
    if any(k in m for k in ["btts", "ambos anotan", "both teams"]):
        return "BTTS No" if "no" in m else "BTTS Sí"
    # 1X2
    if any(k in m for k in ["victoria local", "home win", "gana local"]): return "Victoria Local"
    if any(k in m for k in ["victoria visitante", "away win", "gana visitante"]): return "Victoria Visitante"
    if any(k in m for k in ["empate", "draw"]): return "Empate"
    # Doble oportunidad
    if "1x" in m: return "Doble Oportunidad 1X"
    if "x2" in m: return "Doble Oportunidad X2"
    if "12" in m and "doble" in m: return "Doble Oportunidad 12"
    # Corners
    if "corners" in m or "corner" in m:
        for linea in ["10.5", "9.5", "8.5"]:
            if linea in m: return f"Corners Over {linea}"
        return "Corners"
    # Tarjetas
    if "tarjeta" in m or "card" in m:
        for linea in ["5.5", "4.5", "3.5"]:
            if linea in m: return f"Tarjetas Over {linea}"
        return "Tarjetas"
    # Jugadores
    if "disparos" in m or "shots" in m: return "Jugador Disparos"
    # Fallback al tipo de mercado
    return tipo.replace("_", " ").title() if tipo else mercado[:40]


def _nota_tendencia(precision_pct: float, total: int) -> str:
    """Genera la nota automática según la precisión histórica."""
    if total < 5:
        return f"⏳ POCOS DATOS ({total} verificados)"
    if precision_pct >= 68:
        return f"✅ CONFIABLE ({precision_pct:.0f}% | {total} partidos)"
    elif precision_pct >= 58:
        return f"🟡 ACEPTABLE ({precision_pct:.0f}% | {total} partidos)"
    elif precision_pct >= 48:
        return f"⚠️ NEUTRAL ({precision_pct:.0f}% | {total} partidos)"
    else:
        return f"🔴 EVITAR ({precision_pct:.0f}% | {total} partidos)"


def actualizar_tendencia(liga: str, mercado: str, gano: bool, tipo: str = ""):
    """Registra un resultado verificado en backtest_tendencias.
    Se llama automáticamente desde tracking.py al verificar resultados.
    """
    mercado_clave = _normalizar_mercado(mercado, tipo)
    conn = _conn()
    # Upsert: si existe, sumar; si no, crear
    existing = conn.execute(
        "SELECT id, total, aciertos FROM backtest_tendencias WHERE liga=? AND mercado=?",
        (liga, mercado_clave)
    ).fetchone()

    if existing:
        nuevo_total = existing["total"] + 1
        nuevos_aciertos = existing["aciertos"] + (1 if gano else 0)
        precision = round(nuevos_aciertos / nuevo_total * 100, 1)
        nota = _nota_tendencia(precision, nuevo_total)
        conn.execute("""
            UPDATE backtest_tendencias
            SET total=?, aciertos=?, precision_pct=?, nota=?, fecha_actualizado=?
            WHERE liga=? AND mercado=?
        """, (nuevo_total, nuevos_aciertos, precision, nota, _now(), liga, mercado_clave))
    else:
        aciertos = 1 if gano else 0
        precision = 100.0 if gano else 0.0
        nota = _nota_tendencia(precision, 1)
        conn.execute("""
            INSERT INTO backtest_tendencias (liga, mercado, total, aciertos, precision_pct, nota, fecha_actualizado)
            VALUES (?,?,?,?,?,?,?)
        """, (liga, mercado_clave, 1, aciertos, precision, nota, _now()))

    conn.commit()
    conn.close()


def recalibrar_desde_historico():
    """Procesa TODOS los bet_tracking ya verificados y reconstruye backtest_tendencias desde cero.
    útil para calibrar con datos históricos existentes.
    Retorna el número de registros procesados.
    """
    conn = _conn()
    # Limpiar tendencias actuales para reconstruir desde cero
    conn.execute("DELETE FROM backtest_tendencias")
    conn.commit()

    # Leer todos los bets verificados
    rows = conn.execute("""
        SELECT liga, mercado, tipo_mercado, gano
        FROM bet_tracking
        WHERE gano >= 0
        ORDER BY fecha_partido ASC
    """).fetchall()
    conn.close()

    procesados = 0
    for row in rows:
        actualizar_tendencia(
            liga=row["liga"] or "Desconocida",
            mercado=row["mercado"] or "",
            gano=bool(row["gano"]),
            tipo=row["tipo_mercado"] or ""
        )
        procesados += 1

    return procesados


def get_tendencias_reporte(liga: str = None, min_total: int = 3) -> str:
    """Devuelve las tendencias formateadas para Telegram.
    Si liga=None devuelve todas las ligas.
    """
    conn = _conn()
    if liga:
        rows = conn.execute("""
            SELECT liga, mercado, total, aciertos, precision_pct, nota
            FROM backtest_tendencias
            WHERE liga LIKE ? AND total >= ?
            ORDER BY precision_pct DESC
        """, (f"%{liga}%", min_total)).fetchall()
    else:
        rows = conn.execute("""
            SELECT liga, mercado, total, aciertos, precision_pct, nota
            FROM backtest_tendencias
            WHERE total >= ?
            ORDER BY liga ASC, precision_pct DESC
        """, (min_total,)).fetchall()
    conn.close()

    if not rows:
        return ("⌛ Sin datos suficientes todavía.\n"
                "Usa /verificar para registrar resultados y el sistema aprenderá automáticamente.")

    # Agrupar por liga
    ligas: dict = {}
    for r in rows:
        l = r["liga"]
        if l not in ligas:
            ligas[l] = []
        ligas[l].append(r)

    texto = "📈 TENDENCIAS HISTÓRICAS\n▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n\n"
    for nombre_liga, mercados in ligas.items():
        texto += f"🏆 {nombre_liga}\n"
        for m in mercados:
            roi_emoji = "🟢" if m["precision_pct"] >= 58 else "🟡" if m["precision_pct"] >= 48 else "🔴"
            texto += f"  {roi_emoji} {m['mercado']}: {m['precision_pct']:.0f}% ({m['aciertos']}/{m['total']})\n"
        texto += "\n"

    texto += "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n"
    texto += "💡 Verde ≥58% | Amarillo 48-57% | Rojo <48%"
    return texto


# Crear tablas al importar
init_db()

# ═══ GUARDAR JUGADORES (NUEVO) ═══
def save_backtest_player(match_id, liga, home, away, equipo, es_local, 
                         jugador, posicion, minutos, disparos, arco, tarjetas, rating):
    conn = _conn()
    conn.execute("""
        INSERT INTO backtest_jugadores 
        (match_id, liga, home, away, equipo, es_local, jugador, posicion, 
         minutos, disparos_total, disparos_arco, tarjetas_amarillas, rating, fecha_carga)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (match_id, liga, home, away, equipo, es_local, 
          jugador, posicion, minutos, disparos, arco, tarjetas, rating, datetime.now().isoformat()))
    conn.commit()
    conn.close()
