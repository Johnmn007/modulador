# app/modules/importacion/routes.py
import os
import re
import tempfile
import uuid
from flask import render_template, request, jsonify, flash, redirect, url_for, send_file
from flask_login import login_required, current_user
from app.decorators import roles_required
import pandas as pd
import io
from datetime import datetime, timezone
from . import importacion_bp
from app.models import Estudiante, Curso, Inscripcion, Evaluacion, Nota, SeguimientoRiesgo, Ciclo
from app.extensions import db
from app.services.seguimiento_service import SeguimientoService
from app.services.config_service import cargar_configuracion, obtener_semestre_actual

EXTENSIONES_PERMITIDAS = ('.csv', '.xlsx', '.xls')


def _ruta_temporal(token):
    if not token or not re.fullmatch(r'[0-9a-f]{32}', token):
        return None
    for ext in EXTENSIONES_PERMITIDAS:
        ruta = os.path.join(tempfile.gettempdir(), f'sades_import_{token}{ext}')
        if os.path.exists(ruta):
            return ruta
    return None


def _borrar_temporal(token):
    ruta = _ruta_temporal(token)
    if ruta:
        try:
            os.remove(ruta)
        except OSError:
            pass


def _leer_dataframe_de_archivo(archivo):
    if archivo.filename.lower().endswith('.csv'):
        return pd.read_csv(archivo)
    return pd.read_excel(archivo)


def _leer_dataframe_de_ruta(ruta):
    if ruta.lower().endswith('.csv'):
        return pd.read_csv(ruta)
    return pd.read_excel(ruta)


def _cargar_dataframe_solicitud():
    """Lee el DataFrame desde un token de previsualización o un archivo subido."""
    token = request.form.get('token')
    if token:
        ruta = _ruta_temporal(token)
        if not ruta:
            flash('La previsualización expiró. Vuelva a cargar el archivo.', 'danger')
            return None
        try:
            return _leer_dataframe_de_ruta(ruta)
        except Exception:
            flash('Error al leer el archivo. Verifique que el formato sea correcto.', 'danger')
            return None
        finally:
            _borrar_temporal(token)

    archivo = request.files.get('archivo')
    if not archivo or not archivo.filename:
        flash('No se seleccionó ningún archivo', 'danger')
        return None

    if not archivo.filename.lower().endswith(EXTENSIONES_PERMITIDAS):
        flash('Formato de archivo no soportado. Use .csv, .xlsx o .xls', 'danger')
        return None

    try:
        return _leer_dataframe_de_archivo(archivo)
    except Exception:
        flash('Error al leer el archivo. Verifique que el formato sea correcto.', 'danger')
        return None


def _valor_fila(fila, columna):
    if columna not in fila or pd.isna(fila[columna]):
        return ''
    return str(fila[columna]).strip()


def _columnas_faltantes(df, requeridas):
    return [col for col in requeridas if col not in df.columns]


def _resumen_base(total, columnas):
    return {
        'total': total,
        'nuevos': 0,
        'actualizados': 0,
        'errores': [],
        'muestras': [],
        'columnas': columnas,
    }


def _preview_estudiantes(df):
    faltantes = _columnas_faltantes(df, ['codigo_estudiante', 'nombres', 'apellidos', 'email'])
    if faltantes:
        return {'fatal': f'Columnas requeridas faltantes: {", ".join(faltantes)}'}

    resumen = _resumen_base(len(df), ['Código', 'Estudiante', 'Email', 'Acción'])

    for index, fila in df.iterrows():
        fila_num = index + 2
        codigo = _sanitize(_valor_fila(fila, 'codigo_estudiante'))
        nombres = _sanitize(_valor_fila(fila, 'nombres'))
        apellidos = _sanitize(_valor_fila(fila, 'apellidos'))
        email = _sanitize(_valor_fila(fila, 'email'))

        if not codigo or not nombres or not apellidos or not email:
            resumen['errores'].append(f'Fila {fila_num}: Datos requeridos incompletos')
            continue
        if '@' not in email or '.' not in email:
            resumen['errores'].append(f'Fila {fila_num}: Email inválido "{email}"')
            continue

        existente = Estudiante.query.filter_by(codigo_estudiante=codigo).first()
        if existente:
            resumen['actualizados'] += 1
            accion = 'Actualizado'
        else:
            resumen['nuevos'] += 1
            accion = 'Nuevo'

        if len(resumen['muestras']) < 20:
            resumen['muestras'].append([codigo, f'{apellidos}, {nombres}', email, accion])

    return resumen


