# reportes/routes.py - VERSIÓN COMPLETAMENTE CORREGIDA
import os
import pdfkit
from datetime import datetime
import tempfile
import platform
from flask import render_template, request, jsonify, flash, redirect, url_for, send_file
from flask_login import login_required, current_user
from . import reportes_bp
from app.services.report_generator import ReportGenerator
from app.services.config_service import cargar_configuracion
from app.services.logger import app_logger
from app.models import Reporte, Estudiante, Curso, Inscripcion
from app.extensions import db
from app.decorators import curso_pertenece_al_usuario

def get_pdf_config():
    """Configuración portable para pdfkit en diferentes sistemas"""
    try:
        # Detectar sistema operativo
        if platform.system() == "Windows":
            # Rutas comunes en Windows
            possible_paths = [
                r'C:\Program Files\wkhtmltopdf\bin\wkhtmltopdf.exe',
                r'C:\Program Files (x86)\wkhtmltopdf\bin\wkhtmltopdf.exe',
                'wkhtmltopdf.exe'  # Si está en el PATH
            ]
        else:
            # Linux/Mac
            possible_paths = [
                '/usr/bin/wkhtmltopdf',
                '/usr/local/bin/wkhtmltopdf',
                'wkhtmltopdf'
            ]
        
        # Buscar wkhtmltopdf
        for path in possible_paths:
            if os.path.exists(path):
                return pdfkit.configuration(wkhtmltopdf=path)
        
        # Si no se encuentra, usar None (asume que está en PATH)
        return pdfkit.configuration()
        
    except Exception:
        return pdfkit.configuration()
    
    
@reportes_bp.route('/')
@login_required
def index():
    """Panel principal de reportes"""
    return render_template('reportes/index.html')


@reportes_bp.route('/individual')
@login_required
def individual():
    """Reporte individual de estudiantes"""
    from app.services.config_service import get_ciclo_activo
    ciclo_activo = get_ciclo_activo()
    
    # Docentes y coordinadores solo ven estudiantes de sus cursos en el ciclo activo
    if current_user.rol in ('docente', 'coordinador'):
        query = db.session.query(Inscripcion.estudiante_id).join(Curso).filter(
            Curso.docente_id == current_user.id
        )
        if ciclo_activo:
            query = query.filter(Curso.ciclo_id == ciclo_activo.id)
        estudiantes_ids = query.distinct().subquery()
        estudiantes = Estudiante.query.filter(
            Estudiante.activo == True,
            Estudiante.id.in_(estudiantes_ids)
        ).order_by(Estudiante.apellidos, Estudiante.nombres).all()
    else:
        if ciclo_activo:
            estudiantes_ids = db.session.query(Inscripcion.estudiante_id).join(Curso).filter(
                Curso.ciclo_id == ciclo_activo.id
            ).distinct().subquery()
            estudiantes = Estudiante.query.filter(
                Estudiante.activo == True,
                Estudiante.id.in_(estudiantes_ids)
            ).order_by(Estudiante.apellidos, Estudiante.nombres).all()
        else:
            estudiantes = Estudiante.query.filter_by(activo=True).order_by(Estudiante.apellidos, Estudiante.nombres).all()
    
    config = cargar_configuracion()
    return render_template('reportes/individual.html', estudiantes=estudiantes, config=config, ciclo_activo=ciclo_activo)

@reportes_bp.route('/general')
@login_required
def general():
    """Reporte general de riesgo"""
    config = cargar_configuracion()
    return render_template('reportes/general.html', config=config)

