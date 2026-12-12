from tests.test_base import BaseTestCase
from app.extensions import db
from app.models import Curso, Inscripcion


class TestMatriculaMasivaPreview(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.curso2 = Curso(
            codigo_curso="INF102",
            nombre_curso="Algoritmos y Estructuras de Datos",
            creditos=4,
            semestre="2026-1",
            ciclo_id=self.ciclo.id,
            docente_id=self.docente.id,
            activo=True
        )
        db.session.add(self.curso2)
        db.session.commit()
        self.login("admin_test@test.com", "password123")

    def _preview_data(self):
        return {
            'semestre': '2026-1',
            'grupo_estudiantes': 'todos',
            'fecha_inscripcion': '2026-03-16',
            'estado': 'ACTIVO',
        }

    def test_formulario_matricula_renderiza(self):
        response = self.client.get('/inscripciones/matricula-masiva')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Previsualizar Matrícula'.encode('utf-8'), response.data)

    def test_preview_no_escribe_en_base_de_datos(self):
        total_antes = Inscripcion.query.count()

        response = self.client.post('/inscripciones/matricula-masiva', data=self._preview_data())

        self.assertEqual(response.status_code, 200)
        self.assertIn('Previsualizar Matrícula Masiva'.encode('utf-8'), response.data)
        self.assertIn(self.curso2.nombre_curso.encode('utf-8'), response.data)
        self.assertEqual(Inscripcion.query.count(), total_antes)

    def test_confirmar_crea_nuevas_y_actualiza_existentes(self):
        response = self.client.post('/inscripciones/matricula-masiva/confirmar', data={
            **self._preview_data(),
            'cursos': [self.curso.id, self.curso2.id],
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)

        inscripciones = Inscripcion.query.filter_by(estudiante_id=self.estudiante.id).all()
        cursos_inscritos = {ins.curso_id for ins in inscripciones}
        self.assertEqual(cursos_inscritos, {self.curso.id, self.curso2.id})
        self.assertEqual(len(inscripciones), 2)
        self.assertTrue(all(ins.estado == 'ACTIVO' for ins in inscripciones))

    def test_confirmar_sin_cursos_no_modifica_nada(self):
        total_antes = Inscripcion.query.count()

        response = self.client.post('/inscripciones/matricula-masiva/confirmar', data=self._preview_data())

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Inscripcion.query.count(), total_antes)

    def test_confirmar_ignora_curso_de_otro_nivel(self):
        curso_otro_nivel = Curso(
            codigo_curso="INF201",
            nombre_curso="Base de Datos",
            creditos=4,
            semestre="2026-2",
            ciclo_id=self.ciclo.id,
            docente_id=self.docente.id,
            activo=True
        )
        db.session.add(curso_otro_nivel)
        db.session.commit()
        total_antes = Inscripcion.query.count()

        response = self.client.post('/inscripciones/matricula-masiva/confirmar', data={
            **self._preview_data(),
            'cursos': [curso_otro_nivel.id],
        })

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Inscripcion.query.count(), total_antes)
