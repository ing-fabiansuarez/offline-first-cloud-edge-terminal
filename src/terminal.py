"""Terminal en tres configuraciones: c1 solo en línea, c2 cola local sin Borde, c3 propuesta."""
import os
import random
import socket
import threading
import time

from adaptacion import calcular_perfil, siguiente_concepto
from colas import SINCRONIZADO_EDGE, SINCRONIZADO_NUBE, Cola, crear_evento, tope_reintento_desde_entorno
from modelos import AlmacenModelos, ModeloRechazado
from red import BusMqtt, ErrorRed, Registro, get_json, post_json


class Terminal:
    def __init__(self, device_id, modo, cola, almacen, url_nube=None, url_borde=None, bus=None,
                 registro=None, tam_lote=50, respaldo_directo=False, espera_sin_borde=30.0):
        if modo not in ("c1", "c2", "c3"):
            raise ValueError(modo)
        self.device_id = device_id
        self.modo = modo
        self.cola = cola
        self.almacen = almacen
        self.url_nube = url_nube
        self.url_borde = url_borde
        self.bus = bus
        self.registro = registro
        self.tam_lote = tam_lote
        self.respaldo_directo = respaldo_directo
        self.espera_sin_borde = espera_sin_borde
        self.ultimo_contacto_borde = time.time()
        self.grafo = {}
        self.secuencia = cola.contar() if cola else 0
        if modo == "c3":
            bus.suscribir(f"terminal/{device_id}/ack", self._confirmado)

    def _anotar(self, tipo, detalle=""):
        if self.registro:
            self.registro.anotar(tipo, detalle)

    def _confirmado(self, _tema, ids):
        self.ultimo_contacto_borde = time.time()
        self.cola.marcar(ids, SINCRONIZADO_EDGE)

    def _borde_ausente(self):
        return (
            self.modo == "c3" and self.respaldo_directo
            and time.time() - self.ultimo_contacto_borde >= self.espera_sin_borde
        )

    def _url_contenido(self):
        return self.url_borde if self.modo == "c3" and not self._borde_ausente() else self.url_nube

    def operar(self, payload="resultado de actividad"):
        """Una acción del usuario. Devuelve True si se pudo completar (métrica M3)."""
        self.secuencia += 1
        evento = crear_evento(self.device_id, self.secuencia, payload)
        self._anotar("evento_generado", evento["event_id"])
        if self.modo == "c1":
            try:
                post_json(self.url_nube + "/eventos", [evento])
                exito = True
            except ErrorRed:
                exito = False
        else:
            self.cola.agregar(evento)  # primero se guarda localmente
            exito = True
        self._anotar("operacion", "ok" if exito else "fallida")
        return exito

    def _enviar_a_nube(self, lote):
        ids = [e["event_id"] for e in lote]
        try:
            respuesta = post_json(self.url_nube + "/eventos", lote)
            self.cola.marcar(respuesta["confirmados"], SINCRONIZADO_NUBE)
        except ErrorRed:
            self.cola.programar_reintento(ids, error=True)

    def sincronizar(self):
        if self.modo == "c1":
            return
        lote = self.cola.pendientes(self.tam_lote)
        if not lote:
            return
        if self.modo == "c2" or self._borde_ausente():
            self._enviar_a_nube(lote)
            return
        ids = [e["event_id"] for e in lote]
        # c3: se programa el reintento antes; si llega la confirmación, el evento sale de la cola
        self.cola.programar_reintento(ids)
        try:
            self.bus.publicar(f"terminal/{self.device_id}/eventos", lote)
        except ErrorRed:
            self.cola.programar_reintento(ids, error=True)

    def actualizar_modelo(self):
        url = self._url_contenido()
        try:
            manifiesto = get_json(url + "/modelos/manifiesto")
            if manifiesto["version"] == self.almacen.estado["activa"]:
                return False
            self.almacen.actualizar(url, manifiesto)
        except ErrorRed:
            return False
        except ModeloRechazado as e:
            self._anotar("modelo_rechazado", str(e))
            return False
        self._anotar("modelo_activado", manifiesto["version"])
        return True

    def actualizar_grafo(self):
        """Conserva la última copia del grafo para seguir recomendando sin red."""
        try:
            self.grafo = get_json(self._url_contenido() + "/contenido/grafo")
            return True
        except ErrorRed:
            return False

    def traer_historial(self, estudiante):
        """Si el estudiante cambia de equipo, trae del Borde sus eventos. Los repetidos se ignoran."""
        if self.modo != "c3":
            return False
        try:
            eventos = get_json(f"{self.url_borde}/estudiantes/{estudiante}/eventos")
        except ErrorRed:
            return False
        for evento in eventos:
            self.cola.agregar(evento, SINCRONIZADO_EDGE)
        return True

    def responder(self, estudiante, concepto, acierto):
        return self.operar({"estudiante": estudiante, "concepto": concepto, "acierto": bool(acierto)})

    def perfil(self, estudiante):
        return calcular_perfil(self.cola.todos(), estudiante)

    def recomendar(self, estudiante):
        """La recomendación funciona sin red, con los eventos y el grafo disponibles en el equipo."""
        return siguiente_concepto(self.perfil(estudiante), self.grafo)


def principal():
    datos = os.environ.get("DATOS", "/datos")
    modo = os.environ["MODO"]
    nodo = socket.gethostname()
    media = float(os.environ.get("MEDIA_EVENTOS_S", "15"))
    generar = os.environ.get("GENERAR_EVENTOS", "1") == "1"
    random.seed(os.environ.get("SEMILLA", "0") + nodo)
    base = os.path.join(datos, "terminales", nodo)
    os.makedirs(base, exist_ok=True)
    bus = BusMqtt(os.environ.get("BROKER", "broker"), nodo) if modo == "c3" else None
    terminal = Terminal(
        nodo, modo, Cola(os.path.join(base, "cola.db"), espera_max=tope_reintento_desde_entorno()) if modo != "c1" else None,
        AlmacenModelos(os.path.join(base, "modelos"), int(os.environ.get("RAM_MB", "8192"))),
        url_nube=os.environ.get("URL_NUBE"), url_borde=os.environ.get("URL_BORDE"), bus=bus,
        registro=Registro(os.path.join(datos, f"medidas_{nodo}.csv"), nodo),
        respaldo_directo=os.environ.get("RESPALDO_DIRECTO", "0") == "1",
    )

    def segundo_plano():
        ultimo = 0.0
        while True:
            terminal.sincronizar()
            if time.time() - ultimo >= 5:
                terminal.actualizar_modelo()
                terminal.actualizar_grafo()
                ultimo = time.time()
            time.sleep(1)

    threading.Thread(target=segundo_plano, daemon=True).start()
    while True:
        time.sleep(random.expovariate(1 / media))  # llegada de Poisson
        if generar and not os.path.exists(os.path.join(datos, "detener_eventos")):
            # Datos sintéticos; el relleno mantiene el tamaño de 1 KB del protocolo.
            terminal.operar({
                "estudiante": f"{nodo}-e{random.randint(1, 3)}",
                "concepto": f"c{random.randint(1, 10)}",
                "acierto": random.random() < 0.6,
                "relleno": "x" * 900,
            })


if __name__ == "__main__":
    principal()