@reportes_bp.route('/generar-general', methods=['POST'])
@login_required
def generar_general():
    """Generar reporte general de riesgo"""
    try:
        semestre = request.form.get('semestre')
        categoria = request.form.get('categoria', 'TODOS')
        formato = request.form.get('formato', 'html')
        
        generator = ReportGenerator()
        resultado = generator.generar_reporte_riesgo_general(semestre, categoria)
        
        reporte = Reporte(
            tipo_reporte='GENERAL_RIESGO',
            titulo=f'Reporte General de Riesgo - {semestre}',
            descripcion=f'Resumen de riesgo para la categoría {categoria}',
            parametros={'semestre': semestre, 'categoria': categoria, 'formato': formato},
            contenido=resultado['html'],
            usuario_id=current_user.id
        )
        db.session.add(reporte)
        db.session.commit()
        
        if formato == 'pdf':
            try:
                config = get_pdf_config()
                options = {'page-size': 'A4', 'encoding': "UTF-8"}
                pdf = pdfkit.from_string(resultado['html'], False, configuration=config, options=options)
                filename = f"reporte_general_{datetime.now().strftime('%Y%m%d')}.pdf"
                temp = tempfile.NamedTemporaryFile(delete=False, suffix='.pdf')
                temp.write(pdf)
                temp.close()
                response = send_file(temp.name, as_attachment=True, download_name=filename)
                return response
            except Exception as e:
                flash(f'Error al generar PDF: {str(e)}', 'warning')
                return resultado['html']
        
        return render_template('reportes/vista_previa.html', 
                             contenido=resultado['html'],
                             titulo=reporte.titulo,
                             reporte_id=reporte.id,
                             datetime=datetime)
    except Exception as e:
        db.session.rollback()
        flash(f'Error generando reporte: {str(e)}', 'danger')
        return redirect(url_for('reportes.general'))

@reportes_bp.route('/generar-individual', methods=['POST'])
@login_required
def generar_individual():
    """Generar reporte individual"""
    try:
        estudiante_id = request.form.get('estudiante_id')
        semestre = request.form.get('semestre')
        formato = request.form.get('formato', 'html')
        
        generator = ReportGenerator()
        resultado = generator.generar_reporte_riesgo_individual(estudiante_id, semestre)
        
        # Guardar en base de datos
        reporte = Reporte(
            tipo_reporte='INDIVIDUAL_RIESGO',
            titulo=f'Reporte de Riesgo - {resultado["estudiante"].apellidos} {resultado["estudiante"].nombres}',
            descripcion=f'Reporte individual de riesgo académico para el semestre {semestre}',
            parametros={
                'estudiante_id': estudiante_id,
                'semestre': semestre,
                'formato': formato
            },
            contenido=resultado['html'],
            usuario_id=current_user.id
        )
        db.session.add(reporte)
        db.session.commit()
        
        if formato == 'pdf':
            try:
                config = get_pdf_config()
                options = {
                    'page-size': 'A4',
                    'margin-top': '.5in',
                    'margin-right': '1.0in',
                    'margin-bottom': '1.0in',
                    'margin-left': '1.0in',
                    'encoding': "UTF-8"
                }
                pdf = pdfkit.from_string(resultado['html'], False, configuration=config, options=options)
                filename = f"reporte_riesgo_{estudiante_id}_{datetime.now().strftime('%Y%m%d')}.pdf"
                temp = tempfile.NamedTemporaryFile(delete=False, suffix='.pdf')
                temp.write(pdf)
                temp.close()
                response = send_file(temp.name, as_attachment=True, download_name=filename)
                return response
            except Exception as e:
                flash('Ocurrió un error al generar el PDF. Intente de nuevo.', 'warning')
                return resultado['html']
        
        return render_template('reportes/vista_previa.html', 
                             contenido=resultado['html'],
                             titulo=reporte.titulo,
                             reporte_id=reporte.id,
                             datetime=datetime)
    
    except Exception as e:
        db.session.rollback()
        flash('Ocurrió un error al generar el reporte. Intente de nuevo.', 'danger')
        return redirect(url_for('reportes.individual'))

