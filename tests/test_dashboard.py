# tests/test_dashboard.py
from datetime import date

from tests.test_base import BaseTestCase
from app.extensions import db
from app.models import SeguimientoRiesgo, Asistencia


class TestDashboardWidgets(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.login("admin_test@test.com", "password123")

    def test_dashboard_renderiza_widgets(self):
        respuesta = self.client.get("/dashboard/")
        self.assertEqual(respuesta.status_code, 200)
        texto = respuesta.get_data(as_text=True)

        for etiqueta in (
            "Distribución de Riesgo",
            "Asistencia",
            "Rendimiento General",
            "Tendencia de Riesgo",
            "Cursos con Menor Promedio",
            "Cobertura de Datos",
        ):
            self.assertIn(etiqueta, texto)

        self.assertIn("Aún no hay cálculos de riesgo", texto)
        self.assertIn("Sin asistencias registradas", texto)

    def test_dashboard_calcula_metricas(self):
        seguimiento = SeguimientoRiesgo(
            estudiante_id=self.estudiante.id,
            semestre="2026-1",
            categoria_riesgo="ALERTA_ROJA",
            puntaje_riesgo=80,
            tendencia="SUBE",
            fecha_evaluacion=date(2026, 4, 1),
        )
        asistencia = Asistencia(
            inscripcion_id=self.inscripcion.id,
            fecha=date(2026, 4, 1),
            presente=True,
            justificado=False,
            es_institucional=False,
        )
        db.session.add_all([seguimiento, asistencia])
        db.session.commit()

        respuesta = self.client.get("/dashboard/")
        self.assertEqual(respuesta.status_code, 200)
        texto = respuesta.get_data(as_text=True)

        self.assertIn("Alerta roja", texto)
        self.assertIn("1 (100.0%)", texto)
        self.assertIn("100.0%", texto)
        self.assertIn("14.0", texto)
        self.assertIn("Introducción a la Programación", texto)
