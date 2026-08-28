# -*- coding: utf-8 -*-
"""
db.py
=====
Camada de persistência (SQLite) do Sistema de Gestão de Frota.

Usa sqlite3 puro (sem ORM) para manter o projeto leve e fácil de auditar.
Todas as funções recebem/retornam tipos nativos do Python (dict/list) para
que o restante da aplicação (Streamlit) não precise conhecer detalhes de
SQL.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

DB_PATH = Path(__file__).parent / "fleet.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS veiculos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    numero_ordem TEXT UNIQUE NOT NULL,
    tipo_chassi_raw TEXT,
    tipo_chassi_key TEXT,
    tipo_chassi_label TEXT,
    ano_chassis INTEGER,
    local TEXT,
    km_atual REAL,
    data_leitura_km TEXT,
    proxima_meta_km REAL,
    desativado_manual INTEGER NOT NULL DEFAULT 0,
    criado_em TEXT NOT NULL,
    atualizado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS criterios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tipo_chassi_key TEXT UNIQUE NOT NULL,
    tipo_chassi_label TEXT NOT NULL,
    plano_km REAL NOT NULL,
    tempo_ativo_meses INTEGER NOT NULL,
    km_limite_desativacao REAL,
    criado_em TEXT NOT NULL,
    atualizado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS revisoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    veiculo_id INTEGER NOT NULL REFERENCES veiculos(id) ON DELETE CASCADE,
    meta_km REAL,
    km_no_momento REAL,
    responsavel TEXT NOT NULL,
    numero_nf TEXT NOT NULL,
    data_revisao TEXT NOT NULL,
    criado_em TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_veiculos_chassi_key ON veiculos(tipo_chassi_key);
CREATE INDEX IF NOT EXISTS idx_revisoes_veiculo ON revisoes(veiculo_id);
"""


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(SCHEMA)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# VEÍCULOS
# ---------------------------------------------------------------------------

def upsert_veiculo(
    *,
    numero_ordem: str,
    tipo_chassi_raw: str,
    tipo_chassi_key: str,
    tipo_chassi_label: str,
    ano_chassis: Optional[int],
    local: str,
    km_atual: Optional[float] = None,
    data_leitura_km: Optional[str] = None,
) -> int:
    """Insere um veículo novo, ou atualiza os campos vindos do CSV
    (cadastro/km) de um veículo já existente, preservando campos de
    controle do próprio sistema (proxima_meta_km, desativado_manual)."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, proxima_meta_km FROM veiculos WHERE numero_ordem = ?",
            (numero_ordem,),
        ).fetchone()
        now = _now()
        if row:
            fields = ["tipo_chassi_raw = ?", "tipo_chassi_key = ?", "tipo_chassi_label = ?",
                      "ano_chassis = ?", "local = ?", "atualizado_em = ?"]
            params: list[Any] = [tipo_chassi_raw, tipo_chassi_key, tipo_chassi_label, ano_chassis, local, now]
            if km_atual is not None:
                fields.append("km_atual = ?")
                params.append(km_atual)
                fields.append("data_leitura_km = ?")
                params.append(data_leitura_km)
            params.append(numero_ordem)
            conn.execute(f"UPDATE veiculos SET {', '.join(fields)} WHERE numero_ordem = ?", params)
            return row["id"]
        else:
            cur = conn.execute(
                """INSERT INTO veiculos
                   (numero_ordem, tipo_chassi_raw, tipo_chassi_key, tipo_chassi_label,
                    ano_chassis, local, km_atual, data_leitura_km, proxima_meta_km,
                    desativado_manual, criado_em, atualizado_em)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, ?, ?)""",
                (numero_ordem, tipo_chassi_raw, tipo_chassi_key, tipo_chassi_label,
                 ano_chassis, local, km_atual, data_leitura_km, now, now),
            )
            return cur.lastrowid


def list_veiculos(local: Optional[str] = None) -> list[dict]:
    with get_conn() as conn:
        if local and local != "Todos":
            rows = conn.execute(
                "SELECT * FROM veiculos WHERE local = ? ORDER BY numero_ordem", (local,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM veiculos ORDER BY numero_ordem").fetchall()
        return [dict(r) for r in rows]


def get_veiculo(veiculo_id: int) -> Optional[dict]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM veiculos WHERE id = ?", (veiculo_id,)).fetchone()
        return dict(row) if row else None


def list_locais() -> list[str]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT local FROM veiculos WHERE local IS NOT NULL AND local != '' ORDER BY local"
        ).fetchall()
        return [r["local"] for r in rows]


def set_desativado_manual(veiculo_id: int, desativado: bool) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE veiculos SET desativado_manual = ?, atualizado_em = ? WHERE id = ?",
            (1 if desativado else 0, _now(), veiculo_id),
        )


def set_proxima_meta(veiculo_id: int, meta_km: float) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE veiculos SET proxima_meta_km = ?, atualizado_em = ? WHERE id = ?",
            (meta_km, _now(), veiculo_id),
        )


# ---------------------------------------------------------------------------
# CRITÉRIOS
# ---------------------------------------------------------------------------

def upsert_criterio(
    *,
    tipo_chassi_key: str,
    tipo_chassi_label: str,
    plano_km: float,
    tempo_ativo_meses: int,
    km_limite_desativacao: Optional[float] = None,
) -> int:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id FROM criterios WHERE tipo_chassi_key = ?", (tipo_chassi_key,)
        ).fetchone()
        now = _now()
        if row:
            conn.execute(
                """UPDATE criterios SET tipo_chassi_label = ?, plano_km = ?,
                   tempo_ativo_meses = ?, km_limite_desativacao = ?, atualizado_em = ?
                   WHERE tipo_chassi_key = ?""",
                (tipo_chassi_label, plano_km, tempo_ativo_meses, km_limite_desativacao, now, tipo_chassi_key),
            )
            return row["id"]
        cur = conn.execute(
            """INSERT INTO criterios
               (tipo_chassi_key, tipo_chassi_label, plano_km, tempo_ativo_meses,
                km_limite_desativacao, criado_em, atualizado_em)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (tipo_chassi_key, tipo_chassi_label, plano_km, tempo_ativo_meses, km_limite_desativacao, now, now),
        )
        return cur.lastrowid


