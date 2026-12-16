"""Nube: consolida eventos sin duplicar y publica modelos."""
import json
import os
import sqlite3
import ssl
import threading
import time
from http.server import ThreadingHTTPServer

from modelos import ManejadorModelos, publicar


class AlmacenNube:
    """Sin restricción UNIQUE a propósito: así la métrica M6 detecta si la deduplicación falla."""

    def __init__(self, ruta):
        self._candado = threading.Lock()
        self._db = sqlite3.connect(ruta, check_same_thread=False)
        self._db.execute("CREATE TABLE IF NOT EXISTS eventos(event_id TEXT, device_id TEXT, generado REAL, recibido REAL)")
        self._db.execute("CREATE TABLE IF NOT EXISTS repetidos(event_id TEXT, recibido REAL)")
        self._db.execute("CREATE INDEX IF NOT EXISTS i_evento ON eventos(event_id)")
        self._db.commit()

    def registrar_lote(self, eventos):
        aceptados = []
        ahora = time.time()
        with self._candado, self._db:
            for e in eventos:
                existe = self._db.execute("SELECT 1 FROM eventos WHERE event_id=?", (e["event_id"],)).fetchone()
                if existe:
                    self._db.execute("INSERT INTO repetidos VALUES(?,?)", (e["event_id"], ahora))
                else:
                    self._db.execute(
                        "INSERT INTO eventos VALUES(?,?,?,?)",
                        (e["event_id"], e["device_id"], e["timestamp"], ahora),
                    )
                aceptados.append(e["event_id"])
        return aceptados  # repetidos también se confirman: ya están a salvo

    def total(self):
        with self._candado:
            return self._db.execute("SELECT COUNT(DISTINCT event_id) FROM eventos").fetchone()[0]

    def duplicados(self):
        with self._candado:
            return self._db.execute(
                "SELECT COUNT(*) FROM (SELECT event_id FROM eventos GROUP BY event_id HAVING COUNT(*)>1)"
            ).fetchone()[0]

    def cerrar(self):
        with self._candado:
            self._db.close()


def crear_servidor(puerto, directorio_modelos, almacen, certificado=None, clave=None):
    class Manejador(ManejadorModelos):
        directorio = directorio_modelos

        def do_POST(self):
            if self.path != "/eventos":
                self.send_error(404)
                return
            largo = int(self.headers.get("Content-Length", 0))
            lote = json.loads(self.rfile.read(largo))
            respuesta = json.dumps({"confirmados": almacen.registrar_lote(lote)}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(respuesta)))
            self.end_headers()
            self.wfile.write(respuesta)

    if certificado:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(certificado, clave)
        return ServidorTLS(("0.0.0.0", puerto), Manejador, ctx), Manejador
    return ThreadingHTTPServer(("0.0.0.0", puerto), Manejador), Manejador


ESPERA_CONEXION_S = 60  # sin progreso en una conexión durante este tiempo, se cierra


class ServidorTLS(ThreadingHTTPServer):
    """HTTPS con el saludo TLS en el hilo de cada conexión y con límite de tiempo.

    Antes (versión 7a43dbc) se envolvía el socket que escucha, y el saludo ocurría dentro de accept(), en el
    hilo principal y sin límite: un corte de red a mitad de un saludo dejaba a la Nube sin aceptar conexiones
    el resto de la corrida. Corregido el 30/11/2026.
    """

    def __init__(self, direccion, manejador, ctx):
        self.ctx = ctx
        super().__init__(direccion, manejador)

    def finish_request(self, request, client_address):  # corre en el hilo de la conexión
        request.settimeout(ESPERA_CONEXION_S)
        try:
            conexion = self.ctx.wrap_socket(request, server_side=True)
        except OSError:  # incluye ssl.SSLError y el tiempo agotado: se descarta solo esta conexión
            return
        try:
            self.RequestHandlerClass(conexion, client_address, self)
        finally:
            conexion.close()


def principal():
    datos = os.environ.get("DATOS", "/datos")
    directorio = os.path.join(datos, "nube_modelos")
    os.makedirs(directorio, exist_ok=True)
    almacen = AlmacenNube(os.path.join(datos, "nube.db"))
    servidor, _ = crear_servidor(
        8443, directorio, almacen, os.environ.get("TLS_CERT"), os.environ.get("TLS_KEY")
    )
    servidor.serve_forever()


def publicar_desde_consola():
    """Uso: python nube.py publicar <archivo> <version> [ram_minima_mb]"""
    import sys

    datos = os.environ.get("DATOS", "/datos")
    ram = int(sys.argv[4]) if len(sys.argv) > 4 else 0
    print(json.dumps(publicar(os.path.join(datos, "nube_modelos"), sys.argv[2], int(sys.argv[3]), ram)))


if __name__ == "__main__":
    import sys

    publicar_desde_consola() if len(sys.argv) > 1 and sys.argv[1] == "publicar" else principal()