@reportes_bp.route('/asistencias')
@login_required
def asistencias_index():
    """Pantalla inicial de reportes de asistencia"""
    from app.services.config_service import get_ciclo_activo
    from app.models import Ciclo

    ciclo_activo = get_ciclo_activo()
    filtro_ciclo_id = request.args.get('filtro_ciclo_id', type=int)
    ciclos = Ciclo.query.order_by(Ciclo.fecha_inicio.desc()).all() if current_user.rol == 'administrador' else []

    # Determinar ciclo objetivo:
    # 1. Si admin especificó ciclo explícito (!= -1), usarlo.
    # 2. Si admin especificó -1 (todos los ciclos), no filtrar por ciclo (mostrar histórico completo).
    # 3. Por defecto (tanto admin como docentes/coordinadores), usar ciclo activo.
    if current_user.rol == 'administrador' and filtro_ciclo_id is not None:
        if filtro_ciclo_id != -1:
            target_ciclo_id = filtro_ciclo_id
        else:
            target_ciclo_id = None
    else:
        target_ciclo_id = ciclo_activo.id if ciclo_activo else None

    # Docentes y coordinadores solo ven sus cursos
    if current_user.rol in ('docente', 'coordinador'):
        cursos_query = Curso.query.filter_by(activo=True, docente_id=current_user.id)
        if target_ciclo_id:
            cursos_query = cursos_query.filter_by(ciclo_id=target_ciclo_id)
        cursos = cursos_query.order_by(Curso.semestre, Curso.nombre_curso).all()

        estudiantes_ids_query = db.session.query(Inscripcion.estudiante_id).join(Curso).filter(
            Curso.docente_id == current_user.id
        )
        if target_ciclo_id:
            estudiantes_ids_query = estudiantes_ids_query.filter(Curso.ciclo_id == target_ciclo_id)
        estudiantes_ids = estudiantes_ids_query.distinct().subquery()

        estudiantes = Estudiante.query.filter(
            Estudiante.activo == True,
            Estudiante.id.in_(estudiantes_ids)
        ).order_by(Estudiante.apellidos, Estudiante.nombres).all()
    else:
        cursos_query = Curso.query.filter_by(activo=True)
        if target_ciclo_id:
            cursos_query = cursos_query.filter_by(ciclo_id=target_ciclo_id)
        cursos = cursos_query.order_by(Curso.semestre, Curso.nombre_curso).all()

        if target_ciclo_id:
            estudiantes_ids = db.session.query(Inscripcion.estudiante_id).join(Curso).filter(
                Curso.ciclo_id == target_ciclo_id
            ).distinct().subquery()
            estudiantes = Estudiante.query.filter(
                Estudiante.activo == True,
                Estudiante.id.in_(estudiantes_ids)
            ).order_by(Estudiante.apellidos, Estudiante.nombres).all()
        else:
            estudiantes = Estudiante.query.filter_by(activo=True).order_by(Estudiante.apellidos, Estudiante.nombres).all()
    
    config = cargar_configuracion()
    return render_template(
        'reportes/asistencias_filter.html',
        cursos=cursos,
        estudiantes=estudiantes,
        config=config,
        ciclos=ciclos,
        ciclo_activo=ciclo_activo,
        filtro_ciclo_id=filtro_ciclo_id,
        target_ciclo_id=target_ciclo_id
    )

@reportes_bp.route('/asistencias/grupal', methods=['POST'])
@login_required
def generar_asistencia_grupal():
    """Genera reporte de asistencia grupal (matriz)"""
    try:
        curso_id = request.form.get('curso_id', type=int)
        formato = request.form.get('formato', 'html')
        
        # Verificar pertenencia del curso (docentes y coordinadores)
        if current_user.rol in ('docente', 'coordinador'):
            curso = Curso.query.get(curso_id)
            if not curso or not curso_pertenece_al_usuario(curso):
                flash('No tiene permisos para generar reportes de este curso', 'danger')
                return redirect(url_for('reportes.asistencias_index'))
        
        generator = ReportGenerator()
        resultado = generator.generar_reporte_asistencia_curso(curso_id)
        
        reporte = Reporte(
            tipo_reporte='GRUPAL_ASISTENCIA',
            titulo=f'Reporte Asistencia - {resultado["curso"].nombre_curso}',
            descripcion=f'Matriz de asistencia completa del curso',
            parametros={'curso_id': curso_id, 'formato': formato},
            contenido=resultado['html'],
            usuario_id=current_user.id
        )
        db.session.add(reporte)
        db.session.commit()
        
        if formato == 'pdf':
            try:
                config = get_pdf_config()
                options = {
                    'page-size': 'A4',
                    'orientation': 'Landscape',
                    'margin-top': '.5in',
                    'margin-right': '.5in',
                    'margin-bottom': '.5in',
                    'margin-left': '.5in',
                    'encoding': "UTF-8"
                }
                pdf = pdfkit.from_string(resultado['html'], False, configuration=config, options=options)
                filename = f"asistencia_{resultado['curso'].codigo_curso}_{datetime.now().strftime('%Y%m%d')}.pdf"
                temp = tempfile.NamedTemporaryFile(delete=False, suffix='.pdf')
                temp.write(pdf)
                temp.close()
                response = send_file(temp.name, as_attachment=True, download_name=filename)
                return response
            except Exception as e:
                flash('Ocurrió un error al generar el PDF. Intente de nuevo.', 'warning')
                return resultado['html']
        
        return render_template('reportes/vista_previa.html', 
                             contenido=resultado['html'],
                             titulo=reporte.titulo,
                             reporte_id=reporte.id,
                             reporte=reporte,
                             datetime=datetime)
    except Exception as e:
        db.session.rollback()
        flash('Ocurrió un error al generar el reporte. Intente de nuevo.', 'danger')
        return redirect(url_for('reportes.asistencias_index'))

