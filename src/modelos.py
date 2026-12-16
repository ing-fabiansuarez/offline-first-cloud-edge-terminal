"""Publicación, descarga reanudable, verificación, activación y reversión de modelos."""
import hashlib
import http.client
import json
import os
import shutil
import time
import urllib.request
from http.server import BaseHTTPRequestHandler

from red import ErrorRed, contexto_tls


class ModeloRechazado(Exception):
    pass


def sha256(ruta):
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def publicar(directorio, origen, version, ram_minima_mb=0):
    """Deja modelo y manifiesto listos para servir. La publicación se escribe al final."""
    os.makedirs(directorio, exist_ok=True)
    destino = os.path.join(directorio, "modelo.bin")
    if os.path.abspath(origen) != os.path.abspath(destino):
        shutil.copyfile(origen, destino)
    manifiesto = {
        "modelo_id": "adaptativo",
        "version": version,
        "publicado": time.time(),
        "tamano": os.path.getsize(destino),
        "ram_minima_mb": ram_minima_mb,
        "sha256": sha256(destino),
    }
    temporal = os.path.join(directorio, "manifiesto.tmp")
    with open(temporal, "w", encoding="utf-8") as f:
        json.dump(manifiesto, f)
    os.replace(temporal, os.path.join(directorio, "manifiesto.json"))
    return manifiesto


class ManejadorModelos(BaseHTTPRequestHandler):
    """Sirve /modelos/manifiesto y /modelos/archivo con soporte de reanudación (Range)."""

    directorio = "."
    cortar_en_bytes = None  # solo para pruebas: corta una vez la transferencia

    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path == "/modelos/manifiesto":
            self._archivo(os.path.join(self.directorio, "manifiesto.json"), "application/json")
        elif self.path == "/modelos/archivo":
            self._archivo(os.path.join(self.directorio, "modelo.bin"), "application/octet-stream")
        elif self.path == "/contenido/grafo":
            self._archivo(os.path.join(self.directorio, "grafo.json"), "application/json")
        else:
            self.send_error(404)

    def _archivo(self, ruta, tipo):
        if not os.path.exists(ruta):
            self.send_error(404)
            return
        total = os.path.getsize(ruta)
        inicio = 0
        rango = self.headers.get("Range", "")
        if rango.startswith("bytes="):
            inicio = int(rango[6:].split("-")[0] or 0)
        self.send_response(206 if inicio else 200)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(total - inicio))
        self.end_headers()
        corte = type(self).cortar_en_bytes if ruta.endswith(".bin") else None
        enviados = 0
        with open(ruta, "rb") as f:
            f.seek(inicio)
            while bloque := f.read(1 << 16):
                if corte is not None and enviados + len(bloque) > corte:
                    type(self).cortar_en_bytes = None
                    self.wfile.write(bloque[: corte - enviados])
                    self.wfile.flush()
                    self.close_connection = True
                    return
                self.wfile.write(bloque)
                enviados += len(bloque)


def descargar(url_base, destino, tamano, tiempo=30):
    """Descarga a un archivo parcial y reanuda desde donde quedó. ErrorRed si no termina."""
    parcial = destino + ".parcial"
    hecho = os.path.getsize(parcial) if os.path.exists(parcial) else 0
    if hecho < tamano:
        pedido = urllib.request.Request(url_base + "/modelos/archivo")
        if hecho:
            pedido.add_header("Range", f"bytes={hecho}-")
        try:
            with urllib.request.urlopen(pedido, timeout=tiempo, context=contexto_tls()) as r:
                modo = "ab" if r.status == 206 else "wb"
                with open(parcial, modo) as f:
                    while bloque := r.read(1 << 16):
                        f.write(bloque)
        except (OSError, http.client.HTTPException, ValueError) as e:
            raise ErrorRed(str(e)) from e
    if os.path.getsize(parcial) < tamano:
        raise ErrorRed("descarga incompleta")
    os.replace(parcial, destino)


class AlmacenModelos:
    """Conserva la versión activa y una estable anterior para poder revertir."""

    def __init__(self, directorio, ram_mb=8192):
        self.directorio = directorio
        self.ram_mb = ram_mb
        os.makedirs(directorio, exist_ok=True)
        self._estado_ruta = os.path.join(directorio, "estado.json")
        self.estado = {"activa": None, "anterior": None}
        if os.path.exists(self._estado_ruta):
            with open(self._estado_ruta, encoding="utf-8") as f:
                self.estado = json.load(f)

    def _guardar(self):
        temporal = self._estado_ruta + ".tmp"
        with open(temporal, "w", encoding="utf-8") as f:
            json.dump(self.estado, f)
        os.replace(temporal, self._estado_ruta)

    def ruta_version(self, version):
        return os.path.join(self.directorio, f"modelo_v{version}.bin")

    def actualizar(self, url_base, manifiesto, prueba_arranque=None):
        """Descarga, verifica y activa. Si algo falla, la versión activa sigue funcionando."""
        version = manifiesto["version"]
        if manifiesto.get("ram_minima_mb", 0) > self.ram_mb:
            raise ModeloRechazado("requisitos de memoria no cumplidos")
        temporal = os.path.join(self.directorio, f"descarga_v{version}.bin")
        descargar(url_base, temporal, manifiesto["tamano"])
        if sha256(temporal) != manifiesto["sha256"]:
            os.remove(temporal)
            raise ModeloRechazado("la huella de integridad no coincide")
        os.replace(temporal, self.ruta_version(version))
        if prueba_arranque is not None and not prueba_arranque(self.ruta_version(version)):
            os.remove(self.ruta_version(version))
            raise ModeloRechazado("la versión no pasó la prueba de arranque")
        previa = self.estado["anterior"]
        self.estado = {"activa": version, "anterior": self.estado["activa"]}
        self._guardar()
        if previa is not None and os.path.exists(self.ruta_version(previa)):
            os.remove(self.ruta_version(previa))

    def revertir(self):
        """Vuelve a la versión estable, por ejemplo si la activa falla ya en uso."""
        if self.estado["anterior"] is None:
            raise ModeloRechazado("no hay una versión anterior")
        self.estado = {"activa": self.estado["anterior"], "anterior": None}
        self._guardar()