def _preview_cursos(df):
    faltantes = _columnas_faltantes(df, ['codigo_curso', 'nombre_curso', 'semestre'])
    if faltantes:
        return {'fatal': f'Columnas requeridas faltantes: {", ".join(faltantes)}'}

    config = cargar_configuracion()
    semestre_actual = config.get('semestre_actual') or obtener_semestre_actual()
    ciclo = Ciclo.query.filter_by(codigo_ciclo=semestre_actual).first()
    if not ciclo:
        return {'fatal': f'El ciclo actual ({semestre_actual}) no existe. Configure el ciclo antes de importar cursos.'}

    resumen = _resumen_base(len(df), ['Código', 'Curso', 'Semestre', 'Acción'])

    for index, fila in df.iterrows():
        fila_num = index + 2
        codigo = _sanitize(_valor_fila(fila, 'codigo_curso'))
        nombre = _sanitize(_valor_fila(fila, 'nombre_curso'))
        semestre = _valor_fila(fila, 'semestre')

        if not codigo or not nombre or not semestre:
            resumen['errores'].append(f'Fila {fila_num}: Datos requeridos incompletos')
            continue

        existente = Curso.query.filter_by(codigo_curso=codigo, ciclo_id=ciclo.id).first()
        if existente:
            resumen['actualizados'] += 1
            accion = 'Actualizado'
        else:
            resumen['nuevos'] += 1
            accion = 'Nuevo'

        if len(resumen['muestras']) < 20:
            resumen['muestras'].append([codigo, nombre, semestre, accion])

    return resumen


def _preview_notas(df):
    faltantes = _columnas_faltantes(df, ['codigo_estudiante', 'codigo_curso', 'nombre_evaluacion', 'nota'])
    if faltantes:
        return {'fatal': f'Columnas requeridas faltantes: {", ".join(faltantes)}'}

    config = cargar_configuracion()
    semestre_actual = config.get('semestre_actual') or obtener_semestre_actual()
    ciclo = Ciclo.query.filter_by(codigo_ciclo=semestre_actual).first()
    if not ciclo:
        return {'fatal': f'El ciclo actual ({semestre_actual}) no existe. Configure el ciclo antes de importar notas.'}

    resumen = _resumen_base(len(df), ['Estudiante', 'Curso', 'Evaluación', 'Nota', 'Acción'])

    for index, fila in df.iterrows():
        fila_num = index + 2
        codigo_estudiante = _valor_fila(fila, 'codigo_estudiante')
        codigo_curso = _valor_fila(fila, 'codigo_curso')
        nombre_evaluacion = _sanitize(_valor_fila(fila, 'nombre_evaluacion'))
        nota_texto = _valor_fila(fila, 'nota')

        if not codigo_estudiante or not codigo_curso or not nombre_evaluacion or not nota_texto:
            resumen['errores'].append(f'Fila {fila_num}: Datos requeridos incompletos')
            continue

        try:
            nota_valor = float(nota_texto.replace(',', '.'))
        except ValueError:
            resumen['errores'].append(f'Fila {fila_num}: Nota inválida "{nota_texto}"')
            continue

        if nota_valor < 0 or nota_valor > 20:
            resumen['errores'].append(f'Fila {fila_num}: Nota fuera de rango (0-20): {nota_valor}')
            continue

        estudiante = Estudiante.query.filter_by(codigo_estudiante=codigo_estudiante).first()
        if not estudiante:
            resumen['errores'].append(f'Fila {fila_num}: Estudiante "{codigo_estudiante}" no encontrado')
            continue

        curso = Curso.query.filter_by(codigo_curso=codigo_curso, ciclo_id=ciclo.id).first()
        if not curso:
            resumen['errores'].append(f'Fila {fila_num}: Curso "{codigo_curso}" no encontrado en el ciclo actual')
            continue

        inscripcion = Inscripcion.query.filter_by(
            estudiante_id=estudiante.id,
            curso_id=curso.id
        ).first()
        evaluacion = Evaluacion.query.filter_by(
            curso_id=curso.id,
            nombre_evaluacion=nombre_evaluacion
        ).first()

        nota_existente = None
        if inscripcion and evaluacion:
            nota_existente = Nota.query.filter_by(
                inscripcion_id=inscripcion.id,
                evaluacion_id=evaluacion.id
            ).first()

        if nota_existente:
            resumen['actualizados'] += 1
            accion = 'Actualizada'
        else:
            resumen['nuevos'] += 1
            accion = 'Nueva'

        if len(resumen['muestras']) < 20:
            resumen['muestras'].append([
                f'{estudiante.apellidos}, {estudiante.nombres}',
                curso.nombre_curso,
                nombre_evaluacion,
                f'{nota_valor:.1f}',
                accion,
            ])

    return resumen