# --- RUTAS DE REPORTES DE CALIFICACIONES Y NOTAS ---

@reportes_bp.route('/notas')
@login_required
def notas_index():
    """Pantalla inicial de reportes de calificaciones y actas consolidadas"""
    from app.services.config_service import get_ciclo_activo
    from app.models import Ciclo

    ciclo_activo = get_ciclo_activo()
    filtro_ciclo_id = request.args.get('filtro_ciclo_id', type=int)
    ciclos = Ciclo.query.order_by(Ciclo.fecha_inicio.desc()).all() if current_user.rol == 'administrador' else []

    if current_user.rol == 'administrador' and filtro_ciclo_id is not None:
        if filtro_ciclo_id != -1:
            target_ciclo_id = filtro_ciclo_id
        else:
            target_ciclo_id = None
    else:
        target_ciclo_id = ciclo_activo.id if ciclo_activo else None

    # Docentes y coordinadores solo ven sus cursos
    if current_user.rol in ('docente', 'coordinador'):
        cursos_query = Curso.query.filter_by(activo=True, docente_id=current_user.id)
        if target_ciclo_id:
            cursos_query = cursos_query.filter_by(ciclo_id=target_ciclo_id)
        cursos = cursos_query.order_by(Curso.semestre, Curso.nombre_curso).all()

        estudiantes_ids_query = db.session.query(Inscripcion.estudiante_id).join(Curso).filter(
            Curso.docente_id == current_user.id
        )
        if target_ciclo_id:
            estudiantes_ids_query = estudiantes_ids_query.filter(Curso.ciclo_id == target_ciclo_id)
        estudiantes_ids = estudiantes_ids_query.distinct().subquery()

        estudiantes = Estudiante.query.filter(
            Estudiante.activo == True,
            Estudiante.id.in_(estudiantes_ids)
        ).order_by(Estudiante.apellidos, Estudiante.nombres).all()
    else:
        cursos_query = Curso.query.filter_by(activo=True)
        if target_ciclo_id:
            cursos_query = cursos_query.filter_by(ciclo_id=target_ciclo_id)
        cursos = cursos_query.order_by(Curso.semestre, Curso.nombre_curso).all()

        if target_ciclo_id:
            estudiantes_ids = db.session.query(Inscripcion.estudiante_id).join(Curso).filter(
                Curso.ciclo_id == target_ciclo_id
            ).distinct().subquery()
            estudiantes = Estudiante.query.filter(
                Estudiante.activo == True,
                Estudiante.id.in_(estudiantes_ids)
            ).order_by(Estudiante.apellidos, Estudiante.nombres).all()
        else:
            estudiantes = Estudiante.query.filter_by(activo=True).order_by(Estudiante.apellidos, Estudiante.nombres).all()
    
    config = cargar_configuracion()
    return render_template(
        'reportes/notas_filter.html',
        cursos=cursos,
        estudiantes=estudiantes,
        config=config,
        ciclos=ciclos,
        ciclo_activo=ciclo_activo,
        filtro_ciclo_id=filtro_ciclo_id,
        target_ciclo_id=target_ciclo_id
    )

