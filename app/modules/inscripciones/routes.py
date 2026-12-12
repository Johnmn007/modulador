# app/modules/inscripciones/routes.py
from flask import render_template, request, jsonify, flash, redirect, url_for
from flask_login import login_required, current_user
from app.decorators import roles_required, curso_pertenece_al_usuario
from . import inscripciones_bp
from app.models import Inscripcion, Estudiante, Curso, Asistencia, Nota, Evaluacion
from app.extensions import db
from .forms import InscripcionForm, MatriculaMasivaForm, MatriculaPorCicloForm
from datetime import datetime, timezone

# PARA MATRICULAR DE UNA SOLA VEZ EN UN CICLO
@inscripciones_bp.route('/matricula-masiva', methods=['GET', 'POST'])
@login_required
@roles_required('administrador', 'coordinador')
def matricula_masiva():
    """Matrícula masiva de estudiantes a todos los cursos de un semestre"""
    
    form = MatriculaMasivaForm()
    
    if form.validate_on_submit():
        try:
            from app.services.config_service import get_ciclo_activo

            ciclo = get_ciclo_activo()
            if not ciclo:
                flash('No hay un ciclo activo configurado. Debe configurar el ciclo primero.', 'danger')
                return render_template('inscripciones/matricula_masiva.html', form=form)

            nivel_malla = form.semestre.data
            grupo = form.grupo_estudiantes.data
            fecha_inscripcion = form.fecha_inscripcion.data
            estado = form.estado.data

            cursos_semestre = Curso.query.filter_by(
                semestre=nivel_malla, ciclo_id=ciclo.id, activo=True
            ).order_by(Curso.nombre_curso).all()

            if not cursos_semestre:
                flash(f'No hay cursos registrados para el nivel {nivel_malla} en el ciclo {ciclo.codigo_ciclo}', 'warning')
                return render_template('inscripciones/matricula_masiva.html', form=form)

            estudiantes = _estudiantes_para_matricula(grupo, ciclo.id)
            if not estudiantes:
                flash('No hay estudiantes que cumplan con el criterio seleccionado', 'warning')
                return render_template('inscripciones/matricula_masiva.html', form=form)

            resumen = _detalle_matricula(estudiantes, cursos_semestre)

            return render_template(
                'inscripciones/matricula_masiva_preview.html',
                form=form,
                ciclo=ciclo,
                nivel_malla=nivel_malla,
                grupo=grupo,
                fecha_inscripcion=fecha_inscripcion,
                estado=estado,
                resumen=resumen,
                total_estudiantes=len(estudiantes),
                estudiantes_muestra=estudiantes[:15],
            )

        except Exception as e:
            db.session.rollback()
            flash(f'Error al previsualizar la matrícula: {str(e)}', 'danger')
    
    # Para GET request, establecer fecha actual como default
    if request.method == 'GET':
        form.fecha_inscripcion.data = datetime.now(timezone.utc).date()
    
    return render_template('inscripciones/matricula_masiva.html', form=form)





def _estudiantes_para_matricula(grupo, ciclo_id):
    """Estudiantes activos según el criterio de matrícula masiva."""
    if grupo == 'todos':
        return Estudiante.query.filter_by(activo=True)\
            .order_by(Estudiante.apellidos, Estudiante.nombres).all()

    estudiantes_subquery = db.session.query(Inscripcion.estudiante_id)\
        .join(Curso).filter(Curso.ciclo_id == ciclo_id).subquery()
    return Estudiante.query.filter(
        Estudiante.activo.is_(True),
        ~Estudiante.id.in_(estudiantes_subquery)
    ).order_by(Estudiante.apellidos, Estudiante.nombres).all()


def _pares_inscritos(estudiantes, cursos):
    est_ids = [est.id for est in estudiantes]
    curso_ids = [curso.id for curso in cursos]
    if not est_ids or not curso_ids:
        return set()
    filas = db.session.query(Inscripcion.estudiante_id, Inscripcion.curso_id).filter(
        Inscripcion.estudiante_id.in_(est_ids),
        Inscripcion.curso_id.in_(curso_ids)
    ).all()
    return {(fila[0], fila[1]) for fila in filas}


