"""Transporte: HTTP(S) para lotes y archivos, MQTT para mensajes livianos, y registro de mediciones."""
import csv
import json
import os
import ssl
import threading
import time
import urllib.request


class ErrorRed(Exception):
    pass


def contexto_tls():
    """Usa el certificado del montaje si URL es https; None en pruebas locales por http."""
    ruta = os.environ.get("CA_CERT")
    return ssl.create_default_context(cafile=ruta) if ruta else None


def post_json(url, objeto, tiempo=10):
    datos = json.dumps(objeto).encode()
    pedido = urllib.request.Request(url, data=datos, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(pedido, timeout=tiempo, context=contexto_tls()) as r:
            return json.loads(r.read())
    except (OSError, ValueError) as e:
        raise ErrorRed(str(e)) from e


def get_json(url, tiempo=10):
    try:
        with urllib.request.urlopen(url, timeout=tiempo, context=contexto_tls()) as r:
            return json.loads(r.read())
    except (OSError, ValueError) as e:
        raise ErrorRed(str(e)) from e


class BusMemoria:
    """Sustituye al broker en las pruebas. 'activo=False' simula un corte de la red local."""

    def __init__(self):
        self.activo = True
        self._subs = []

    def suscribir(self, patron, funcion):
        self._subs.append((patron, funcion))

    def publicar(self, tema, carga):
        if not self.activo:
            raise ErrorRed("red local caída")
        for patron, funcion in list(self._subs):
            if _coincide(patron, tema):
                funcion(tema, carga)


def _coincide(patron, tema):
    a, b = patron.split("/"), tema.split("/")
    return len(a) == len(b) and all(x == "+" or x == y for x, y in zip(a, b))


class BusMqtt:
    """Cliente MQTT real. Requiere paho-mqtt, disponible en la imagen Docker."""

    def __init__(self, servidor, cliente_id, puerto=1883):
        import paho.mqtt.client as mqtt  # solo se necesita dentro del contenedor

        self._subs = []
        self._c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cliente_id)
        self._c.on_connect = self._conectado
        self._c.on_message = self._mensaje
        self._c.reconnect_delay_set(1, 30)
        self._c.connect_async(servidor, puerto, keepalive=30)
        self._c.loop_start()

    def _conectado(self, cliente, _datos, _banderas, _codigo, _props=None):
        for patron, _ in self._subs:
            cliente.subscribe(patron, qos=1)

    def _mensaje(self, _cliente, _datos, mensaje):
        carga = json.loads(mensaje.payload)
        for patron, funcion in self._subs:
            if _coincide(patron, mensaje.topic):
                funcion(mensaje.topic, carga)

    def suscribir(self, patron, funcion):
        self._subs.append((patron, funcion))
        if self._c.is_connected():
            self._c.subscribe(patron, qos=1)

    def publicar(self, tema, carga):
        if not self._c.is_connected():
            raise ErrorRed("sin conexión con el broker")
        self._c.publish(tema, json.dumps(carga), qos=1)


class Registro:
    """Mediciones de cada nodo en CSV: tiempo, nodo, tipo de medición y detalle."""

    def __init__(self, ruta, nodo):
        self.nodo = nodo
        self._candado = threading.Lock()
        self._f = open(ruta, "a", newline="", encoding="utf-8")
        self._w = csv.writer(self._f)

    def anotar(self, tipo, detalle=""):
        with self._candado:
            self._w.writerow([f"{time.time():.3f}", self.nodo, tipo, detalle])
            self._f.flush()

    def cerrar(self):
        with self._candado:
            self._f.close()
