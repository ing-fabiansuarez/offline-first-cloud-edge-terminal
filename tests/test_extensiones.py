"""Pruebas de E5 (parte sin PyTorch) y E6. Si falta numpy, las de E5 se omiten."""
import os
import sys
import tempfile
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(RAIZ, "src"))
sys.path.insert(0, os.path.join(RAIZ, "e5"))
import grafo  # noqa: E402

try:
    import numpy  # noqa: F401

    import comun
except ImportError:
    comun = None


class PruebasGrafo(unittest.TestCase):
    def test_sintetico_es_dag_con_el_tamano_pedido(self):
        for nodos, relaciones in [(55, 84), (200, 1000)]:
            g = grafo.generar(nodos, relaciones, 1)
            self.assertEqual(grafo.validar(g), [])
            self.assertEqual(grafo.resumen(g)["nodos"], nodos)
            self.assertEqual(grafo.resumen(g)["relaciones"], relaciones)

    def test_sintetico_es_reproducible(self):
        self.assertEqual(grafo.generar(50, 80, 3), grafo.generar(50, 80, 3))

    def test_detecta_ciclo_e_inexistente(self):
        errores = grafo.validar({"a": ["b"], "b": ["a"], "c": ["z"]})
        self.assertTrue(any("ciclos" in e for e in errores))
        self.assertTrue(any("inexistente" in e for e in errores))

    def test_prerrequisitos_transitivos(self):
        g = {"a": [], "b": ["a"], "c": ["b"], "d": ["c", "a"]}
        self.assertEqual(grafo.prerrequisitos_transitivos(g, "d"), {"a", "b", "c"})

    def test_medir_responde_bien(self):
        r = grafo.medir(grafo.generar(30, 40, 2), 20, 5)
        self.assertEqual(r["tasa_exito"], 1.0)


@unittest.skipIf(comun is None, "numpy no está instalado")
class PruebasE5(unittest.TestCase):
    def test_auc_conocida(self):
        self.assertAlmostEqual(comun.auc([0, 0, 1, 1], [0.1, 0.4, 0.35, 0.8]), 0.75)
        self.assertAlmostEqual(comun.auc([0, 1, 0, 1], [0.5] * 4), 0.5)

    def test_lectura_oulad_excluye_sin_puntaje_y_convalidadas(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "studentAssessment.csv"), "w", encoding="utf-8") as f:
                f.write("id_assessment,id_student,date_submitted,is_banked,score\n"
                        "1,10,5,0,80\n2,10,3,0,30\n3,10,9,1,90\n4,10,12,0,\n1,11,4,0,?\n")
            s = comun.leer_oulad(d)
        self.assertEqual(s["10"], [(3.0, 2, False), (5.0, 1, True)])  # ordenado por fecha
        self.assertNotIn("11", s)

    def test_particion_sin_estudiantes_repetidos(self):
        entreno, val, prueba = comun.particion([f"e{i}" for i in range(100)])
        self.assertEqual(len(set(entreno) | set(val) | set(prueba)), 100)
        self.assertEqual(len(prueba), 20)
        self.assertEqual(comun.particion([f"e{i}" for i in range(100)])[2], prueba)

    def test_hdc_aprende_algo_en_datos_inventados(self):
        datos, q = comun.sinteticos(n_estudiantes=400, n_items=20)
        entreno, _, prueba = comun.particion(list(datos))
        m = comun.HDC(q, dim=1024, k=5, epocas=2)
        m.entrenar(*comun.pares_hdc(datos, entreno, 5))
        te = comun.pares_hdc(datos, prueba, 5)
        self.assertGreater(comun.auc(te[3], m.puntajes(*te[:3])), 0.55)


if __name__ == "__main__":
    unittest.main()