def list_criterios() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM criterios ORDER BY tipo_chassi_label").fetchall()
        return [dict(r) for r in rows]


def get_criterio_by_key(tipo_chassi_key: str) -> Optional[dict]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM criterios WHERE tipo_chassi_key = ?", (tipo_chassi_key,)
        ).fetchone()
        return dict(row) if row else None


def delete_criterio(criterio_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM criterios WHERE id = ?", (criterio_id,))


# ---------------------------------------------------------------------------
# REVISÕES
# ---------------------------------------------------------------------------

def registrar_revisao(
    *,
    veiculo_id: int,
    meta_km: Optional[float],
    km_no_momento: Optional[float],
    responsavel: str,
    numero_nf: str,
    data_revisao: str,
) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO revisoes
               (veiculo_id, meta_km, km_no_momento, responsavel, numero_nf, data_revisao, criado_em)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (veiculo_id, meta_km, km_no_momento, responsavel, numero_nf, data_revisao, _now()),
        )
        return cur.lastrowid


def list_revisoes(veiculo_id: Optional[int] = None) -> list[dict]:
    with get_conn() as conn:
        if veiculo_id is not None:
            rows = conn.execute(
                """SELECT r.*, v.numero_ordem, v.tipo_chassi_label
                   FROM revisoes r JOIN veiculos v ON v.id = r.veiculo_id
                   WHERE r.veiculo_id = ? ORDER BY r.data_revisao DESC""",
                (veiculo_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT r.*, v.numero_ordem, v.tipo_chassi_label
                   FROM revisoes r JOIN veiculos v ON v.id = r.veiculo_id
                   ORDER BY r.data_revisao DESC"""
            ).fetchall()
        return [dict(r) for r in rows]


def contar_revisoes(veiculo_id: int) -> int:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM revisoes WHERE veiculo_id = ?", (veiculo_id,)
        ).fetchone()
        return row["n"] if row else 0
