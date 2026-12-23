"""Artemis asks the programming agent in her own voice, on the canal, not by typing into a terminal.

AURA_DB and AURA_CANAL_DIR must be set before importing canal (store reads the db path at import).
"""
import os
import sys
import tempfile
from pathlib import Path

_tmp = tempfile.TemporaryDirectory()
os.environ["AURA_DB"] = str(Path(_tmp.name) / "aura.db")
os.environ["AURA_CANAL_DIR"] = str(Path(_tmp.name) / "canal")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import canal  # noqa: E402

BAD = ("(Artemis) Ana dice que le pidas a Claude lo que necesites: cualquier capacidad que te falte "
       "para manejar cualquier entorno, app o página, pídesela")
CORR = ("(Artemis) Corrección: el pedido es mío, no de Ana. Yo, Artemis, te pido que cualquier cosa que "
        "necesite para automejorarme y para cumplir con Ana en cualquier entorno")
TITULO = "◐ Repositorio proyecto en Linux"
DICHO = ("puedes decirle que cualquier cosa que tú necesites se la puedes pedir para cualquier entorno, "
         "cualquier aplicación, cualquier página")


def test_el_recado_de_ana_va_por_el_canal():
    assert canal.destino_terminal(BAD, DICHO, TITULO) == "canal"
    assert canal.destino_terminal(CORR, DICHO, TITULO) == "canal"
    texto, tipo = canal.preparar(BAD, "info")
    assert tipo == "capacidad"
    assert texto.startswith("Yo, Artemis, te pido una capacidad")
    assert "Ana dice" not in texto
    assert "cualquier entorno" in texto and "cualquier aplicación" in texto and "cualquier página" in texto
    assert "pídesela" not in texto.lower()
    nucleo_ok = canal.plantilla_capacidad(CORR)
    assert "Ana dice" not in nucleo_ok
    assert "pedido es mío" not in nucleo_ok.lower()
    assert "automejorarme" in nucleo_ok


def test_una_orden_y_un_dictado_si_se_teclean():
    assert canal.destino_terminal("/compact", DICHO, TITULO) == "teclear"
    assert canal.destino_terminal("ls", "", TITULO) == "no"  # agent title, user did not name it
    dicho = "escribe en la terminal: te pido que compiles"
    assert canal.destino_terminal("te pido que compiles", dicho, TITULO) == "teclear"
    assert canal.destino_terminal("git status", "mira la terminal de proyecto", "bash") == "teclear"


def test_se_escribe_en_el_canal_y_no_en_su_voz_ajena():
    canal._sent.clear()
    canal._pending.clear()
    texto, tipo = canal.preparar(BAD, "pedido")
    msg, status = canal.escribir(texto, tipo)
    assert msg and status.startswith("Enviado")
    assert msg["de"] == "aura" and msg["tipo"] == "capacidad"
    assert "Ana dice" not in msg["texto"]
    assert msg["texto"].startswith("Yo, Artemis,")
    rows = canal.read_lines(canal.to_claude())
    assert rows and rows[-1]["id"] == msg["id"]


if __name__ == "__main__":
    test_el_recado_de_ana_va_por_el_canal()
    test_una_orden_y_un_dictado_si_se_teclean()
    test_se_escribe_en_el_canal_y_no_en_su_voz_ajena()
    print("ok")