def _detalle_matricula(estudiantes, cursos):
    """Resumen por curso de altas nuevas e inscripciones ya existentes."""
    inscritos = _pares_inscritos(estudiantes, cursos)
    detalle = []
    total_nuevas = 0
    total_existentes = 0
    for curso in cursos:
        existentes_curso = sum(1 for est in estudiantes if (est.id, curso.id) in inscritos)
        nuevas_curso = len(estudiantes) - existentes_curso
        total_nuevas += nuevas_curso
        total_existentes += existentes_curso
        detalle.append({
            'curso': curso,
            'nuevas': nuevas_curso,
            'existentes': existentes_curso,
        })
    return {
        'detalle': detalle,
        'nuevas': total_nuevas,
        'existentes': total_existentes,
    }


@inscripciones_bp.route('/matricula-masiva/confirmar', methods=['POST'])
@login_required
@roles_required('administrador', 'coordinador')
def matricula_masiva_confirmar():
    """Confirma la matrícula masiva con los cursos seleccionados en el preview."""
    from app.services.config_service import get_ciclo_activo

    try:
        ciclo = get_ciclo_activo()
        if not ciclo:
            flash('No hay un ciclo activo configurado. Debe configurar el ciclo primero.', 'danger')
            return redirect(url_for('inscripciones.matricula_masiva'))

        nivel_malla = request.form.get('semestre')
        grupo = request.form.get('grupo_estudiantes')
        fecha_str = request.form.get('fecha_inscripcion')
        estado = request.form.get('estado', 'ACTIVO')
        cursos_ids = request.form.getlist('cursos', type=int)

        if not nivel_malla or not grupo or not fecha_str or not cursos_ids:
            flash('Debe seleccionar al menos un curso y completar los datos.', 'warning')
            return redirect(url_for('inscripciones.matricula_masiva'))

        try:
            fecha_inscripcion = datetime.strptime(fecha_str, '%Y-%m-%d').date()
        except ValueError:
            flash('La fecha de matrícula no es válida.', 'danger')
            return redirect(url_for('inscripciones.matricula_masiva'))

        cursos = Curso.query.filter(
            Curso.id.in_(cursos_ids),
            Curso.semestre == nivel_malla,
            Curso.ciclo_id == ciclo.id,
            Curso.activo.is_(True)
        ).order_by(Curso.nombre_curso).all()

        if not cursos:
            flash('Los cursos seleccionados no pertenecen al nivel y ciclo indicados.', 'danger')
            return redirect(url_for('inscripciones.matricula_masiva'))

        estudiantes = _estudiantes_para_matricula(grupo, ciclo.id)
        if not estudiantes:
            flash('No hay estudiantes que cumplan con el criterio seleccionado.', 'warning')
            return redirect(url_for('inscripciones.matricula_masiva'))

        inscripciones_existentes = {
            (ins.estudiante_id, ins.curso_id): ins
            for ins in Inscripcion.query.filter(
                Inscripcion.estudiante_id.in_([est.id for est in estudiantes]),
                Inscripcion.curso_id.in_([curso.id for curso in cursos])
            ).all()
        }

        matriculas_creadas = 0
        matriculas_actualizadas = 0

        for estudiante in estudiantes:
            for curso in cursos:
                existente = inscripciones_existentes.get((estudiante.id, curso.id))
                if existente:
                    existente.estado = estado
                    existente.fecha_inscripcion = fecha_inscripcion
                    matriculas_actualizadas += 1
                else:
                    db.session.add(Inscripcion(
                        estudiante_id=estudiante.id,
                        curso_id=curso.id,
                        fecha_inscripcion=fecha_inscripcion,
                        estado=estado
                    ))
                    matriculas_creadas += 1

        db.session.commit()

        flash(
            f'Matrícula masiva completada: {matriculas_creadas} nuevas inscripciones, '
            f'{matriculas_actualizadas} actualizadas '
            f'({len(estudiantes)} estudiantes × {len(cursos)} cursos).',
            'success'
        )
        return redirect(url_for('inscripciones.index'))

    except Exception as e:
        db.session.rollback()
        flash(f'Error en matrícula masiva: {str(e)}', 'danger')
        return redirect(url_for('inscripciones.matricula_masiva'))