def _parse_redondear_flag():
    val = request.args.get('redondear') or request.form.get('redondear') or '0'
    return str(val).strip().lower() in ('1', 'true', 'si', 'yes')


def _enviar_excel_notas_curso(generator, resultado, redondear=False):
    excel_buffer = generator.generar_excel_notas_curso(resultado, redondear=redondear)
    sufijo = "_redondeado" if redondear else ""
    filename = f"consolidado_notas_{resultado['curso'].codigo_curso}{sufijo}_{datetime.now().strftime('%Y%m%d')}.xlsx"
    return send_file(
        excel_buffer,
        as_attachment=True,
        download_name=filename,
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )


def _enviar_pdf_notas_curso(generator, resultado, redondear=False):
    import io
    sufijo = "_redondeado" if redondear else ""
    filename = f"acta_notas_{resultado['curso'].codigo_curso}{sufijo}_{datetime.now().strftime('%Y%m%d')}.pdf"
    try:
        config = get_pdf_config()
        options = {
            'page-size': 'A4',
            'orientation': 'Landscape',
            'margin-top': '.4in',
            'margin-right': '.4in',
            'margin-bottom': '.4in',
            'margin-left': '.4in',
            'encoding': "UTF-8"
        }
        pdf_bytes = pdfkit.from_string(resultado['html'], False, configuration=config, options=options)
        return send_file(
            io.BytesIO(pdf_bytes),
            as_attachment=True,
            download_name=filename,
            mimetype='application/pdf'
        )
    except Exception as e:
        app_logger.info(f"wkhtmltopdf no disponible o falló ({str(e)}); usando generador ReportLab nativo.")
        pdf_buffer = generator.generar_pdf_notas_curso(resultado, redondear=redondear)
        return send_file(
            pdf_buffer,
            as_attachment=True,
            download_name=filename,
            mimetype='application/pdf'
        )


@reportes_bp.route('/notas/curso', methods=['POST'])
@login_required
def generar_notas_curso():
    """Genera acta oficial consolidada de calificaciones de un curso"""
    try:
        curso_id = request.form.get('curso_id', type=int)
        formato = request.form.get('formato', 'html')
        
        # Verificar pertenencia del curso para docentes y coordinadores
        if current_user.rol in ('docente', 'coordinador'):
            curso = Curso.query.get(curso_id)
            if not curso or not curso_pertenece_al_usuario(curso):
                flash('No tiene permisos para generar reportes de este curso', 'danger')
                return redirect(url_for('reportes.notas_index'))
        
        redondear = _parse_redondear_flag()
        generator = ReportGenerator()
        resultado = generator.generar_reporte_notas_curso(
            curso_id, redondear=redondear, para_pdf=(formato == 'pdf')
        )
        
        reporte = Reporte(
            tipo_reporte='CURSO_NOTAS',
            titulo=f'Acta Calificaciones - {resultado["curso"].nombre_curso}',
            descripcion=f'Acta consolidada oficial de notas con ponderaciones y condición',
            parametros={'curso_id': curso_id, 'formato': formato},
            contenido=resultado['html'],
            usuario_id=current_user.id
        )
        db.session.add(reporte)
        db.session.commit()
        
        if formato == 'excel':
            try:
                return _enviar_excel_notas_curso(generator, resultado, redondear=redondear)
            except Exception as e:
                app_logger.error(f"Error generando Excel de notas de curso: {str(e)}")
                flash('Ocurrió un error al generar el archivo Excel. Mostrando vista previa web.', 'warning')
                return render_template('reportes/vista_previa.html',
                                     contenido=resultado['html'],
                                     titulo=reporte.titulo,
                                     reporte_id=reporte.id,
                                     reporte=reporte,
                                     curso_id=curso_id,
                                     datetime=datetime)

        if formato == 'pdf':
            try:
                return _enviar_pdf_notas_curso(generator, resultado, redondear=redondear)
            except Exception as e:
                app_logger.error(f"Error generando PDF de notas de curso: {str(e)}")
                flash('Ocurrió un error al generar el PDF. Mostrando vista interactiva.', 'warning')
                return render_template('reportes/vista_previa.html',
                                     contenido=resultado['html'],
                                     titulo=reporte.titulo,
                                     reporte_id=reporte.id,
                                     reporte=reporte,
                                     curso_id=curso_id,
                                     datetime=datetime)
        
        return render_template('reportes/vista_previa.html', 
                             contenido=resultado['html'],
                             titulo=reporte.titulo,
                             reporte_id=reporte.id,
                             reporte=reporte,
                             curso_id=curso_id,
                             datetime=datetime)
    except Exception as e:
        db.session.rollback()
        app_logger.error(f"Error generando acta de curso: {str(e)}")
        flash('Ocurrió un error al generar el reporte de calificaciones.', 'danger')
        return redirect(url_for('reportes.notas_index'))