@importacion_bp.route('/')
@login_required
@roles_required('administrador', 'coordinador')
def index():
    """Panel de importación de datos"""
    return render_template('importacion/index.html')


@importacion_bp.route('/previsualizar/<tipo>', methods=['POST'])
@login_required
@roles_required('administrador', 'coordinador')
def previsualizar(tipo):
    """Valida el archivo y muestra un resumen sin escribir en la base de datos."""
    if tipo not in ('estudiantes', 'cursos', 'notas'):
        flash('Tipo de importación no válido', 'danger')
        return redirect(url_for('importacion.index'))

    archivo = request.files.get('archivo')
    if not archivo or not archivo.filename:
        flash('No se seleccionó ningún archivo', 'danger')
        return redirect(url_for('importacion.index'))

    if not archivo.filename.lower().endswith(EXTENSIONES_PERMITIDAS):
        flash('Formato de archivo no soportado. Use .csv, .xlsx o .xls', 'danger')
        return redirect(url_for('importacion.index'))

    token = uuid.uuid4().hex
    extension = os.path.splitext(archivo.filename)[1].lower()
    ruta = os.path.join(tempfile.gettempdir(), f'sades_import_{token}{extension}')
    archivo.save(ruta)

    try:
        df = _leer_dataframe_de_ruta(ruta)
    except Exception:
        _borrar_temporal(token)
        flash('Error al leer el archivo. Verifique que el formato sea correcto.', 'danger')
        return redirect(url_for('importacion.index'))

    if df.empty:
        _borrar_temporal(token)
        flash('El archivo está vacío', 'danger')
        return redirect(url_for('importacion.index'))

    if tipo == 'estudiantes':
        resumen = _preview_estudiantes(df)
    elif tipo == 'cursos':
        resumen = _preview_cursos(df)
    else:
        resumen = _preview_notas(df)

    if resumen.get('fatal'):
        _borrar_temporal(token)
        flash(resumen['fatal'], 'danger')
        return redirect(url_for('importacion.index'))

    return render_template('importacion/preview.html', tipo=tipo, token=token, resumen=resumen)


@importacion_bp.route('/descartar/<token>')
@login_required
@roles_required('administrador', 'coordinador')
def descartar(token):
    """Cancela una importación previsualizada y elimina el archivo temporal."""
    _borrar_temporal(token)
    flash('Importación cancelada. No se guardó ningún dato.', 'info')
    return redirect(url_for('importacion.index'))


