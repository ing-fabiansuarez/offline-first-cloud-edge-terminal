"""El tope de reintentos se puede cambiar por entorno y limita la espera programada."""
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import colas  # noqa: E402


class PruebaTopeReintento(unittest.TestCase):
    def setUp(self):
        self.antes = os.environ.get("TOPE_REINTENTO_S")

    def tearDown(self):
        if self.antes is None:
            os.environ.pop("TOPE_REINTENTO_S", None)
        else:
            os.environ["TOPE_REINTENTO_S"] = self.antes

    def test_valor_por_defecto_es_60(self):
        os.environ.pop("TOPE_REINTENTO_S", None)
        self.assertEqual(colas.tope_reintento_desde_entorno(), 60.0)

    def test_valor_desde_entorno(self):
        os.environ["TOPE_REINTENTO_S"] = "15"
        self.assertEqual(colas.tope_reintento_desde_entorno(), 15.0)

    def test_valor_no_positivo_falla(self):
        os.environ["TOPE_REINTENTO_S"] = "0"
        with self.assertRaises(ValueError):
            colas.tope_reintento_desde_entorno()

    def test_la_espera_no_supera_el_tope_con_variacion(self):
        with tempfile.TemporaryDirectory() as d:
            cola = colas.Cola(os.path.join(d, "c.db"), espera_max=15.0)
            cola.agregar({"event_id": "e1", "device_id": "t", "timestamp": 0.0})
            ahora = time.time()
            for _ in range(12):  # muchos fallos: la espera ya está en el tope
                cola.programar_reintento(["e1"], ahora=ahora, error=True)
            proximo = cola._db.execute("SELECT proximo_intento FROM eventos").fetchone()[0]
            self.assertLessEqual(proximo - ahora, 15.0 * 1.2 + 1e-9)
            self.assertGreaterEqual(proximo - ahora, 15.0 * 0.8 - 1e-9)


if __name__ == "__main__":
    unittest.main()
