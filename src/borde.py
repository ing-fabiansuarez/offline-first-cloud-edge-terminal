"""Borde: conserva eventos, los envía en lotes a la Nube y sirve modelos, grafo e historial en la red local."""
import json
import os
import threading
import time
from http.server import ThreadingHTTPServer

from colas import PENDIENTE_NUBE, SINCRONIZADO_NUBE, Cola, tope_reintento_desde_entorno
from modelos import AlmacenModelos, ManejadorModelos, ModeloRechazado, publicar
from red import BusMqtt, ErrorRed, Registro, get_json, post_json


def crear_servidor_lan(puerto, directorio_servir, cola, anfitrion="0.0.0.0"):
    class Manejador(ManejadorModelos):
        directorio = directorio_servir

        def do_GET(self):
            partes = self.path.strip("/").split("/")
            if len(partes) != 3 or partes[0] != "estudiantes" or partes[2] != "eventos":
                super().do_GET()
                return
            eventos = [
                e for e in cola.todos()
                if isinstance(e.get("payload"), dict) and e["payload"].get("estudiante") == partes[1]
            ]
            cuerpo = json.dumps(eventos).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

    return ThreadingHTTPServer((anfitrion, puerto), Manejador), Manejador


class Borde:
    def __init__(self, bus, cola, url_nube, almacen, dir_servir, registro=None, tam_lote=200):
        self.bus = bus
        self.cola = cola
        self.url_nube = url_nube
        self.almacen = almacen
        self.dir_servir = dir_servir
        self.registro = registro
        self.tam_lote = tam_lote
        bus.suscribir("terminal/+/eventos", self._recibir)

    def _anotar(self, tipo, detalle=""):
        if self.registro:
            self.registro.anotar(tipo, detalle)

    def _recibir(self, tema, lote):
        """Guarda primero y confirma después. Un reenvío se confirma sin crear otro registro."""
        terminal = tema.split("/")[1]
        for evento in lote:
            self.cola.agregar(evento, PENDIENTE_NUBE)
        try:
            self.bus.publicar(f"terminal/{terminal}/ack", [e["event_id"] for e in lote])
        except ErrorRed:
            pass  # sin confirmación el Terminal reintenta, y el reenvío no crea duplicados

    def enviar_lotes(self):
        lote = self.cola.pendientes(self.tam_lote)
        if not lote:
            return 0
        ids = [e["event_id"] for e in lote]
        try:
            respuesta = post_json(self.url_nube + "/eventos", lote)
        except ErrorRed:
            self.cola.programar_reintento(ids, error=True)
            return 0
        self.cola.marcar(respuesta["confirmados"], SINCRONIZADO_NUBE)
        return len(respuesta["confirmados"])

    def actualizar_modelo(self):
        """Una sola descarga remota; luego los Terminales obtienen el modelo por la red local."""
        try:
            manifiesto = get_json(self.url_nube + "/modelos/manifiesto")
            if manifiesto["version"] == self.almacen.estado["activa"]:
                return False
            self.almacen.actualizar(self.url_nube, manifiesto)
        except ErrorRed:
            return False
        except ModeloRechazado as e:
            self._anotar("modelo_rechazado", str(e))
            return False
        version = manifiesto["version"]
        publicar(self.dir_servir, self.almacen.ruta_version(version), version, manifiesto["ram_minima_mb"])
        self._anotar("modelo_en_borde", version)
        return True

    def actualizar_grafo(self):
        """Mantiene en el Borde una copia del grafo para servirla sin depender de Internet."""
        try:
            grafo = get_json(self.url_nube + "/contenido/grafo")
        except ErrorRed:
            return False
        temporal = os.path.join(self.dir_servir, "grafo.tmp")
        with open(temporal, "w", encoding="utf-8") as f:
            json.dump(grafo, f)
        os.replace(temporal, os.path.join(self.dir_servir, "grafo.json"))
        return True


def principal():
    datos = os.environ.get("DATOS", "/datos")
    nodo = "borde"
    servir = os.path.join(datos, "borde_servir")
    os.makedirs(servir, exist_ok=True)
    cola = Cola(os.path.join(datos, "borde.db"), espera_max=tope_reintento_desde_entorno())
    servidor, _ = crear_servidor_lan(8080, servir, cola)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    borde = Borde(
        BusMqtt(os.environ.get("BROKER", "broker"), nodo),
        cola,
        os.environ["URL_NUBE"],
        AlmacenModelos(os.path.join(datos, "borde_modelos")),
        servir,
        Registro(os.path.join(datos, f"medidas_{nodo}.csv"), nodo),
    )
    ultimo = 0.0
    while True:
        enviados = borde.enviar_lotes()
        if time.time() - ultimo >= 5:
            borde.actualizar_modelo()
            borde.actualizar_grafo()
            ultimo = time.time()
        if not enviados:
            time.sleep(1)


if __name__ == "__main__":
    principal()