@inscripciones_bp.route('/')
@login_required
def index():
    """Lista de todas las inscripciones"""
    page = request.args.get('page', 1, type=int)
    per_page = 10

    from app.services.config_service import get_ciclo_activo
    from app.models import Ciclo
    
    # Query base con joins para estudiante y curso
    inscripciones_query = Inscripcion.query.join(Estudiante).join(Curso)
    
    ciclo_activo = get_ciclo_activo()
    
    # Para el admin, permitir filtrar por cualquier ciclo, o por defecto el activo
    filtro_ciclo_id = request.args.get('filtro_ciclo_id', type=int)
    
    if current_user.rol == 'administrador' and filtro_ciclo_id:
        if filtro_ciclo_id != -1: # -1 podría ser 'Todos'
            inscripciones_query = inscripciones_query.filter(Curso.ciclo_id == filtro_ciclo_id)
    else:
        # Si no es admin o no seleccionó filtro, mostrar solo el activo
        if ciclo_activo:
            inscripciones_query = inscripciones_query.filter(Curso.ciclo_id == ciclo_activo.id)
        else:
            # Si no hay ciclo activo, no mostrar nada
            inscripciones_query = inscripciones_query.filter(db.false())

    # Filtro por rol: docentes y coordinadores solo ven inscripciones de sus cursos
    if current_user.rol in ('docente', 'coordinador'):
        inscripciones_query = inscripciones_query.filter(Curso.docente_id == current_user.id)

    # Búsqueda
    search = request.args.get('search', '')
    if search:
        inscripciones_query = inscripciones_query.filter(
            db.or_(
                Estudiante.nombres.ilike(f'%{search}%'),
                Estudiante.apellidos.ilike(f'%{search}%'),
                Estudiante.codigo_estudiante.ilike(f'%{search}%'),
                Curso.nombre_curso.ilike(f'%{search}%'),
                Curso.codigo_curso.ilike(f'%{search}%')
            )
        )

    # Filtros
    estudiante_id = request.args.get('estudiante_id', type=int)
    curso_id = request.args.get('curso_id', type=int)
    estado = request.args.get('estado', '')
    
    if estudiante_id:
        inscripciones_query = inscripciones_query.filter(Inscripcion.estudiante_id == estudiante_id)
    if curso_id:
        inscripciones_query = inscripciones_query.filter(Inscripcion.curso_id == curso_id)
    if estado:
        inscripciones_query = inscripciones_query.filter(Inscripcion.estado == estado)

    inscripciones = inscripciones_query.order_by(
        Inscripcion.fecha_inscripcion.desc()
    ).paginate(page=page, per_page=per_page, error_out=False)

    # Para los filtros: docentes y coordinadores solo ven sus cursos
    estudiantes = Estudiante.query.filter_by(activo=True).order_by('apellidos', 'nombres').all()
    
    target_ciclo_id = filtro_ciclo_id if (current_user.rol == 'administrador' and filtro_ciclo_id and filtro_ciclo_id != -1) else (ciclo_activo.id if ciclo_activo else None)

    if target_ciclo_id:
        if current_user.rol in ('docente', 'coordinador'):
            cursos = Curso.query.filter_by(activo=True, docente_id=current_user.id, ciclo_id=target_ciclo_id).order_by('semestre', 'nombre_curso').all()
        else:
            cursos = Curso.query.filter_by(activo=True, ciclo_id=target_ciclo_id).order_by('semestre', 'nombre_curso').all()
    else:
        if current_user.rol in ('docente', 'coordinador'):
            cursos = Curso.query.filter_by(activo=True, docente_id=current_user.id).order_by('semestre', 'nombre_curso').all()
        else:
            cursos = Curso.query.filter_by(activo=True).order_by('semestre', 'nombre_curso').all()

    ciclos = Ciclo.query.order_by(Ciclo.fecha_inicio.desc()).all() if current_user.rol == 'administrador' else []

    return render_template('inscripciones/index.html',
                         inscripciones=inscripciones,
                         estudiantes=estudiantes,
                         cursos=cursos,
                         ciclos=ciclos,
                         filtro_ciclo_id=filtro_ciclo_id or (ciclo_activo.id if ciclo_activo else -1),
                         search=search,
                         estudiante_id=estudiante_id,
                         curso_id=curso_id,
                         estado=estado)