@reportes_bp.route('/notas/curso/<int:curso_id>/excel')
@login_required
def descargar_excel_curso(curso_id):
    """Descarga directa del consolidado de notas de un curso en formato Excel (.xlsx)"""
    try:
        # Verificar pertenencia del curso para docentes y coordinadores
        if current_user.rol in ('docente', 'coordinador'):
            curso = Curso.query.get(curso_id)
            if not curso or not curso_pertenece_al_usuario(curso):
                flash('No tiene permisos para descargar el reporte de este curso', 'danger')
                return redirect(url_for('reportes.notas_index'))
        
        generator = ReportGenerator()
        resultado = generator.generar_reporte_notas_curso(curso_id)
        return _enviar_excel_notas_curso(generator, resultado, redondear=_parse_redondear_flag())
    except Exception as e:
        app_logger.error(f"Error descargando Excel de notas de curso {curso_id}: {str(e)}")
        flash('Ocurrió un error al generar el consolidado en Excel.', 'danger')
        return redirect(url_for('reportes.notas_index'))

@reportes_bp.route('/notas/curso/<int:curso_id>/pdf')
@login_required
def descargar_pdf_curso(curso_id):
    """Descarga directa del acta consolidada de notas de un curso en formato PDF"""
    try:
        if current_user.rol in ('docente', 'coordinador'):
            curso = Curso.query.get(curso_id)
            if not curso or not curso_pertenece_al_usuario(curso):
                flash('No tiene permisos para descargar el reporte de este curso', 'danger')
                return redirect(url_for('reportes.notas_index'))

        redondear = _parse_redondear_flag()
        generator = ReportGenerator()
        resultado = generator.generar_reporte_notas_curso(curso_id, redondear=redondear, para_pdf=True)
        return _enviar_pdf_notas_curso(generator, resultado, redondear=redondear)
    except Exception as e:
        app_logger.error(f"Error descargando PDF de notas de curso {curso_id}: {str(e)}")
        flash('Ocurrió un error al generar el acta en PDF.', 'danger')
        return redirect(url_for('reportes.notas_index'))