@importacion_bp.route('/importar-estudiantes', methods=['POST'])
@login_required
@roles_required('administrador', 'coordinador')
def importar_estudiantes():
    """Importar estudiantes desde archivo Excel/CSV con mejor manejo de errores"""
    try:
        df = _cargar_dataframe_solicitud()
        if df is None:
            return redirect(url_for('importacion.index'))
        if df.empty:
            flash('El archivo está vacío', 'danger')
            return redirect(url_for('importacion.index'))

        # Validar columnas requeridas
        columnas_requeridas = ['codigo_estudiante', 'nombres', 'apellidos', 'email']
        columnas_faltantes = [col for col in columnas_requeridas if col not in df.columns]
        
        if columnas_faltantes:
            flash(f'Columnas requeridas faltantes: {", ".join(columnas_faltantes)}', 'danger')
            return redirect(url_for('importacion.index'))
        
        # Validar que el archivo no esté vacío
        if df.empty:
            flash('El archivo está vacío', 'danger')
            return redirect(url_for('importacion.index'))
        
        estudiantes_importados = 0
        estudiantes_actualizados = 0
        errores = []
        fila = 2  # Para mensajes de error (fila 1 es encabezado)
        
        for index, fila_df in df.iterrows():
            fila_actual = fila + index
            try:
                # Validar datos requeridos
                codigo = _sanitize(str(fila_df['codigo_estudiante']).strip() if not pd.isna(fila_df['codigo_estudiante']) else '')
                nombres = _sanitize(str(fila_df['nombres']).strip() if not pd.isna(fila_df['nombres']) else '')
                apellidos = _sanitize(str(fila_df['apellidos']).strip() if not pd.isna(fila_df['apellidos']) else '')
                email = _sanitize(str(fila_df['email']).strip() if not pd.isna(fila_df['email']) else '')
                
                if not codigo or not nombres or not apellidos or not email:
                    errores.append(f"Fila {fila_actual}: Datos requeridos incompletos")
                    continue
                
                # Validar formato de email
                if '@' not in email or '.' not in email:
                    errores.append(f"Fila {fila_actual}: Email inválido '{email}'")
                    continue
                
                # Buscar si el estudiante ya existe
                estudiante = Estudiante.query.filter_by(
                    codigo_estudiante=codigo
                ).first()
                
                if estudiante:
                    # Actualizar estudiante existente
                    estudiante.nombres = nombres
                    estudiante.apellidos = apellidos
                    estudiante.email = email
                    telefono = str(fila_df.get('telefono', '')).strip() if not pd.isna(fila_df.get('telefono', '')) else ''
                    estudiante.telefono = telefono
                    estudiantes_actualizados += 1
                else:
                    # Crear nuevo estudiante
                    telefono = str(fila_df.get('telefono', '')).strip() if not pd.isna(fila_df.get('telefono', '')) else ''
                    estudiante = Estudiante(
                        codigo_estudiante=codigo,
                        nombres=nombres,
                        apellidos=apellidos,
                        email=email,
                        telefono=telefono,
                        activo=True
                    )
                    db.session.add(estudiante)
                    estudiantes_importados += 1
                
            except Exception as e:
                errores.append(f"Fila {fila_actual}: Error inesperado - {str(e)}")
                continue
        
        # Guardar cambios
        if estudiantes_importados > 0 or estudiantes_actualizados > 0:
            try:
                db.session.commit()
                mensaje = f'✅ Importación completada: {estudiantes_importados} nuevos, {estudiantes_actualizados} actualizados.'
                if errores:
                    mensaje += f' Se omitieron {len(errores)} filas con errores.'
                    flash(mensaje, 'warning')
                    for error in errores[:5]:  # Mostrar solo primeros 5 errores
                        flash(f'  • {error}', 'warning')
                    if len(errores) > 5:
                        flash(f'  ... y {len(errores)-5} errores más', 'warning')
                else:
                    flash(mensaje, 'success')
                
                # RECALCULO AUTOMÁTICO - NUEVO
                SeguimientoService.recalcular_riesgo_semestre()
            except Exception as e:
                db.session.rollback()
                flash('Error al guardar en base de datos. Intente de nuevo.', 'danger')
        else:
            if errores:
                flash('❌ No se pudo importar ningún registro. Errores encontrados:', 'danger')
                for error in errores[:5]:
                    flash(f'  • {error}', 'danger')
            else:
                flash('⚠️ No se encontraron datos para importar', 'warning')
        
        return redirect(url_for('importacion.resultados'))
        
    except Exception as e:
        db.session.rollback()
        flash('Error general en la importación. Intente de nuevo.', 'danger')
        return redirect(url_for('importacion.index'))