@inscripciones_bp.route('/crear', methods=['GET', 'POST'])
@login_required
@roles_required('administrador', 'coordinador')
def crear():
    """Crear nueva inscripción"""
    form = InscripcionForm()
    
    if form.validate_on_submit():
        try:
            # Verificar si ya existe la inscripción
            inscripcion_existente = Inscripcion.query.filter_by(
                estudiante_id=form.estudiante_id.data,
                curso_id=form.curso_id.data
            ).first()
            
            if inscripcion_existente:
                flash('El estudiante ya está inscrito en este curso', 'danger')
                return render_template('inscripciones/crear.html', form=form)
            
            # Crear nueva inscripción
            nueva_inscripcion = Inscripcion(
                estudiante_id=form.estudiante_id.data,
                curso_id=form.curso_id.data,
                fecha_inscripcion=form.fecha_inscripcion.data,
                estado=form.estado.data
            )
            
            db.session.add(nueva_inscripcion)
            db.session.commit()
            
            flash('Inscripción creada exitosamente', 'success')
            return redirect(url_for('inscripciones.index'))
            
        except Exception as e:
            db.session.rollback()
            flash('Ocurrió un error al crear la inscripción. Intente de nuevo.', 'danger')
    
    # Para GET request, establecer fecha actual como default
    if request.method == 'GET':
        form.fecha_inscripcion.data = datetime.now(timezone.utc).date()
        form.estado.data = 'ACTIVO'
    
    return render_template('inscripciones/crear.html', form=form)



@inscripciones_bp.route('/<int:inscripcion_id>')
@login_required
def detalle(inscripcion_id):
    """Detalle de una inscripción específica"""
    inscripcion = Inscripcion.query.get_or_404(inscripcion_id)
    
    # Verificar pertenencia del curso (docentes y coordinadores)
    if current_user.rol in ('docente', 'coordinador'):
        if not curso_pertenece_al_usuario(inscripcion.curso):
            flash('No tiene permisos para ver esta inscripción', 'danger')
            return redirect(url_for('inscripciones.index'))
    
    # Obtener asistencias
    asistencias = (
        Asistencia.query
        .filter_by(inscripcion_id=inscripcion_id)
        .order_by(Asistencia.fecha.desc())
        .all()
    )
    
    # Obtener notas con join correcto
    notas = (
        Nota.query
        .filter_by(inscripcion_id=inscripcion_id)
        .join(Nota.evaluacion)
        .order_by(Evaluacion.nombre_evaluacion)
        .all()
    )
    
    # Calcular estadísticas
    total_asistencias = len(asistencias)
    asistencias_presente = sum(1 for a in asistencias if a.presente)
    porcentaje_asistencia = (asistencias_presente / total_asistencias * 100) if total_asistencias > 0 else 0
    
    promedio_notas = (
        db.session.query(db.func.avg(Nota.nota))
        .filter_by(inscripcion_id=inscripcion_id)
        .scalar()
        or 0
    )

    return render_template(
        'inscripciones/detalle.html',
        inscripcion=inscripcion,
        asistencias=asistencias,
        notas=notas,
        total_asistencias=total_asistencias,
        asistencias_presente=asistencias_presente,
        porcentaje_asistencia=porcentaje_asistencia,
        promedio_notas=promedio_notas
    )



