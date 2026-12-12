from tests.test_base import BaseTestCase
from app.extensions import db
from app.models import Curso, Evaluacion, IndicadorLogro, Nota


class TestGrillaNotasInline(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.indicador = IndicadorLogro(
            curso_id=self.curso.id,
            codigo='IL-01',
            nombre='Indicador de Logro 01',
            peso=100.0,
            orden=1
        )
        db.session.add(self.indicador)
        db.session.commit()

        self.evaluacion.indicador_id = self.indicador.id
        db.session.commit()

        self.login("docente_test@test.com", "password123")

    def _url(self):
        return f'/evaluaciones/curso/{self.curso.id}/consolidado'

    def _guardar(self, data):
        return self.client.post(f'{self._url()}/guardar', data=data, follow_redirects=True)

    def _nota(self, evaluacion_id):
        return Nota.query.filter_by(
            inscripcion_id=self.inscripcion.id,
            evaluacion_id=evaluacion_id
        ).first()

    def test_consolidado_renderiza_inputs_editables(self):
        response = self.client.get(self._url())
        self.assertEqual(response.status_code, 200)
        self.assertIn(f'name="nota_{self.inscripcion.id}_{self.evaluacion.id}"'.encode('utf-8'), response.data)
        self.assertIn(b'form-consolidado', response.data)
        self.assertIn(b'Guardar Calificaciones', response.data)

    def test_guardar_actualiza_nota_existente(self):
        response = self._guardar({
            f'nota_{self.inscripcion.id}_{self.evaluacion.id}': '18.5'
        })
        self.assertEqual(response.status_code, 200)

        db.session.expire_all()
        self.assertEqual(float(self._nota(self.evaluacion.id).nota), 18.5)

    def test_guardar_crea_nota_nueva(self):
        evaluacion2 = Evaluacion(
            curso_id=self.curso.id,
            indicador_id=self.indicador.id,
            nombre_evaluacion="Examen Final",
            tipo_evaluacion="EF",
            peso=50.0
        )
        db.session.add(evaluacion2)
        db.session.commit()

        response = self._guardar({
            f'nota_{self.inscripcion.id}_{evaluacion2.id}': '15.0'
        })
        self.assertEqual(response.status_code, 200)

        db.session.expire_all()
        nota = self._nota(evaluacion2.id)
        self.assertIsNotNone(nota)
        self.assertEqual(float(nota.nota), 15.0)

    def test_guardar_vacio_elimina_nota(self):
        self.assertIsNotNone(self._nota(self.evaluacion.id))

        response = self._guardar({
            f'nota_{self.inscripcion.id}_{self.evaluacion.id}': ''
        })
        self.assertEqual(response.status_code, 200)

        db.session.expire_all()
        self.assertIsNone(self._nota(self.evaluacion.id))

    def test_guardar_clampea_valores_fuera_de_rango(self):
        evaluacion2 = Evaluacion(
            curso_id=self.curso.id,
            indicador_id=self.indicador.id,
            nombre_evaluacion="Examen Final",
            tipo_evaluacion="EF",
            peso=50.0
        )
        db.session.add(evaluacion2)
        db.session.commit()

        response = self._guardar({
            f'nota_{self.inscripcion.id}_{self.evaluacion.id}': '-3',
            f'nota_{self.inscripcion.id}_{evaluacion2.id}': '25'
        })
        self.assertEqual(response.status_code, 200)

        db.session.expire_all()
        self.assertEqual(float(self._nota(self.evaluacion.id).nota), 0.0)
        self.assertEqual(float(self._nota(evaluacion2.id).nota), 20.0)

    def test_guardar_ignora_evaluacion_de_otro_curso(self):
        curso_ajeno = Curso(
            codigo_curso="INF999",
            nombre_curso="Curso Ajeno",
            creditos=3,
            semestre="2026-1",
            ciclo_id=self.ciclo.id,
            docente_id=self.docente.id,
            activo=True
        )
        db.session.add(curso_ajeno)
        db.session.commit()

        evaluacion_ajena = Evaluacion(
            curso_id=curso_ajeno.id,
            nombre_evaluacion="Evaluación Ajena",
            tipo_evaluacion="PC",
            peso=100.0
        )
        db.session.add(evaluacion_ajena)
        db.session.commit()

        response = self._guardar({
            f'nota_{self.inscripcion.id}_{evaluacion_ajena.id}': '10.0'
        })
        self.assertEqual(response.status_code, 200)

        self.assertIsNone(Nota.query.filter_by(
            inscripcion_id=self.inscripcion.id,
            evaluacion_id=evaluacion_ajena.id
        ).first())

    def test_docente_no_puede_editar_curso_ajeno(self):
        curso_ajeno = Curso(
            codigo_curso="INF998",
            nombre_curso="Curso de Otro Docente",
            creditos=3,
            semestre="2026-1",
            ciclo_id=self.ciclo.id,
            docente_id=self.admin.id,
            activo=True
        )
        db.session.add(curso_ajeno)
        db.session.commit()

        response = self.client.post(
            f'/evaluaciones/curso/{curso_ajeno.id}/consolidado/guardar',
            data={}
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn('/evaluaciones', response.headers['Location'])
