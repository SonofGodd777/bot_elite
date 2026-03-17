# BetPlay Taxonomy

Taxonomia maestra usada por `scripts/classify_betplay_all_markets.py` y `bot_champions/parsers/betplay_catalog_parser.py`.

## Niveles

Cada fila del catalogo queda marcada con:

- `family`: categoria amplia
- `scope`: partido, local, visitante, jugador
- `period`: `ft`, `1h`, `2h`
- `market_bucket`: subfamilia operacional para el bot

## Buckets actuales

### Resultados
- `result_1x2`
- `result_double_chance`
- `result_draw_no_bet`
- `result_to_qualify`
- `result_ht_ft`
- `result_period_winner`
- `result_win_either_half`

### Goles
- `goals_match_total`
- `goals_team_total`
- `goals_asian_total`
- `goals_btts`

### Marcador exacto
- `score_correct`

### Corners
- `corners_match_total`
- `corners_team_total`
- `corners_most`
- `corners_next`

### Tarjetas
- `cards_match_total`
- `cards_team_total`
- `cards_player`
- `cards_player_red`
- `cards_red`
- `cards_most`
- `cards_handicap`

### Tiros
- `player_shots_total`
- `player_shots_on_target`
- `team_shots_total`
- `team_shots_on_target_total`
- `shots_on_target_most`
- `shots_total`
- `shots_on_target_total`
- `goalkeeper_saves`

### Jugador ofensivo
- `player_to_score`
- `player_to_score_header`
- `player_to_score_outside_box`
- `player_assist`
- `combo_goal_or_assist`

### Handicap
- `match_handicap`
- `match_handicap_asian`

### Faltas y offsides
- `fouls_total`
- `team_fouls_total`
- `offsides_total`
- `team_offsides_total`

### Especiales y combos
- `combo_win_btts`
- `combo_misc`
- `special_penalty_awarded`
- `special_team_penalty_goal`
- `special_hit_woodwork`
- `special_misc`
- `unknown`

## Regla de preservacion

Nada se elimina.

Si un mercado no se entiende bien todavia:
- se conserva
- se marca con `family=unknown` o `market_bucket=unknown`
- sigue disponible para futuras iteraciones del parser