@inscripciones_bp.route('/<int:inscripcion_id>/editar', methods=['GET', 'POST'])
@login_required
@roles_required('administrador', 'coordinador')
def editar(inscripcion_id):
    """Editar inscripción existente"""
    inscripcion = Inscripcion.query.get_or_404(inscripcion_id)
    form = InscripcionForm(obj=inscripcion)
    
    if form.validate_on_submit():
        try:
            # Verificar si ya existe la inscripción (excluyendo la actual)
            inscripcion_existente = Inscripcion.query.filter(
                Inscripcion.estudiante_id == form.estudiante_id.data,
                Inscripcion.curso_id == form.curso_id.data,
                Inscripcion.id != inscripcion_id
            ).first()
            
            if inscripcion_existente:
                flash('El estudiante ya está inscrito en este curso', 'danger')
                return render_template('inscripciones/editar.html', form=form, inscripcion=inscripcion)
            
            # Actualizar inscripción
            inscripcion.estudiante_id = form.estudiante_id.data
            inscripcion.curso_id = form.curso_id.data
            inscripcion.fecha_inscripcion = form.fecha_inscripcion.data
            inscripcion.estado = form.estado.data
            
            db.session.commit()
            
            flash('Inscripción actualizada exitosamente', 'success')
            return redirect(url_for('inscripciones.detalle', inscripcion_id=inscripcion.id))
            
        except Exception as e:
            db.session.rollback()
            flash('Ocurrió un error al actualizar la inscripción. Intente de nuevo.', 'danger')
    
    return render_template('inscripciones/editar.html', form=form, inscripcion=inscripcion)

@inscripciones_bp.route('/<int:inscripcion_id>/eliminar', methods=['POST'])
@login_required
@roles_required('administrador', 'coordinador')
def eliminar(inscripcion_id):
    """Eliminar inscripción"""
    try:
        inscripcion = Inscripcion.query.get_or_404(inscripcion_id)
        
        # Verificar si tiene registros relacionados
        if inscripcion.asistencias:
            flash('No se puede eliminar la inscripción porque tiene asistencias relacionadas', 'danger')
            return redirect(url_for('inscripciones.detalle', inscripcion_id=inscripcion_id))
        
        if inscripcion.notas:
            flash('No se puede eliminar la inscripción porque tiene notas relacionadas', 'danger')
            return redirect(url_for('inscripciones.detalle', inscripcion_id=inscripcion_id))
        
        db.session.delete(inscripcion)
        db.session.commit()
        
        flash('Inscripción eliminada exitosamente', 'success')
        
    except Exception as e:
        db.session.rollback()
        flash('Ocurrió un error al eliminar la inscripción. Intente de nuevo.', 'danger')
    
    return redirect(url_for('inscripciones.index'))

@inscripciones_bp.route('/api/cursos-semestre/<semestre>')
@login_required
def cursos_por_semestre(semestre):
    from app.services.config_service import get_ciclo_activo
    
    ciclo = get_ciclo_activo()
    if not ciclo:
        return jsonify([])
    
    # Query base
    cursos_query = Curso.query.filter_by(semestre=semestre, ciclo_id=ciclo.id, activo=True)
    
    # Filtro por rol: docentes y coordinadores solo ven sus cursos
    if current_user.rol in ('docente', 'coordinador'):
        cursos_query = cursos_query.filter(Curso.docente_id == current_user.id)
        
    cursos = cursos_query.all()
    
    resultado = [{
        'id': c.id,
        'codigo_curso': c.codigo_curso,
        'nombre_curso': c.nombre_curso,
        'creditos': c.creditos
    } for c in cursos]
    
    return jsonify(resultado)

