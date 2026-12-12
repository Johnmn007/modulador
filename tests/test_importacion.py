# tests/test_importacion.py
import io
import re

from tests.test_base import BaseTestCase
from app.extensions import db
from app.models import Estudiante, Curso, Nota, Evaluacion


class TestImportacionDryRun(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.login("admin_test@test.com", "password123")

    def _post_archivo(self, url, contenido, nombre="datos.csv"):
        return self.client.post(
            url,
            data={"archivo": (io.BytesIO(contenido.encode("utf-8")), nombre)},
            content_type="multipart/form-data",
        )

    def _token(self, response):
        coincidencia = re.search(rb'name="token" value="([0-9a-f]{32})"', response.data)
        return coincidencia.group(1).decode() if coincidencia else None

    def test_preview_estudiantes_no_escribe(self):
        csv = (
            "codigo_estudiante,nombres,apellidos,email\n"
            "20269999,Ana,Torres,ana.torres@test.com\n"
        )
        respuesta = self._post_archivo(
            "/importacion/previsualizar/estudiantes", csv, "estudiantes.csv"
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertIn("Previsualización", respuesta.get_data(as_text=True))
        self.assertIn("Ana", respuesta.get_data(as_text=True))
        self.assertIsNone(
            Estudiante.query.filter_by(codigo_estudiante="20269999").first()
        )

        token = self._token(respuesta)
        self.assertIsNotNone(token)
        self.client.get(f"/importacion/descartar/{token}", follow_redirects=True)

    def test_confirmar_estudiantes_importa(self):
        csv = (
            "codigo_estudiante,nombres,apellidos,email\n"
            "20269999,Ana,Torres,ana.torres@test.com\n"
        )
        preview = self._post_archivo(
            "/importacion/previsualizar/estudiantes", csv, "estudiantes.csv"
        )
        token = self._token(preview)
        self.assertIsNotNone(token)

        respuesta = self.client.post(
            "/importacion/importar-estudiantes",
            data={"token": token},
            follow_redirects=True,
        )

        self.assertEqual(respuesta.status_code, 200)
        estudiante = Estudiante.query.filter_by(codigo_estudiante="20269999").first()
        self.assertIsNotNone(estudiante)
        self.assertEqual(estudiante.nombres, "Ana")

    def test_preview_cursos_no_escribe(self):
        csv = (
            "codigo_curso,nombre_curso,semestre,creditos\n"
            "INF202,Estructuras de Datos,2026-1,4\n"
        )
        respuesta = self._post_archivo(
            "/importacion/previsualizar/cursos", csv, "cursos.csv"
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertIn("Estructuras de Datos", respuesta.get_data(as_text=True))
        self.assertIsNone(
            Curso.query.filter_by(codigo_curso="INF202", ciclo_id=self.ciclo.id).first()
        )

        token = self._token(respuesta)
        self.client.get(f"/importacion/descartar/{token}", follow_redirects=True)

    def test_preview_notas_reporta_errores(self):
        total_antes = Nota.query.count()
        csv = (
            "codigo_estudiante,codigo_curso,nombre_evaluacion,nota\n"
            "NOEXISTE,INF101,Parcial 1,15\n"
        )
        respuesta = self._post_archivo(
            "/importacion/previsualizar/notas", csv, "notas.csv"
        )

        self.assertEqual(respuesta.status_code, 200)
        texto = respuesta.get_data(as_text=True)
        self.assertIn("no encontrado", texto)
        self.assertEqual(Nota.query.count(), total_antes)

        token = self._token(respuesta)
        self.client.get(f"/importacion/descartar/{token}", follow_redirects=True)

    def test_confirmar_notas_crea_registro(self):
        csv = (
            "codigo_estudiante,codigo_curso,nombre_evaluacion,nota\n"
            "20260001,INF101,Parcial 1,15.5\n"
        )
        preview = self._post_archivo(
            "/importacion/previsualizar/notas", csv, "notas.csv"
        )
        token = self._token(preview)
        self.assertIsNotNone(token)
        self.assertIsNone(
            Evaluacion.query.filter_by(
                curso_id=self.curso.id, nombre_evaluacion="Parcial 1"
            ).first()
        )

        respuesta = self.client.post(
            "/importacion/importar-notas",
            data={"token": token},
            follow_redirects=True,
        )

        self.assertEqual(respuesta.status_code, 200)
        evaluacion = Evaluacion.query.filter_by(
            curso_id=self.curso.id, nombre_evaluacion="Parcial 1"
        ).first()
        self.assertIsNotNone(evaluacion)
        nota = Nota.query.filter_by(
            inscripcion_id=self.inscripcion.id, evaluacion_id=evaluacion.id
        ).first()
        self.assertIsNotNone(nota)
        self.assertAlmostEqual(nota.nota, 15.5)

    def test_token_invalido_no_importa(self):
        total_antes = Estudiante.query.count()
        respuesta = self.client.post(
            "/importacion/importar-estudiantes",
            data={"token": "0" * 32},
            follow_redirects=True,
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertIn("expiró", respuesta.get_data(as_text=True))
        self.assertEqual(Estudiante.query.count(), total_antes)
