"""Cola local persistente con los estados de sincronización del artículo (Tabla 6)."""
import json
import os
import random
import sqlite3
import threading
import time

PENDIENTE_LOCAL = "PENDIENTE_LOCAL"
SINCRONIZADO_EDGE = "SINCRONIZADO_EDGE"
PENDIENTE_NUBE = "PENDIENTE_NUBE"
SINCRONIZADO_NUBE = "SINCRONIZADO_NUBE"
ERROR_REINTENTABLE = "ERROR_REINTENTABLE"

_POR_ENVIAR = (PENDIENTE_LOCAL, PENDIENTE_NUBE, ERROR_REINTENTABLE)


def crear_evento(device_id, secuencia, payload, prioridad=1):
    """Prioridad: 0 alta, 1 normal, 2 baja."""
    return {
        "event_id": f"{device_id}-{secuencia:08d}",
        "device_id": device_id,
        "timestamp": time.time(),
        "version": 1,
        "prioridad": prioridad,
        "payload": payload,
    }


def tope_reintento_desde_entorno(defecto=60.0):
    """Tope de la espera entre reintentos (s). TOPE_REINTENTO_S permite cambiarlo en la campaña de sensibilidad."""
    valor = float(os.environ.get("TOPE_REINTENTO_S", defecto))
    if valor <= 0:
        raise ValueError("TOPE_REINTENTO_S debe ser positivo")
    return valor


class Cola:
    def __init__(self, ruta, espera_base=1.0, espera_max=60.0):
        self.espera_base = espera_base
        self.espera_max = espera_max
        self._candado = threading.Lock()
        self._db = sqlite3.connect(ruta, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute(
            """CREATE TABLE IF NOT EXISTS eventos(
                event_id TEXT PRIMARY KEY, datos TEXT NOT NULL, prioridad INTEGER NOT NULL,
                sync_status TEXT NOT NULL, intentos INTEGER NOT NULL DEFAULT 0,
                proximo_intento REAL NOT NULL DEFAULT 0)"""
        )
        self._db.commit()

    def agregar(self, evento, estado=PENDIENTE_LOCAL):
        """Guarda antes de transmitir. Devuelve False si el event_id ya existía."""
        with self._candado, self._db:
            cur = self._db.execute(
                "INSERT OR IGNORE INTO eventos(event_id, datos, prioridad, sync_status) VALUES(?,?,?,?)",
                (evento["event_id"], json.dumps(evento), evento.get("prioridad", 1), estado),
            )
            return cur.rowcount == 1

    def pendientes(self, limite=100, ahora=None):
        ahora = time.time() if ahora is None else ahora
        marcas = ",".join("?" * len(_POR_ENVIAR))
        with self._candado:
            filas = self._db.execute(
                f"""SELECT datos FROM eventos WHERE sync_status IN ({marcas}) AND proximo_intento <= ?
                    ORDER BY prioridad, rowid LIMIT ?""",
                (*_POR_ENVIAR, ahora, limite),
            ).fetchall()
        return [json.loads(f[0]) for f in filas]

    def marcar(self, event_ids, estado):
        """Un evento ya confirmado por la Nube no retrocede por una confirmación tardía del Borde."""
        with self._candado, self._db:
            self._db.executemany(
                "UPDATE eventos SET sync_status=? WHERE event_id=? AND sync_status<>?",
                [(estado, e, SINCRONIZADO_NUBE) for e in event_ids],
            )

    def todos(self):
        with self._candado:
            return [json.loads(f[0]) for f in self._db.execute("SELECT datos FROM eventos").fetchall()]

    def programar_reintento(self, event_ids, ahora=None, error=False):
        """Espera progresiva con variación aleatoria para no saturar un enlace inestable."""
        ahora = time.time() if ahora is None else ahora
        with self._candado, self._db:
            for event_id in event_ids:
                fila = self._db.execute(
                    "SELECT intentos, sync_status FROM eventos WHERE event_id=?", (event_id,)
                ).fetchone()
                if fila is None or fila[1] in (SINCRONIZADO_EDGE, SINCRONIZADO_NUBE):
                    continue
                espera = min(self.espera_base * 2 ** fila[0], self.espera_max)
                espera *= random.uniform(0.8, 1.2)
                estado = ERROR_REINTENTABLE if error else fila[1]
                self._db.execute(
                    "UPDATE eventos SET intentos=?, proximo_intento=?, sync_status=? WHERE event_id=?",
                    (fila[0] + 1, ahora + espera, estado, event_id),
                )

    def contar(self, estado=None):
        with self._candado:
            if estado is None:
                return self._db.execute("SELECT COUNT(*) FROM eventos").fetchone()[0]
            return self._db.execute(
                "SELECT COUNT(*) FROM eventos WHERE sync_status=?", (estado,)
            ).fetchone()[0]

    def cerrar(self):
        with self._candado:
            self._db.close()