@importacion_bp.route('/importar-cursos', methods=['POST'])
@login_required
@roles_required('administrador', 'coordinador')
def importar_cursos():
    """Importar cursos desde archivo Excel/CSV"""
    try:
        df = _cargar_dataframe_solicitud()
        if df is None:
            return redirect(url_for('importacion.index'))
        if df.empty:
            flash('El archivo está vacío', 'danger')
            return redirect(url_for('importacion.index'))

        # Validar columnas requeridas
        columnas_requeridas = ['codigo_curso', 'nombre_curso', 'semestre']
        for columna in columnas_requeridas:
            if columna not in df.columns:
                flash(f'Columna requerida faltante: {columna}', 'danger')
                return redirect(url_for('importacion.index'))
        
        cursos_importados = 0
        cursos_actualizados = 0
        
        config = cargar_configuracion()
        periodo_actual = config.get('semestre_actual') or obtener_semestre_actual()
        
        # Buscar o crear el ciclo del periodo actual
        ciclo = Ciclo.query.filter_by(codigo_ciclo=periodo_actual).first()
        if not ciclo:
            ciclo = Ciclo(
                nombre=f"Ciclo {periodo_actual}",
                codigo_ciclo=periodo_actual,
                fecha_inicio=datetime.now(timezone.utc).date(),
                fecha_fin=datetime.now(timezone.utc).date(),
                activo=True
            )
            db.session.add(ciclo)
            db.session.flush()

        for _, fila in df.iterrows():
            semestre_val = str(fila['semestre']).strip()
            
            # Buscar si el curso ya existe en este ciclo específico
            curso = Curso.query.filter_by(
                codigo_curso=fila['codigo_curso'],
                ciclo_id=ciclo.id
            ).first()
            
            if curso:
                # Actualizar curso existente
                curso.nombre_curso = fila['nombre_curso']
                curso.creditos = fila.get('creditos', 3)
                curso.ciclo_id = ciclo.id
                cursos_actualizados += 1
            else:
                # Crear nuevo curso
                curso = Curso(
                    codigo_curso=fila['codigo_curso'],
                    nombre_curso=fila['nombre_curso'],
                    creditos=fila.get('creditos', 3),
                    semestre=semestre_val,
                    ciclo_id=ciclo.id,
                    activo=True
                )
                db.session.add(curso)
                cursos_importados += 1
        
        db.session.commit()
        
        flash(f'✅ Cursos importados: {cursos_importados} nuevos, {cursos_actualizados} actualizados', 'success')
        
        # RECALCULO AUTOMÁTICO - NUEVO
        SeguimientoService.recalcular_riesgo_semestre()
        return redirect(url_for('importacion.resultados'))
        
    except Exception as e:
        db.session.rollback()
        flash('Error en la importación. Intente de nuevo.', 'danger')
        return redirect(url_for('importacion.index'))

@importacion_bp.route('/importar-notas', methods=['POST'])
@login_required
@roles_required('administrador', 'coordinador')
def importar_notas():
    """Importar notas desde archivo Excel/CSV"""
    try:
        df = _cargar_dataframe_solicitud()
        if df is None:
            return redirect(url_for('importacion.index'))
        if df.empty:
            flash('El archivo está vacío', 'danger')
            return redirect(url_for('importacion.index'))

        # Validar columnas requeridas
        columnas_requeridas = ['codigo_estudiante', 'codigo_curso', 'nombre_evaluacion', 'nota']
        for columna in columnas_requeridas:
            if columna not in df.columns:
                flash(f'Columna requerida faltante: {columna}', 'danger')
                return redirect(url_for('importacion.index'))
        
        config = cargar_configuracion()
        semestre_actual = config.get('semestre_actual') or obtener_semestre_actual()
        
        ciclo = Ciclo.query.filter_by(codigo_ciclo=semestre_actual).first()
        if not ciclo:
            flash(f'Error: El ciclo actual ({semestre_actual}) no existe. Configure el ciclo o importe los cursos primero.', 'danger')
            return redirect(url_for('importacion.index'))

        notas_importadas = 0
        
        for _, fila in df.iterrows():
            estudiante = Estudiante.query.filter_by(
                codigo_estudiante=fila['codigo_estudiante']
            ).first()
            
            curso = Curso.query.filter_by(
                codigo_curso=fila['codigo_curso'],
                ciclo_id=ciclo.id
            ).first()
            
            if not estudiante or not curso:
                continue  # Saltar si no encuentra estudiante o curso
            
            # Buscar o crear inscripción
            inscripcion = Inscripcion.query.filter_by(
                estudiante_id=estudiante.id,
                curso_id=curso.id
            ).first()
            
            if not inscripcion:
                inscripcion = Inscripcion(
                    estudiante_id=estudiante.id,
                    curso_id=curso.id,
                    estado='ACTIVO'
                )
                db.session.add(inscripcion)
                db.session.flush()  # Para obtener el ID
            
            # Buscar o crear evaluación
            evaluacion = Evaluacion.query.filter_by(
                curso_id=curso.id,
                nombre_evaluacion=fila['nombre_evaluacion']
            ).first()
            
            if not evaluacion:
                evaluacion = Evaluacion(
                    curso_id=curso.id,
                    nombre_evaluacion=fila['nombre_evaluacion'],
                    tipo_evaluacion='PARCIAL',
                    peso=100.0
                )
                db.session.add(evaluacion)
                db.session.flush()
            
            try:
                nota_valor = float(str(fila['nota']).replace(',', '.'))
            except (TypeError, ValueError):
                continue

            # Buscar o crear nota
            nota = Nota.query.filter_by(
                inscripcion_id=inscripcion.id,
                evaluacion_id=evaluacion.id
            ).first()
            
            if nota:
                # Actualizar nota existente
                nota.nota = nota_valor
            else:
                # Crear nueva nota
                nota = Nota(
                    inscripcion_id=inscripcion.id,
                    evaluacion_id=evaluacion.id,
                    nota=nota_valor,
                    fecha_registro=pd.to_datetime(fila.get('fecha', datetime.now(timezone.utc)))
                )
                db.session.add(nota)
            
            notas_importadas += 1
        
        db.session.commit()
        
        flash(f'✅ Notas importadas: {notas_importadas} registros procesados', 'success')
        
        # RECALCULO AUTOMÁTICO - NUEVO
        SeguimientoService.recalcular_riesgo_semestre()
        return redirect(url_for('importacion.resultados'))
        
    except Exception as e:
        db.session.rollback()
        flash('Error en la importación. Intente de nuevo.', 'danger')
        return redirect(url_for('importacion.index'))