@reportes_bp.route('/notas/boleta', methods=['POST'])
@login_required
def generar_boleta_estudiante():
    """Genera boleta oficial de calificaciones de un estudiante"""
    try:
        estudiante_id = request.form.get('estudiante_id', type=int)
        semestre = request.form.get('semestre')
        formato = request.form.get('formato', 'html')
        
        # Validar permisos si es docente
        if current_user.rol in ('docente', 'coordinador'):
            inscrito_con_docente = db.session.query(Inscripcion).join(Curso).filter(
                Inscripcion.estudiante_id == estudiante_id,
                Curso.docente_id == current_user.id
            ).first()
            if not inscrito_con_docente and current_user.rol != 'administrador':
                flash('No tiene permisos para ver las calificaciones de este estudiante', 'danger')
                return redirect(url_for('reportes.notas_index'))
        
        generator = ReportGenerator()
        resultado = generator.generar_reporte_boleta_estudiante(estudiante_id, semestre)
        
        reporte = Reporte(
            tipo_reporte='BOLETA_NOTAS',
            titulo=f'Boleta de Notas - {resultado["estudiante"].apellidos} {resultado["estudiante"].nombres}',
            descripcion=f'Boleta oficial semestral de calificaciones para el periodo {semestre}',
            parametros={'estudiante_id': estudiante_id, 'semestre': semestre, 'formato': formato},
            contenido=resultado['html'],
            usuario_id=current_user.id
        )
        db.session.add(reporte)
        db.session.commit()
        
        if formato == 'pdf':
            try:
                config = get_pdf_config()
                options = {
                    'page-size': 'A4',
                    'orientation': 'Portrait',
                    'margin-top': '.5in',
                    'margin-right': '.6in',
                    'margin-bottom': '.5in',
                    'margin-left': '.6in',
                    'encoding': "UTF-8"
                }
                pdf = pdfkit.from_string(resultado['html'], False, configuration=config, options=options)
                filename = f"boleta_notas_{resultado['estudiante'].codigo_estudiante}_{datetime.now().strftime('%Y%m%d')}.pdf"
                temp = tempfile.NamedTemporaryFile(delete=False, suffix='.pdf')
                temp.write(pdf)
                temp.close()
                return send_file(temp.name, as_attachment=True, download_name=filename)
            except Exception as e:
                app_logger.warning(f"Error generando PDF de boleta: {str(e)}")
                flash('Ocurrió un error al generar el PDF. Mostrando vista interactiva.', 'warning')
                return resultado['html']
        
        return render_template('reportes/vista_previa.html', 
                             contenido=resultado['html'],
                             titulo=reporte.titulo,
                             reporte_id=reporte.id,
                             reporte=reporte,
                             datetime=datetime)
    except Exception as e:
        db.session.rollback()
        app_logger.error(f"Error generando boleta de estudiante: {str(e)}")
        flash('Ocurrió un error al generar la boleta de calificaciones.', 'danger')
        return redirect(url_for('reportes.notas_index'))

@reportes_bp.route('/historial')
@login_required
def historial():
    """Historial de reportes generados"""
    page = request.args.get('page', 1, type=int)
    per_page = 10
    reportes = Reporte.query.filter_by(usuario_id=current_user.id).order_by(
        Reporte.fecha_generacion.desc()
    ).paginate(page=page, per_page=per_page, error_out=False)
    return render_template('reportes/historial.html', reportes=reportes)