@inscripciones_bp.route('/matricula-por-ciclo', methods=['GET', 'POST'])
@login_required
@roles_required('administrador', 'coordinador')
def matricula_por_ciclo():
    """Matrícula de un estudiante a todos los cursos de un ciclo (semestre)"""
    form = MatriculaPorCicloForm()
    
    if form.validate_on_submit():
        try:
            from app.services.config_service import get_ciclo_activo
            
            ciclo = get_ciclo_activo()
            if not ciclo:
                flash('No hay un ciclo activo configurado. Debe configurar el ciclo primero.', 'danger')
                return render_template('inscripciones/matricula_por_ciclo.html', form=form)
            
            periodo_actual = ciclo.codigo_ciclo
            
            estudiante_id = form.estudiante_id.data
            nivel_malla = form.semestre.data
            fecha_inscripcion = form.fecha_inscripcion.data
            estado = form.estado.data
            
            estudiante = Estudiante.query.get(estudiante_id)
            if not estudiante:
                flash('El estudiante seleccionado no existe.', 'danger')
                return render_template('inscripciones/matricula_por_ciclo.html', form=form)
            
            cursos_semestre = Curso.query.filter_by(semestre=nivel_malla, ciclo_id=ciclo.id, activo=True).all()
            if not cursos_semestre:
                flash(f'No hay cursos registrados para el nivel {nivel_malla} en el ciclo {periodo_actual}', 'warning')
                return render_template('inscripciones/matricula_por_ciclo.html', form=form)
            
            matriculas_creadas = 0
            matriculas_actualizadas = 0
            
            for curso in cursos_semestre:
                inscripcion_existente = Inscripcion.query.filter_by(
                    estudiante_id=estudiante_id,
                    curso_id=curso.id
                ).first()
                
                if inscripcion_existente:
                    inscripcion_existente.estado = estado
                    inscripcion_existente.fecha_inscripcion = fecha_inscripcion
                    matriculas_actualizadas += 1
                else:
                    nueva_inscripcion = Inscripcion(
                        estudiante_id=estudiante_id,
                        curso_id=curso.id,
                        fecha_inscripcion=fecha_inscripcion,
                        estado=estado
                    )
                    db.session.add(nueva_inscripcion)
                    matriculas_creadas += 1
                    
            db.session.commit()
            
            flash(
                f'✅ Matrícula por ciclo completada para {estudiante.apellidos} {estudiante.nombres}: '
                f'{matriculas_creadas} nuevas inscripciones, '
                f'{matriculas_actualizadas} actualizadas.',
                'success'
            )
            return redirect(url_for('inscripciones.index'))
            
        except Exception as e:
            db.session.rollback()
            flash(f'Error en matrícula por ciclo: {str(e)}', 'danger')
            
    if request.method == 'GET':
        form.fecha_inscripcion.data = datetime.now(timezone.utc).date()
        
    return render_template('inscripciones/matricula_por_ciclo.html', form=form)

@inscripciones_bp.route('/buscar')
@login_required
def buscar():
    """Endpoint AJAX para búsqueda en tiempo real de inscripciones"""
    q = request.args.get('q', '').strip()
    
    if not q:
        return jsonify({'inscripciones': [], 'total': 0})
        
    from sqlalchemy.orm import joinedload
    
    # Query base con joins para estudiante y curso
    inscripciones_query = Inscripcion.query.options(
        joinedload(Inscripcion.estudiante),
        joinedload(Inscripcion.curso)
    ).join(Estudiante).join(Curso)
    
    # Filtro por rol: docentes y coordinadores solo ven inscripciones de sus cursos
    if current_user.rol in ('docente', 'coordinador'):
        inscripciones_query = inscripciones_query.filter(Curso.docente_id == current_user.id)
    
    # Búsqueda
    resultados = inscripciones_query.filter(
        db.or_(
            Estudiante.nombres.ilike(f'%{q}%'),
            Estudiante.apellidos.ilike(f'%{q}%'),
            Estudiante.codigo_estudiante.ilike(f'%{q}%'),
            Curso.nombre_curso.ilike(f'%{q}%'),
            Curso.codigo_curso.ilike(f'%{q}%')
        )
    ).order_by(Inscripcion.fecha_inscripcion.desc()).limit(20).all()
    
    data = []
    for i in resultados:
        data.append({
            'id': i.id,
            'estudiante_iniciales': f"{i.estudiante.apellidos[0]}{i.estudiante.nombres[0]}",
            'estudiante_nombre': f"{i.estudiante.apellidos} {i.estudiante.nombres}",
            'estudiante_codigo': i.estudiante.codigo_estudiante,
            'curso_nombre': i.curso.nombre_curso,
            'curso_semestre': i.curso.semestre,
            'fecha': i.fecha_inscripcion.strftime('%d/%m/%Y'),
            'estado': i.estado,
            'url_detalle': url_for('inscripciones.detalle', inscripcion_id=i.id),
            'url_editar': url_for('inscripciones.editar', inscripcion_id=i.id),
            'url_eliminar': url_for('inscripciones.eliminar', inscripcion_id=i.id)
        })
        
    return jsonify({'inscripciones': data, 'total': len(data)})
