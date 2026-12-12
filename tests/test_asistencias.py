from datetime import date

from tests.test_base import BaseTestCase
from app.extensions import db
from app.models import Asistencia


class TestAsistenciasEstados(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.login("docente_test@test.com", "password123")

    def _asistencia(self, fecha):
        return Asistencia.query.filter_by(
            inscripcion_id=self.inscripcion.id,
            fecha=fecha
        ).first()

    def test_formulario_crear_renderiza_estados(self):
        response = self.client.get('/asistencias/crear')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'name="estado"', response.data)
        self.assertIn('Sin registrar'.encode('utf-8'), response.data)

    def test_crear_presente(self):
        response = self.client.post('/asistencias/crear', data={
            'inscripcion_id': self.inscripcion.id,
            'fecha': '2026-03-20',
            'estado': 'presente',
            'observaciones': ''
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)

        asistencia = self._asistencia(date(2026, 3, 20))
        self.assertIsNotNone(asistencia)
        self.assertTrue(asistencia.presente)
        self.assertFalse(asistencia.justificado)

    def test_crear_sin_registrar_no_crea_registro(self):
        response = self.client.post('/asistencias/crear', data={
            'inscripcion_id': self.inscripcion.id,
            'fecha': '2026-03-20',
            'estado': 'sin_registrar',
            'observaciones': ''
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self._asistencia(date(2026, 3, 20)))

    def test_formulario_masivo_renderiza_cuatro_estados(self):
        response = self.client.post('/asistencias/masiva', data={
            'curso_id': self.curso.id,
            'fecha': '2026-03-21'
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn(f'name="estado_{self.inscripcion.id}"'.encode('utf-8'), response.data)
        self.assertIn(b'value="sin_registrar"', response.data)
        self.assertIn(b'value="justificado"', response.data)

    def test_masiva_procesa_justificado(self):
        response = self.client.post('/asistencias/masiva/procesar', data={
            'curso_id': self.curso.id,
            'fecha': '2026-03-21',
            f'estado_{self.inscripcion.id}': 'justificado',
            f'observaciones_{self.inscripcion.id}': 'Certificado médico'
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)

        asistencia = self._asistencia(date(2026, 3, 21))
        self.assertIsNotNone(asistencia)
        self.assertFalse(asistencia.presente)
        self.assertTrue(asistencia.justificado)
        self.assertEqual(asistencia.observaciones, 'Certificado médico')

    def test_masiva_sin_registrar_elimina_registro_previo(self):
        self.client.post('/asistencias/masiva/procesar', data={
            'curso_id': self.curso.id,
            'fecha': '2026-03-22',
            f'estado_{self.inscripcion.id}': 'presente',
        }, follow_redirects=True)
        self.assertIsNotNone(self._asistencia(date(2026, 3, 22)))

        response = self.client.post('/asistencias/masiva/procesar', data={
            'curso_id': self.curso.id,
            'fecha': '2026-03-22',
            f'estado_{self.inscripcion.id}': 'sin_registrar',
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self._asistencia(date(2026, 3, 22)))

    def test_editar_sin_registrar_elimina_registro(self):
        asistencia = Asistencia(
            inscripcion_id=self.inscripcion.id,
            fecha=date(2026, 3, 23),
            presente=True,
            justificado=False
        )
        db.session.add(asistencia)
        db.session.commit()
        asistencia_id = asistencia.id

        response = self.client.post(f'/asistencias/{asistencia_id}/editar', data={
            'inscripcion_id': self.inscripcion.id,
            'fecha': '2026-03-23',
            'estado': 'sin_registrar',
            'observaciones': ''
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(Asistencia.query.get(asistencia_id))

    def test_detalle_muestra_estado_justificado(self):
        asistencia = Asistencia(
            inscripcion_id=self.inscripcion.id,
            fecha=date(2026, 3, 24),
            presente=False,
            justificado=True
        )
        db.session.add(asistencia)
        db.session.commit()

        response = self.client.get(f'/asistencias/{asistencia.id}')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Justificado'.encode('utf-8'), response.data)

    def test_masiva_no_sobrescribe_sesion_institucional(self):
        asistencia = Asistencia(
            inscripcion_id=self.inscripcion.id,
            fecha=date(2026, 3, 25),
            presente=False,
            justificado=True,
            es_institucional=True,
            motivo_institucional='FERIADO: Nacional'
        )
        db.session.add(asistencia)
        db.session.commit()

        response = self.client.post('/asistencias/masiva/procesar', data={
            'curso_id': self.curso.id,
            'fecha': '2026-03-25',
            f'estado_{self.inscripcion.id}': 'ausente',
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)

        db.session.expire_all()
        asistencia = self._asistencia(date(2026, 3, 25))
        self.assertIsNotNone(asistencia)
        self.assertTrue(asistencia.es_institucional)
        self.assertTrue(asistencia.justificado)
        self.assertIsNotNone(asistencia.motivo_institucional)