@reportes_bp.route('/descargar/<int:reporte_id>')
@login_required
def descargar(reporte_id):
    """Descargar reporte generado anteriormente"""
    reporte = Reporte.query.get_or_404(reporte_id)
    if reporte.usuario_id != current_user.id and current_user.rol != 'administrador':
        app_logger.warning(f"Acceso denegado a reporte {reporte_id} por usuario {current_user.id} (rol: {current_user.rol})")
        flash('No tiene permisos para acceder a este reporte', 'danger')
        return redirect(url_for('reportes.historial'))
    
    formato = request.args.get('formato')
    if (formato == 'excel' or request.args.get('excel')) and reporte.tipo_reporte == 'CURSO_NOTAS':
        curso_id = reporte.parametros.get('curso_id') if reporte.parametros else None
        if curso_id:
            try:
                redondear = _parse_redondear_flag()
                generator = ReportGenerator()
                resultado = generator.generar_reporte_notas_curso(curso_id, redondear=redondear)
                return _enviar_excel_notas_curso(generator, resultado, redondear=redondear)
            except Exception as e:
                app_logger.error(f"Error generando Excel para reporte {reporte_id}: {str(e)}")
                flash('Ocurrió un error al generar el archivo Excel.', 'danger')
                return redirect(url_for('reportes.historial'))

    if formato == 'pdf':
        if reporte.tipo_reporte == 'CURSO_NOTAS':
            curso_id = reporte.parametros.get('curso_id') if reporte.parametros else None
            if curso_id:
                try:
                    redondear = _parse_redondear_flag()
                    generator = ReportGenerator()
                    resultado = generator.generar_reporte_notas_curso(curso_id, redondear=redondear, para_pdf=True)
                    return _enviar_pdf_notas_curso(generator, resultado, redondear=redondear)
                except Exception as e:
                    app_logger.error(f"Error generando PDF para reporte {reporte_id}: {str(e)}")
                    flash('Ocurrió un error al generar el archivo PDF.', 'danger')
                    return redirect(url_for('reportes.historial'))
        elif reporte.contenido:
            try:
                import io
                config = get_pdf_config()
                orientacion = 'Landscape' if reporte.tipo_reporte in ('GRUPAL_ASISTENCIA', 'CURSO_NOTAS') else 'Portrait'
                options = {
                    'page-size': 'A4',
                    'orientation': orientacion,
                    'encoding': 'UTF-8'
                }
                pdf_bytes = pdfkit.from_string(reporte.contenido, False, configuration=config, options=options)
                filename = f"reporte_{reporte.tipo_reporte}_{reporte.id}.pdf"
                return send_file(io.BytesIO(pdf_bytes), as_attachment=True, download_name=filename, mimetype='application/pdf')
            except Exception as e:
                app_logger.warning(f"No se pudo generar PDF para reporte {reporte_id}: {str(e)}")
                flash('No se pudo convertir el reporte a PDF en este entorno.', 'warning')

    # Si el reporte es HTML guardado en DB, podemos intentar reconvertirlo a PDF si se pide
    # Por ahora solo manejamos archivos físicos si existen
    if reporte.archivo_path and os.path.exists(reporte.archivo_path):
        filename = f"reporte_{reporte.tipo_reporte}_{reporte.id}.pdf"
        return send_file(reporte.archivo_path, as_attachment=True, download_name=filename)
    else:
        # Si no hay archivo físico, mostramos la versión HTML guardada
        return render_template('reportes/vista_previa.html', 
                             contenido=reporte.contenido,
                             titulo=reporte.titulo,
                             reporte_id=reporte.id,
                             reporte=reporte,
                             datetime=datetime)

# --- RUTAS PARA REPORTES HISTÓRICOS ---

@reportes_bp.route('/historicos')
@login_required
def historicos():
    """Panel unificado para reportes históricos (solo admin)"""
    if current_user.rol != 'administrador':
        flash('No tiene permisos para acceder a reportes históricos', 'danger')
        return redirect(url_for('reportes.index'))
    
    from app.models import Ciclo
    # Obtener todos los ciclos, ordenados del más reciente al más antiguo
    ciclos = Ciclo.query.order_by(Ciclo.fecha_inicio.desc()).all()
    
    config = cargar_configuracion()
    return render_template('reportes/historicos.html', ciclos=ciclos, config=config)

@reportes_bp.route('/api/ciclos/<int:ciclo_id>/cursos')
@login_required
def api_cursos_ciclo(ciclo_id):
    """API para obtener cursos de un ciclo histórico"""
    if current_user.rol != 'administrador':
        return jsonify({'error': 'No autorizado'}), 403
        
    cursos = Curso.query.filter_by(ciclo_id=ciclo_id).order_by(Curso.nombre_curso).all()
    return jsonify([{'id': c.id, 'nombre': c.nombre_curso, 'codigo': c.codigo_curso} for c in cursos])

@reportes_bp.route('/api/ciclos/<int:ciclo_id>/estudiantes')
@login_required
def api_estudiantes_ciclo(ciclo_id):
    """API para obtener estudiantes que participaron en un ciclo histórico"""
    if current_user.rol != 'administrador':
        return jsonify({'error': 'No autorizado'}), 403
        
    # Buscar estudiantes inscritos en cualquier curso de ese ciclo
    estudiantes_ids = db.session.query(Inscripcion.estudiante_id).join(Curso).filter(
        Curso.ciclo_id == ciclo_id
    ).distinct().subquery()
    
    estudiantes = Estudiante.query.filter(
        Estudiante.id.in_(estudiantes_ids)
    ).order_by(Estudiante.apellidos, Estudiante.nombres).all()
    
    return jsonify([{'id': e.id, 'nombres': e.nombres, 'apellidos': e.apellidos, 'codigo': e.codigo_estudiante} for e in estudiantes])