@importacion_bp.route('/resultados')
@login_required
@roles_required('administrador', 'coordinador')
def resultados():
    """Mostrar resultados de importaciones"""
    # Obtener estadísticas actuales
    estadisticas = {
        'estudiantes': Estudiante.query.filter_by(activo=True).count(),
        'cursos': Curso.query.filter_by(activo=True).count(),
        'notas': Nota.query.count(),
        'riesgo': SeguimientoRiesgo.query.filter(
            SeguimientoRiesgo.categoria_riesgo != 'SIN_RIESGO'
        ).count()
    }
    
    return render_template('importacion/resultados.html', estadisticas=estadisticas)

def _sanitize(value):
    value = re.sub(r'[<>\'";]', '', value)
    return value

@importacion_bp.route('/descargar-plantilla/<tipo>')
@login_required
@roles_required('administrador', 'coordinador')
def descargar_plantilla(tipo):
    """Descargar plantillas para importación"""
    if tipo == 'estudiantes':
        # Crear DataFrame de ejemplo para estudiantes
        df = pd.DataFrame({
            'codigo_estudiante': ['2024EST001', '2024EST002'],
            'apellidos': ['García López', 'Rodríguez Martínez'],
            'nombres': ['Juan Carlos', 'María Elena'],
            'email': ['juan.garcia@ejemplo.com', 'maria.rodriguez@ejemplo.com'],
            'telefono': ['123456789', '987654321']
        })
    elif tipo == 'cursos':
        df = pd.DataFrame({
            'codigo_curso': ['MAT101', 'PROG102'],
            'nombre_curso': ['Matemáticas Básicas', 'Programación Python'],
            'creditos': [4, 3],
            'semestre': ['I', 'II']
        })
    elif tipo == 'notas':
        df = pd.DataFrame({
            'codigo_estudiante': ['2024EST001', '2024EST001'],
            'codigo_curso': ['MAT101', 'MAT101'],
            'nombre_evaluacion': ['Parcial 1', 'Parcial 2'],
            'nota': [15.5, 14.0],
            'fecha': ['2024-03-15', '2024-04-20']
        })
    else:
        flash('Tipo de plantilla no válido', 'danger')
        return redirect(url_for('importacion.index'))
    
    # Crear archivo en memoria
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, sheet_name='Plantilla', index=False)
    output.seek(0)
    
    return send_file(
        output,
        download_name=f'plantilla_{tipo}.xlsx',
        as_attachment=True,
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )