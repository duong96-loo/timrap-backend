from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from app.config import settings


def normalize_city(city: str) -> str:
    raw = (city or "HCMC").strip().upper()
    if raw in ("HN", "HANOI", "HA NOI", "HÀ NỘI"):
        return "HN"
    if raw in ("HCMC", "HCM", "HO CHI MINH", "HỒ CHÍ MINH", "TP.HCM", "TPHCM", "SG", "SAIGON"):
        return "HCMC"
    if raw in ("DN", "DANANG", "DA NANG", "ĐÀ NẴNG"):
        return "DN"
    return raw


def _connect() -> sqlite3.Connection:
    db_path = Path(settings.database_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS movies (
                id TEXT PRIMARY KEY,
                cities_json TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS cinemas (
                id TEXT PRIMARY KEY,
                city TEXT NOT NULL,
                chain TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS showtimes (
                id TEXT PRIMARY KEY,
                city TEXT NOT NULL,
                date_id TEXT NOT NULL,
                movie_id TEXT NOT NULL,
                cinema_id TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS seat_cache (
                showtime_id TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                cached_at_epoch REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sync_state (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_showtimes_city_date
                ON showtimes (city, date_id);
            """
        )


def upsert_cinemas(cinemas: list[dict[str, Any]], updated_at: str) -> None:
    with _connect() as conn:
        for item in cinemas:
            conn.execute(
                """
                INSERT INTO cinemas (id, city, chain, payload_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    city=excluded.city,
                    chain=excluded.chain,
                    payload_json=excluded.payload_json,
                    updated_at=excluded.updated_at
                """,
                (
                    item["id"],
                    item["city"],
                    item["chain"],
                    json.dumps(item, ensure_ascii=False),
                    updated_at,
                ),
            )


def upsert_movies(movies_with_cities: list[tuple[dict[str, Any], list[str]]], updated_at: str) -> None:
    with _connect() as conn:
        for movie, cities in movies_with_cities:
            existing = conn.execute(
                "SELECT cities_json, payload_json FROM movies WHERE id = ?",
                (movie["id"],),
            ).fetchone()
            merged_cities = set(cities)
            merged_movie = dict(movie)
            if existing:
                merged_cities.update(json.loads(existing["cities_json"]))
                old_movie = json.loads(existing["payload_json"])
                if old_movie.get("status") == "NOW_SHOWING" and merged_movie.get("status") == "COMING_SOON":
                    merged_movie["status"] = "NOW_SHOWING"
            conn.execute(
                """
                INSERT INTO movies (id, cities_json, payload_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    cities_json=excluded.cities_json,
                    payload_json=excluded.payload_json,
                    updated_at=excluded.updated_at
                """,
                (
                    merged_movie["id"],
                    json.dumps(sorted(merged_cities)),
                    json.dumps(merged_movie, ensure_ascii=False),
                    updated_at,
                ),
            )


def replace_showtimes_for_source(source_prefix: str, showtimes: list[dict[str, Any]], updated_at: str) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM showtimes WHERE id LIKE ?", (f"{source_prefix}%",))
        for item in showtimes:
            conn.execute(
                """
                INSERT INTO showtimes (id, city, date_id, movie_id, cinema_id, payload_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    city=excluded.city,
                    date_id=excluded.date_id,
                    movie_id=excluded.movie_id,
                    cinema_id=excluded.cinema_id,
                    payload_json=excluded.payload_json,
                    updated_at=excluded.updated_at
                """,
                (
                    item["id"],
                    item["city"],
                    item["dateId"],
                    item["movieId"],
                    item["cinemaId"],
                    json.dumps(item, ensure_ascii=False),
                    updated_at,
                ),
            )


def query_movies(city: str) -> list[dict[str, Any]]:
    normalized = normalize_city(city)
    with _connect() as conn:
        rows = conn.execute("SELECT cities_json, payload_json FROM movies ORDER BY id").fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        cities = json.loads(row["cities_json"])
        if normalized == "ALL" or normalized in cities:
            result.append(json.loads(row["payload_json"]))
    return result


def query_cinemas(city: str) -> list[dict[str, Any]]:
    normalized = normalize_city(city)
    with _connect() as conn:
        if normalized == "ALL":
            rows = conn.execute("SELECT payload_json FROM cinemas ORDER BY chain, id").fetchall()
        else:
            rows = conn.execute(
                "SELECT payload_json FROM cinemas WHERE city = ? ORDER BY chain, id",
                (normalized,),
            ).fetchall()
    return [json.loads(row["payload_json"]) for row in rows]


def query_showtimes(
    city: str,
    date_id: str | None = None,
    movie_id: str | None = None,
    cinema_id: str | None = None,
) -> list[dict[str, Any]]:
    normalized = normalize_city(city)
    clauses: list[str] = []
    params: list[Any] = []
    if normalized != "ALL":
        clauses.append("city = ?")
        params.append(normalized)
    if date_id:
        clauses.append("date_id = ?")
        params.append(date_id)
    if movie_id:
        clauses.append("movie_id = ?")
        params.append(movie_id)
    if cinema_id:
        clauses.append("cinema_id = ?")
        params.append(cinema_id)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT payload_json FROM showtimes {where_sql} ORDER BY date_id, id",
            params,
        ).fetchall()
    return [json.loads(row["payload_json"]) for row in rows]


def get_showtime_by_id(showtime_id: str) -> dict[str, Any] | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT payload_json FROM showtimes WHERE id = ?",
            (showtime_id,),
        ).fetchone()
    return json.loads(row["payload_json"]) if row else None


def get_cached_seat_map(showtime_id: str, now_epoch: float, ttl_seconds: int) -> dict[str, Any] | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT payload_json, cached_at_epoch FROM seat_cache WHERE showtime_id = ?",
            (showtime_id,),
        ).fetchone()
    if not row:
        return None
    if now_epoch - float(row["cached_at_epoch"]) > ttl_seconds:
        return None
    return json.loads(row["payload_json"])


def save_cached_seat_map(showtime_id: str, payload: dict[str, Any], now_epoch: float) -> None:
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO seat_cache (showtime_id, payload_json, cached_at_epoch)
            VALUES (?, ?, ?)
            ON CONFLICT(showtime_id) DO UPDATE SET
                payload_json=excluded.payload_json,
                cached_at_epoch=excluded.cached_at_epoch
            """,
            (showtime_id, json.dumps(payload, ensure_ascii=False), now_epoch),
        )


def set_sync_state(key: str, value: dict[str, Any], updated_at: str) -> None:
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO sync_state (key, value_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value_json=excluded.value_json,
                updated_at=excluded.updated_at
            """,
            (key, json.dumps(value, ensure_ascii=False), updated_at),
        )


def get_sync_state(key: str) -> dict[str, Any] | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT value_json, updated_at FROM sync_state WHERE key = ?",
            (key,),
        ).fetchone()
    if not row:
        return None
    data = json.loads(row["value_json"])
    data["updatedAt"] = row["updated_at"]
    return data
