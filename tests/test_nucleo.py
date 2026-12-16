"""Pruebas de la lógica con servidores HTTP reales en localhost y un bus en memoria.

Incluye los siete escenarios de fallo de la Tabla 7 del artículo. No sustituyen al experimento E4,
porque aquí no se emula el enlace limitado.
Ejecutar desde codigo_evaluacion:  python -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import ejecutar  # noqa: E402
import resumir  # noqa: E402
from adaptacion import calcular_perfil, siguiente_concepto  # noqa: E402
from borde import Borde, crear_servidor_lan  # noqa: E402
from colas import (ERROR_REINTENTABLE, PENDIENTE_LOCAL, PENDIENTE_NUBE, SINCRONIZADO_EDGE,  # noqa: E402
                   SINCRONIZADO_NUBE, Cola, crear_evento)
from modelos import AlmacenModelos, ModeloRechazado, publicar  # noqa: E402
from nube import AlmacenNube, crear_servidor  # noqa: E402
from red import BusMemoria  # noqa: E402
from terminal import Terminal  # noqa: E402



class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name
        self.dir_nube = self.ruta("nube_modelos")
        os.makedirs(self.dir_nube)
        self.almacen_nube = AlmacenNube(self.ruta("nube.db"))
        self.addCleanup(self.almacen_nube.cerrar)
        self.servidor, self.manejador = crear_servidor(0, self.dir_nube, self.almacen_nube)
        self.url_nube = f"http://127.0.0.1:{self.servidor.server_address[1]}"
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()
        self.addCleanup(self.servidor.server_close)
        self.addCleanup(self.servidor.shutdown)
        self.nube_activa = True
        self.bus = BusMemoria()

    def ruta(self, *partes):
        return os.path.join(self.dir, *partes)

    def cola(self, nombre, espera_base=0.0):
        c = Cola(self.ruta(nombre), espera_base=espera_base)
        self.addCleanup(c.cerrar)
        return c

    def borde(self, url=None):
        servir = self.ruta("borde_servir")
        os.makedirs(servir, exist_ok=True)
        cola = self.cola("borde.db")
        srv, _ = crear_servidor_lan(0, servir, cola, anfitrion="127.0.0.1")
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        b = Borde(self.bus, cola, url or self.url_nube, AlmacenModelos(self.ruta("borde_modelos")), servir)
        b.url_lan = f"http://127.0.0.1:{srv.server_address[1]}"
        return b

    def terminal(self, nombre="T1", modo="c3", borde=None, url_nube=None, ram=8192, cola=True):
        return Terminal(
            nombre, modo, self.cola(f"{nombre}.db") if cola else None,
            AlmacenModelos(self.ruta(f"{nombre}_modelos"), ram),
            url_nube=url_nube or self.url_nube, url_borde=borde.url_lan if borde else None,
            bus=self.bus if modo == "c3" else None,
        )

    def archivo_modelo(self, nombre, tamano=200_000, relleno=b"m"):
        ruta = self.ruta(nombre)
        with open(ruta, "wb") as f:
            f.write(relleno * tamano)
        return ruta

    NUBE_CAIDA = "http://127.0.0.1:9"  # puerto cerrado: simula el enlace externo caído


class Colas(Base):
    def test_reinicio_conserva_pendientes(self):
        ruta = self.ruta("c.db")
        c = Cola(ruta)
        c.agregar(crear_evento("T", 1, "p"))
        c.cerrar()
        c2 = Cola(ruta)
        self.addCleanup(c2.cerrar)
        self.assertEqual(c2.contar(PENDIENTE_LOCAL), 1)

    def test_espera_progresiva(self):
        c = Cola(self.ruta("c.db"), espera_base=10.0)
        self.addCleanup(c.cerrar)
        c.agregar(crear_evento("T", 1, "p"))
        c.programar_reintento(["T-00000001"], ahora=1000.0)
        self.assertEqual(c.pendientes(ahora=1001.0), [])
        self.assertEqual(len(c.pendientes(ahora=1100.0)), 1)

    def test_prioridad_alta_sale_primero(self):
        c = self.cola("c.db")
        c.agregar(crear_evento("T", 1, "normal"))
        c.agregar(crear_evento("T", 2, "urgente", prioridad=0))
        self.assertEqual(c.pendientes()[0]["payload"], "urgente")


class Configuraciones(Base):
    def test_c1_falla_sin_nube_y_pierde_la_operacion(self):
        t = self.terminal(modo="c1", url_nube=self.NUBE_CAIDA, cola=False)
        self.assertFalse(t.operar())
        self.assertEqual(self.almacen_nube.total(), 0)

    def test_c2_guarda_y_recupera_al_volver_la_nube(self):
        t = self.terminal(modo="c2", url_nube=self.NUBE_CAIDA)
        self.assertTrue(t.operar())
        t.sincronizar()
        self.assertEqual(t.cola.contar(ERROR_REINTENTABLE), 1)
        t.url_nube = self.url_nube
        t.sincronizar()
        self.assertEqual(t.cola.contar(SINCRONIZADO_NUBE), 1)
        self.assertEqual(self.almacen_nube.total(), 1)

    def test_c3_flujo_completo(self):
        b = self.borde()
        t = self.terminal(borde=b)
        for _ in range(5):
            t.operar()
        t.sincronizar()
        self.assertEqual(t.cola.contar(SINCRONIZADO_EDGE), 5)
        self.assertEqual(b.cola.contar(PENDIENTE_NUBE), 5)
        b.enviar_lotes()
        self.assertEqual(self.almacen_nube.total(), 5)


class EscenariosDeFallo(Base):
    """Los siete escenarios de la Tabla 7 del artículo."""

    def test_1_terminal_sin_internet_con_borde(self):
        b = self.borde(url=self.NUBE_CAIDA)
        t = self.terminal(borde=b)
        t.operar()
        t.sincronizar()
        b.enviar_lotes()
        self.assertEqual(t.cola.contar(SINCRONIZADO_EDGE), 1)
        self.assertEqual(b.cola.contar(ERROR_REINTENTABLE), 1)
        self.assertEqual(self.almacen_nube.total(), 0)

    def test_2_terminal_sin_acceso_al_borde(self):
        b = self.borde()
        t = self.terminal(borde=b)
        self.bus.activo = False
        self.assertTrue(t.operar())
        t.sincronizar()
        self.assertEqual(t.cola.contar(ERROR_REINTENTABLE), 1)
        self.bus.activo = True
        t.sincronizar()
        self.assertEqual(t.cola.contar(SINCRONIZADO_EDGE), 1)

    def test_3_borde_sin_internet_acumula_y_envia_al_volver(self):
        b = self.borde(url=self.NUBE_CAIDA)
        t = self.terminal(borde=b)
        for _ in range(3):
            t.operar()
        t.sincronizar()
        b.enviar_lotes()
        self.assertEqual(self.almacen_nube.total(), 0)
        b.url_nube = self.url_nube
        b.enviar_lotes()
        self.assertEqual(self.almacen_nube.total(), 3)
        self.assertEqual(b.cola.contar(SINCRONIZADO_NUBE), 3)

    def test_4_transferencia_interrumpida_no_se_marca_completada(self):
        b = self.borde(url=self.NUBE_CAIDA)
        t = self.terminal(borde=b)
        t.operar()
        t.sincronizar()
        self.assertEqual(b.enviar_lotes(), 0)
        self.assertEqual(b.cola.contar(SINCRONIZADO_NUBE), 0)
        b.url_nube = self.url_nube
        b.enviar_lotes()
        self.assertEqual(self.almacen_nube.total(), 1)

    def test_5_evento_enviado_dos_veces_no_crea_duplicado(self):
        b = self.borde()
        t = self.terminal(borde=b)
        t.operar()
        evento = t.cola.pendientes()[0]
        self.bus.publicar("terminal/T1/eventos", [evento])
        self.bus.publicar("terminal/T1/eventos", [evento])
        self.assertEqual(b.cola.contar(), 1)
        b.enviar_lotes()
        self.almacen_nube.registrar_lote([evento])  # reenvío tardío a la Nube
        self.assertEqual(self.almacen_nube.total(), 1)
        self.assertEqual(self.almacen_nube.duplicados(), 0)

    def test_6_descarga_incompleta_conserva_activa_y_reanuda(self):
        publicar(self.dir_nube, self.archivo_modelo("v1.bin"), 1)
        t = self.terminal(modo="c2")
        self.assertTrue(t.actualizar_modelo())
        publicar(self.dir_nube, self.archivo_modelo("v2.bin", relleno=b"n"), 2)
        self.manejador.cortar_en_bytes = 70_000
        self.assertFalse(t.actualizar_modelo())
        self.assertEqual(t.almacen.estado["activa"], 1)
        parcial = t.almacen.directorio + os.sep + "descarga_v2.bin.parcial"
        self.assertGreater(os.path.getsize(parcial), 0)
        self.assertTrue(t.actualizar_modelo())
        self.assertEqual(t.almacen.estado, {"activa": 2, "anterior": 1})
        self.assertFalse(os.path.exists(parcial))

    def test_7_version_incompatible_no_se_activa(self):
        publicar(self.dir_nube, self.archivo_modelo("v1.bin"), 1)
        t = self.terminal(modo="c2", ram=1024)
        self.assertTrue(t.actualizar_modelo())
        publicar(self.dir_nube, self.archivo_modelo("v2.bin", relleno=b"n"), 2, ram_minima_mb=4096)
        self.assertFalse(t.actualizar_modelo())
        self.assertEqual(t.almacen.estado["activa"], 1)


class Modelos(Base):
    def test_huella_incorrecta_se_rechaza(self):
        m = publicar(self.dir_nube, self.archivo_modelo("v1.bin"), 1)
        alm = AlmacenModelos(self.ruta("a"))
        m["sha256"] = "0" * 64
        with self.assertRaises(ModeloRechazado):
            alm.actualizar(self.url_nube, m)
        self.assertIsNone(alm.estado["activa"])

    def test_prueba_de_arranque_fallida_mantiene_estable(self):
        m1 = publicar(self.dir_nube, self.archivo_modelo("v1.bin"), 1)
        alm = AlmacenModelos(self.ruta("a"))
        alm.actualizar(self.url_nube, m1)
        m2 = publicar(self.dir_nube, self.archivo_modelo("v2.bin", relleno=b"n"), 2)
        with self.assertRaises(ModeloRechazado):
            alm.actualizar(self.url_nube, m2, prueba_arranque=lambda _r: False)
        self.assertEqual(alm.estado["activa"], 1)

    def test_revertir_vuelve_a_la_anterior_y_se_conserva_en_disco(self):
        alm = AlmacenModelos(self.ruta("a"))
        alm.actualizar(self.url_nube, publicar(self.dir_nube, self.archivo_modelo("v1.bin"), 1))
        alm.actualizar(self.url_nube, publicar(self.dir_nube, self.archivo_modelo("v2.bin", relleno=b"n"), 2))
        self.assertTrue(os.path.exists(alm.ruta_version(1)))
        alm.revertir()
        self.assertEqual(alm.estado["activa"], 1)

    def test_una_sola_descarga_remota_para_varios_terminales(self):
        publicar(self.dir_nube, self.archivo_modelo("v1.bin"), 1)
        b = self.borde()
        self.assertTrue(b.actualizar_modelo())
        self.assertFalse(b.actualizar_modelo())  # ya está: no vuelve a descargar
        for i in range(3):
            t = self.terminal(f"T{i}", borde=b)
            self.assertTrue(t.actualizar_modelo())
            self.assertEqual(t._url_contenido(), b.url_lan)
            self.assertEqual(t.almacen.estado["activa"], 1)


class Concurrencia(Base):
    def test_lotes_simultaneos_sin_perdidas_ni_duplicados(self):
        b = self.borde()
        terminales = [self.terminal(f"T{i}", borde=b) for i in range(10)]
        for t in terminales:
            for _ in range(20):
                t.operar()

        def enviar(t):
            for _ in range(3):
                t.sincronizar()
                time.sleep(0.01)

        hilos = [threading.Thread(target=enviar, args=(t,)) for t in terminales]
        [h.start() for h in hilos]
        [h.join() for h in hilos]
        while b.enviar_lotes():
            pass
        self.assertEqual(self.almacen_nube.total(), 200)
        self.assertEqual(self.almacen_nube.duplicados(), 0)


class Adaptacion(Base):
    GRAFO = {"sumar": [], "multiplicar": ["sumar"], "dividir": ["multiplicar"]}

    def evento(self, device, n, concepto, acierto, t):
        e = crear_evento(device, n, {"estudiante": "ana", "concepto": concepto, "acierto": acierto})
        e["timestamp"] = t
        return e

    def test_mismo_perfil_sin_importar_el_orden_de_llegada(self):
        eventos = [self.evento("T1", 1, "sumar", True, 1.0), self.evento("T2", 1, "sumar", False, 2.0),
                   self.evento("T1", 2, "sumar", True, 3.0)]
        esperado = calcular_perfil(eventos, "ana")
        self.assertEqual(calcular_perfil(list(reversed(eventos)), "ana"), esperado)
        self.assertEqual(calcular_perfil(eventos + eventos, "ana"), esperado)  # los repetidos no cuentan

    def test_respeta_prerrequisitos(self):
        self.assertEqual(siguiente_concepto({}, self.GRAFO), "sumar")
        self.assertEqual(siguiente_concepto({"sumar": 0.9}, self.GRAFO), "multiplicar")
        self.assertIsNone(siguiente_concepto({"sumar": 0.9, "multiplicar": 0.9, "dividir": 0.9}, self.GRAFO))

    def test_dos_equipos_sin_red_convergen_al_sincronizar(self):
        b = self.borde()
        t1, t2 = self.terminal("T1", borde=b), self.terminal("T2", borde=b)
        self.bus.activo = False  # cada equipo trabaja sin red local
        t1.responder("ana", "sumar", True)
        time.sleep(0.01)
        t2.responder("ana", "sumar", False)
        self.assertNotEqual(t1.perfil("ana"), t2.perfil("ana"))
        self.bus.activo = True
        t1.sincronizar()
        t2.sincronizar()
        self.assertTrue(t1.traer_historial("ana"))
        self.assertTrue(t2.traer_historial("ana"))
        self.assertEqual(t1.perfil("ana"), t2.perfil("ana"))

    def test_recomienda_sin_red_con_la_copia_local_del_grafo(self):
        with open(os.path.join(self.dir_nube, "grafo.json"), "w", encoding="utf-8") as f:
            json.dump(self.GRAFO, f)
        b = self.borde()
        self.assertTrue(b.actualizar_grafo())
        t = self.terminal(borde=b)
        self.assertTrue(t.actualizar_grafo())
        t.url_borde = self.NUBE_CAIDA
        self.assertFalse(t.actualizar_grafo())  # sin red conserva la copia
        self.assertEqual(t.recomendar("ana"), "sumar")
        for _ in range(3):
            t.responder("ana", "sumar", True)
        self.assertEqual(t.recomendar("ana"), "multiplicar")


class RespaldoSinBorde(Base):
    def test_desactivado_por_defecto_no_va_a_la_nube(self):
        b = self.borde()
        self.bus.activo = False
        t = self.terminal(borde=b)
        t.espera_sin_borde = 0.0
        t.operar()
        t.sincronizar()
        self.assertEqual(self.almacen_nube.total(), 0)

    def test_sin_borde_envia_directo_y_sin_duplicar_si_vuelve(self):
        b = self.borde()
        t = self.terminal(borde=b)
        t.respaldo_directo = True
        self.bus.activo = False
        t.operar()
        evento = t.cola.pendientes()[0]
        t.sincronizar()  # aún dentro de la espera: no usa la Nube
        self.assertEqual(self.almacen_nube.total(), 0)
        t.espera_sin_borde = 0.0
        t.cola.marcar([evento["event_id"]], "PENDIENTE_LOCAL")
        with t.cola._candado, t.cola._db:
            t.cola._db.execute("UPDATE eventos SET proximo_intento=0")
        t.sincronizar()
        self.assertEqual(self.almacen_nube.total(), 1)
        self.assertEqual(t.cola.contar(SINCRONIZADO_NUBE), 1)
        self.bus.activo = True  # vuelve el Borde y llega el mismo evento por esa ruta
        self.bus.publicar("terminal/T1/eventos", [evento])
        self.assertEqual(t.cola.contar(SINCRONIZADO_NUBE), 1)  # la confirmación tardía no lo retrocede
        b.enviar_lotes()
        self.assertEqual(self.almacen_nube.total(), 1)
        self.assertEqual(self.almacen_nube.duplicados(), 0)

    def test_sin_borde_obtiene_modelo_de_la_nube(self):
        publicar(self.dir_nube, self.archivo_modelo("v1.bin"), 1)
        b = self.borde()
        t = self.terminal(borde=b)
        t.url_borde = self.NUBE_CAIDA
        t.respaldo_directo = True
        t.espera_sin_borde = 0.0
        self.assertTrue(t.actualizar_modelo())
        self.assertEqual(t.almacen.estado["activa"], 1)


class Metricas(Base):
    def test_calcula_sobre_una_corrida_de_ejemplo(self):
        from metricas import calcular
        from red import Registro

        ev = crear_evento("T1", 1, "p")
        self.almacen_nube.registrar_lote([ev])
        self.almacen_nube.registrar_lote([ev])  # reenvío detectado, no duplicado
        reg = Registro(self.ruta("medidas_T1.csv"), "T1")
        ahora = time.time()
        reg.anotar("evento_generado", ev["event_id"])
        reg.anotar("evento_generado", "T1-00000002")  # este nunca llega a la Nube
        reg.anotar("operacion", "ok")
        reg.anotar("operacion", "fallida")
        reg.anotar("modelo_activado", 1)
        reg.cerrar()
        publicar(self.dir_nube, self.archivo_modelo("v1.bin", tamano=10), 1)
        with open(self.ruta("cortes.json"), "w", encoding="utf-8") as f:
            f.write(f"[[{ahora - 1}, {ahora + 5}]]")
        with open(self.ruta("trafico.json"), "w", encoding="utf-8") as f:
            f.write('{"antes": 100, "despues": 350}')
        r = calcular(self.dir)
        self.assertEqual(r["generados"], 2)
        self.assertEqual(r["M5_perdidos"], 1)
        self.assertEqual(r["M6_duplicados"], 0)
        self.assertEqual(r["reenvios_detectados"], 1)
        self.assertEqual(r["M3_disponibilidad_local"], 0.5)
        self.assertEqual(r["M2_trafico_externo_bytes"], 250)
        self.assertEqual(r["terminales_con_modelo"], 1)
        self.assertIn("M1_distribucion_s", r)
        self.assertIn("M4_recuperacion_s", r)


class Resumen(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name

    def corrida(self, nombre, metricas=None):
        ruta = os.path.join(self.dir, nombre)
        os.makedirs(ruta)
        if metricas is not None:
            with open(os.path.join(ruta, "metricas.json"), "w", encoding="utf-8") as f:
                json.dump(metricas, f)
        return ruta

    def distribucion(self, config, tiempos):
        for rep, t in enumerate(tiempos, 1):
            self.corrida(f"e1_{config}_P1_n10_r{rep}", {"M1_distribucion_s": t, "M5_perdidos": 0, "M6_duplicados": 0,
                                                       "terminales_con_modelo": 10})
        return resumir.leer_corridas(self.dir)

    def test_interrumpida_se_aparta_sin_borrar_sus_datos(self):
        ruta = self.corrida("e1_c3_P1_n10_r1")
        with open(os.path.join(ruta, "medidas_t1.csv"), "w") as f:
            f.write("dato")
        destino = ejecutar.apartar_interrumpida(ruta)
        self.assertFalse(os.path.exists(ruta))
        self.assertTrue(os.path.exists(os.path.join(destino, "medidas_t1.csv")))
        self.assertEqual(resumir.leer_corridas(self.dir), ([], []))

    def test_corrida_sin_metricas_se_reporta_incompleta(self):
        self.corrida("e1_c3_P1_n10_r1")
        self.corrida("e1_c3_P1_n10_r2", {"M1_distribucion_s": 5.0})
        corridas, incompletas = resumir.leer_corridas(self.dir)
        self.assertEqual([c["rep"] for c in corridas], [2])
        self.assertEqual(incompletas, ["e1_c3_P1_n10_r1"])

    def test_tabla_calcula_mediana_y_cuartiles(self):
        corridas, _ = self.distribucion("c3", [1.0, 2.0, 3.0, 4.0, 5.0])
        fila = next(f for f in resumir.resumir(corridas) if f["metrica"] == "M1_distribucion_s")
        self.assertEqual((fila["corridas"], fila["mediana"], fila["q1"], fila["q3"], fila["riq"]), (5, 3.0, 2.0, 4.0, 2.0))
        self.assertLessEqual(fila["ic95_inf"], 3.0)
        self.assertGreaterEqual(fila["ic95_sup"], 3.0)
        self.assertEqual(fila, resumir.resumir(corridas)[0], "la tabla debe ser repetible")

    def test_beneficio_del_borde_exige_intervalos_separados(self):
        self.distribucion("c2", [100.0, 101.0, 102.0, 103.0, 104.0])
        corridas, _ = self.distribucion("c3", [10.0, 11.0, 12.0, 13.0, 14.0])
        filas = resumir.resumir(corridas)
        estado = {r[1]: r[2] for r in resumir.criterios(corridas, filas)}
        self.assertEqual(estado["Beneficio del Borde: M1_distribucion_s, e1, P1, n=10"], "Cumple")
        for f in filas:
            if f["config"] == "c2":
                f["ic95_inf"] = 11.0  # se traslapa con C3
        estado = {r[1]: r[2] for r in resumir.criterios(corridas, filas)}
        self.assertEqual(estado["Beneficio del Borde: M1_distribucion_s, e1, P1, n=10"], "No cumple")

    def test_integridad_falla_con_un_perdido_y_nombra_la_corrida(self):
        self.corrida("e2_c3_P1_n30_r1", {"M5_perdidos": 0, "M6_duplicados": 0, "M3_disponibilidad_local": 1.0})
        self.corrida("e2_c3_P1_n30_r2", {"M5_perdidos": 1, "M6_duplicados": 0, "M3_disponibilidad_local": 1.0})
        corridas, _ = resumir.leer_corridas(self.dir)
        revision = resumir.criterios(corridas, resumir.resumir(corridas))
        self.assertEqual(revision[0][2:], ["No cumple", "e2_c3_P1_n30_r2"])
        self.assertEqual(revision[1][2], "Cumple")

    def test_sin_el_dato_no_se_declara_cumplido(self):
        self.corrida("e2_c3_P1_n30_r1", {"M6_duplicados": 0})
        corridas, _ = resumir.leer_corridas(self.dir)
        revision = resumir.criterios(corridas, resumir.resumir(corridas))
        self.assertEqual(revision[0][2], "Sin datos")
        self.assertEqual(revision[1][2], "Sin datos")

    def test_avisa_si_el_modelo_no_llego_a_todos(self):
        self.corrida("e1_c3_P1_n10_r1", {"M1_distribucion_s": 5.0, "terminales_con_modelo": 9})
        self.corrida("e1_c3_P1_n10_r2", {"M1_distribucion_s": 5.0, "terminales_con_modelo": 10})
        corridas, _ = resumir.leer_corridas(self.dir)
        self.assertEqual(resumir.distribucion_incompleta(corridas), ["e1_c3_P1_n10_r1"])


if __name__ == "__main__":
    unittest.main()
