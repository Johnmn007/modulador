# app/modules/dashboard/routes.py
from flask import render_template, jsonify
from flask_login import login_required, current_user
from sqlalchemy import func, case, and_
from . import dashboard_bp
from app.models import (
    Estudiante, SeguimientoRiesgo, Curso, Inscripcion, Asistencia,
    Evaluacion, Nota
)
from app.extensions import db
from app.services.config_service import cargar_configuracion, get_ciclo_activo

@dashboard_bp.route('/')
@dashboard_bp.route('/index')
@login_required
def index():
    """Panel principal del dashboard"""
    config = cargar_configuracion()
    ciclo_activo = get_ciclo_activo()
    semestre_actual = ciclo_activo.codigo_ciclo if ciclo_activo else config.get('semestre_actual')

    total_estudiantes = Estudiante.query.filter_by(activo=True).count()
    if ciclo_activo:
        total_cursos = Curso.query.filter_by(activo=True, ciclo_id=ciclo_activo.id).count()
    else:
        total_cursos = Curso.query.filter_by(activo=True).count()

    riesgo_query = SeguimientoRiesgo.query
    if semestre_actual:
        riesgo_query = riesgo_query.filter(SeguimientoRiesgo.semestre == semestre_actual)
    estudiantes_riesgo = riesgo_query.filter(
        SeguimientoRiesgo.categoria_riesgo != 'SIN_RIESGO'
    ).count()

    estudiantes_con_seguimiento = 0
    ultima_evaluacion = None
    total_seguimientos = 0
    distribucion_riesgo = []
    tendencia_riesgo = {'SUBE': 0, 'ESTABLE': 0, 'BAJA': 0}

    if semestre_actual:
        estudiantes_con_seguimiento = db.session.query(
            func.count(func.distinct(SeguimientoRiesgo.estudiante_id))
        ).filter(SeguimientoRiesgo.semestre == semestre_actual).scalar() or 0
        ultima_evaluacion = db.session.query(
            func.max(SeguimientoRiesgo.fecha_evaluacion)
        ).filter(SeguimientoRiesgo.semestre == semestre_actual).scalar()

        filas_riesgo = db.session.query(
            SeguimientoRiesgo.categoria_riesgo,
            func.count(SeguimientoRiesgo.id)
        ).filter(
            SeguimientoRiesgo.semestre == semestre_actual
        ).group_by(SeguimientoRiesgo.categoria_riesgo).all()
        conteo_riesgo = {
            (categoria or 'SIN_RIESGO'): cantidad
            for categoria, cantidad in filas_riesgo
        }
        total_seguimientos = sum(conteo_riesgo.values())

        for categoria, etiqueta, clase in (
            ('ALERTA_ROJA', 'Alerta roja', 'danger'),
            ('ALERTA_AMARILLA', 'Alerta amarilla', 'warning'),
            ('SIN_RIESGO', 'Sin riesgo', 'success'),
        ):
            cantidad = conteo_riesgo.get(categoria, 0)
            distribucion_riesgo.append({
                'etiqueta': etiqueta,
                'cantidad': cantidad,
                'porcentaje': round(cantidad * 100 / total_seguimientos, 1) if total_seguimientos else 0,
                'clase': clase,
            })

        filas_tendencia = db.session.query(
            SeguimientoRiesgo.tendencia,
            func.count(SeguimientoRiesgo.id)
        ).filter(
            SeguimientoRiesgo.semestre == semestre_actual
        ).group_by(SeguimientoRiesgo.tendencia).all()
        for tendencia, cantidad in filas_tendencia:
            if tendencia in tendencia_riesgo:
                tendencia_riesgo[tendencia] = cantidad

    consulta_asistencia = db.session.query(
        func.count(Asistencia.id),
        func.sum(case((Asistencia.presente.is_(True), 1), else_=0)),
        func.sum(case((and_(
            Asistencia.presente.is_(False),
            Asistencia.justificado.is_(True)
        ), 1), else_=0)),
    ).select_from(Asistencia).join(
        Inscripcion, Asistencia.inscripcion_id == Inscripcion.id
    ).join(
        Curso, Inscripcion.curso_id == Curso.id
    ).filter(Asistencia.es_institucional.is_(False))
    if ciclo_activo:
        consulta_asistencia = consulta_asistencia.filter(Curso.ciclo_id == ciclo_activo.id)

    total_asistencias, presentes, justificados = consulta_asistencia.one()
    total_asistencias = total_asistencias or 0
    presentes = presentes or 0
    justificados = justificados or 0
    ausentes = max(total_asistencias - presentes - justificados, 0)
    asistencia_resumen = {
        'total': total_asistencias,
        'presentes': presentes,
        'justificados': justificados,
        'ausentes': ausentes,
        'porcentaje_presente': round(presentes * 100 / total_asistencias, 1) if total_asistencias else 0,
        'porcentaje_justificado': round(justificados * 100 / total_asistencias, 1) if total_asistencias else 0,
        'porcentaje_ausente': round(ausentes * 100 / total_asistencias, 1) if total_asistencias else 0,
    }

    nota_minima = float(config.get('nota_minima_aprobatoria') or 10.5)
    consulta_notas = db.session.query(
        func.avg(Nota.nota),
        func.count(Nota.id),
        func.sum(case((Nota.nota >= nota_minima, 1), else_=0)),
    ).select_from(Nota).join(
        Evaluacion, Nota.evaluacion_id == Evaluacion.id
    ).join(
        Curso, Evaluacion.curso_id == Curso.id
    )
    if ciclo_activo:
        consulta_notas = consulta_notas.filter(Curso.ciclo_id == ciclo_activo.id)

    promedio_general, total_notas, notas_aprobadas = consulta_notas.one()
    promedio_general = round(float(promedio_general), 2) if promedio_general is not None else 0.0
    total_notas = total_notas or 0
    notas_aprobadas = notas_aprobadas or 0
    porcentaje_aprobadas = round(notas_aprobadas * 100 / total_notas, 1) if total_notas else 0

    consulta_top = db.session.query(
        Curso.codigo_curso,
        Curso.nombre_curso,
        func.avg(Nota.nota).label('promedio'),
        func.count(func.distinct(Nota.inscripcion_id)).label('estudiantes'),
    ).select_from(Curso).join(
        Evaluacion, Evaluacion.curso_id == Curso.id
    ).join(
        Nota, Nota.evaluacion_id == Evaluacion.id
    ).filter(Curso.activo.is_(True), Nota.nota.isnot(None))
    if ciclo_activo:
        consulta_top = consulta_top.filter(Curso.ciclo_id == ciclo_activo.id)
    filas_top = consulta_top.group_by(
        Curso.id, Curso.codigo_curso, Curso.nombre_curso
    ).order_by(func.avg(Nota.nota).asc()).limit(5).all()
    top_cursos = [
        {
            'codigo': codigo,
            'nombre': nombre,
            'promedio': round(float(promedio), 2),
            'estudiantes': estudiantes,
        }
        for codigo, nombre, promedio, estudiantes in filas_top
    ]

    q_estudiantes_ciclo = db.session.query(
        func.count(func.distinct(Inscripcion.estudiante_id))
    ).select_from(Inscripcion).join(Curso, Inscripcion.curso_id == Curso.id)
    q_estudiantes_con_notas = db.session.query(
        func.count(func.distinct(Inscripcion.estudiante_id))
    ).select_from(Inscripcion).join(
        Curso, Inscripcion.curso_id == Curso.id
    ).join(
        Evaluacion, Evaluacion.curso_id == Curso.id
    ).join(
        Nota, and_(
            Nota.inscripcion_id == Inscripcion.id,
            Nota.evaluacion_id == Evaluacion.id
        )
    )
    q_cursos_sin_evaluaciones = db.session.query(
        func.count(Curso.id)
    ).select_from(Curso).outerjoin(
        Evaluacion, Evaluacion.curso_id == Curso.id
    ).filter(Curso.activo.is_(True), Evaluacion.id.is_(None))
    q_evaluaciones_sin_notas = db.session.query(
        func.count(Evaluacion.id)
    ).select_from(Evaluacion).join(
        Curso, Evaluacion.curso_id == Curso.id
    ).outerjoin(
        Nota, Nota.evaluacion_id == Evaluacion.id
    ).filter(Nota.id.is_(None))
    if ciclo_activo:
        q_estudiantes_ciclo = q_estudiantes_ciclo.filter(Curso.ciclo_id == ciclo_activo.id)
        q_estudiantes_con_notas = q_estudiantes_con_notas.filter(Curso.ciclo_id == ciclo_activo.id)
        q_cursos_sin_evaluaciones = q_cursos_sin_evaluaciones.filter(Curso.ciclo_id == ciclo_activo.id)
        q_evaluaciones_sin_notas = q_evaluaciones_sin_notas.filter(Curso.ciclo_id == ciclo_activo.id)

    estudiantes_con_notas = q_estudiantes_con_notas.scalar() or 0
    total_estudiantes_ciclo = q_estudiantes_ciclo.scalar() or 0
    cobertura = {
        'estudiantes_sin_notas': max(total_estudiantes_ciclo - estudiantes_con_notas, 0),
        'cursos_sin_evaluaciones': q_cursos_sin_evaluaciones.scalar() or 0,
        'evaluaciones_sin_notas': q_evaluaciones_sin_notas.scalar() or 0,
    }

    porcentaje_cobertura = (
        round(estudiantes_con_seguimiento * 100 / total_estudiantes, 1)
        if total_estudiantes else 0
    )
    porcentaje_riesgo = (
        round(estudiantes_riesgo * 100 / estudiantes_con_seguimiento, 1)
        if estudiantes_con_seguimiento else 0
    )
    estudiantes_sin_seguimiento = max(total_estudiantes - estudiantes_con_seguimiento, 0)

    return render_template('dashboard/index.html',
                         total_estudiantes=total_estudiantes,
                         total_cursos=total_cursos,
                         estudiantes_riesgo=estudiantes_riesgo,
                         estudiantes_con_seguimiento=estudiantes_con_seguimiento,
                         ultima_evaluacion=ultima_evaluacion,
                         semestre_actual=semestre_actual,
                         usuario_actual=current_user,
                         config=config,
                         total_seguimientos=total_seguimientos,
                         distribucion_riesgo=distribucion_riesgo,
                         tendencia_riesgo=tendencia_riesgo,
                         asistencia_resumen=asistencia_resumen,
                         promedio_general=promedio_general,
                         total_notas=total_notas,
                         porcentaje_aprobadas=porcentaje_aprobadas,
                         nota_minima=nota_minima,
                         top_cursos=top_cursos,
                         cobertura=cobertura,
                         porcentaje_riesgo=porcentaje_riesgo)

@dashboard_bp.route('/estadisticas')
@login_required
def estadisticas():
    """Endpoint para estadísticas en JSON (para gráficos)"""
    try:
        # Conteo por categoría de riesgo
        categorias_riesgo = db.session.query(
            SeguimientoRiesgo.categoria_riesgo,
            db.func.count(SeguimientoRiesgo.id)
        ).group_by(SeguimientoRiesgo.categoria_riesgo).all()
        
        estadisticas = {
            'categorias_riesgo': {
                categoria: cantidad for categoria, cantidad in categorias_riesgo
            },
            'total_estudiantes': Estudiante.query.filter_by(activo=True).count(),
            'total_cursos_activos': Curso.query.filter_by(activo=True).count()
        }
        
        return jsonify(estadisticas)
    
    except Exception as e:
        return jsonify({'error': 'Error al cargar las estadísticas'}), 500