"""La Nube por HTTPS sigue atendiendo aunque un cliente se quede a mitad del saludo TLS.

Reproduce el fallo de la versión 7a43dbc: un corte de red durante el saludo dejaba a la Nube sin aceptar
conexiones. Necesita el programa openssl para crear el certificado; si no está, la prueba se omite.
"""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(RAIZ, "src"))
import nube  # noqa: E402
import red  # noqa: E402


@unittest.skipUnless(shutil.which("openssl"), "falta openssl")
class PruebaNubeTLS(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.cert = os.path.join(self.dir, "cert.pem")
        self.clave = os.path.join(self.dir, "clave.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-keyout", self.clave, "-out", self.cert, "-subj", "/CN=localhost",
                        "-addext", "subjectAltName=DNS:localhost"], check=True, capture_output=True)
        self.almacen = nube.AlmacenNube(os.path.join(self.dir, "nube.db"))
        self.servidor, _ = nube.crear_servidor(0, self.dir, self.almacen, self.cert, self.clave)
        self.puerto = self.servidor.server_address[1]
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()
        self.ca_antes = os.environ.get("CA_CERT")
        os.environ["CA_CERT"] = self.cert

    def tearDown(self):
        self.servidor.shutdown()
        self.servidor.server_close()
        self.almacen.cerrar()
        if self.ca_antes is None:
            os.environ.pop("CA_CERT", None)
        else:
            os.environ["CA_CERT"] = self.ca_antes
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_un_saludo_tls_detenido_no_bloquea_a_los_demas(self):
        detenido = socket.create_connection(("127.0.0.1", self.puerto))  # conecta y nunca saluda
        try:
            evento = {"event_id": "t-1", "device_id": "t", "timestamp": 0.0}
            r = red.post_json(f"https://localhost:{self.puerto}/eventos", [evento], tiempo=5)
            self.assertEqual(r["confirmados"], ["t-1"])
            self.assertEqual(self.almacen.total(), 1)
        finally:
            detenido.close()


if __name__ == "__main__":
    unittest.main()
