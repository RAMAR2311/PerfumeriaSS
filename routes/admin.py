from flask import Blueprint, render_template, abort, request, redirect, url_for, flash
from flask_login import login_required, current_user
from models import db, Product, ProductVariant, Sale, User, Maneo, Cliente, SaleDetail, SalePayment, CreditPayment, StockAdjustment, Expense, ArqueoCaja, ProviderPayment, FacturaBodega, AbonoBodega, PriceApproval, Socio, obtener_hora_bogota
from sqlalchemy.sql import func
from werkzeug.security import generate_password_hash
from decorators import admin_required
from decimal import Decimal
from datetime import datetime, timedelta
import calendar

admin_bp = Blueprint('admin_bp', __name__)

@admin_bp.route('/vendedores', methods=['GET', 'POST'])
@login_required
@admin_required
def vendedores():
    if request.method == 'POST':
        nombre = request.form.get('nombre')
        email = request.form.get('email')
        telefono = request.form.get('telefono')
        password = request.form.get('password')
        rol = request.form.get('rol', 'vendedor')
        
        # Validar que el rol sea uno de los permitidos por el sistema
        roles_permitidos = ['admin', 'vendedor']
        if rol not in roles_permitidos:
            rol = 'vendedor'
        
        # Se previene registrar usuarios con un mismo email para preservar la unicidad de las credenciales de acceso
        if User.query.filter_by(email=email.strip()).first():
            flash('Acción Denegada: Ese correo ya le pertenece a otro usuario.', 'danger')
        else:
            try:
                # Se aplica un hash a la contraseña para evitar guardar texto plano, previniendo exposición en caso de brechas
                sede = request.form.get('sede', 'bogota').strip().lower()
                if sede not in ['bogota', 'bucaramanga']:
                    sede = 'bogota'
                nuevo_usuario = User(
                    nombre=nombre.strip(),
                    email=email.strip(),
                    telefono=telefono.strip() if telefono else None,
                    password_hash=generate_password_hash(password),
                    rol=rol,
                    sede=sede
                )
                db.session.add(nuevo_usuario)
                db.session.commit()
                rol_label = 'Administrador' if rol == 'admin' else ('Vendedor' if rol == 'vendedor' else ('Encargado de Bodega' if rol == 'bodega' else 'Vendedor de Bodega'))
                flash(f"¡Usuario '{nombre}' registrado como '{rol_label}' exitosamente!", "success")
            except Exception as e:
                db.session.rollback()
                flash('Ocurrió un error en la base de datos al intentar registrar al usuario.', 'danger')
            
        return redirect(url_for('admin_bp.vendedores'))
        
    # Se pasa la lista para poblar la tabla HTML de gestión de personal
    # Mostramos todos los usuarios activos del sistema (excluyendo solo registros eliminados)
    lista_vendedores = User.query.filter(User.rol != 'eliminado').order_by(User.rol == 'admin', User.nombre).all()
    return render_template('admin/vendedores.html', vendedores=lista_vendedores)

@admin_bp.route('/vendedores/<int:id>/eliminar', methods=['POST'])
@login_required
@admin_required
def eliminar_vendedor(id):
    usuario = User.query.get_or_404(id)
    if usuario.id == current_user.id:
        flash("Acción Denegada: No puedes eliminar tu propia cuenta de usuario.", "danger")
        return redirect(url_for('admin_bp.vendedores'))
        
    try:
        # En lugar de hacer un delete() duro que rompe las llaves foráneas (ventas, facturas), hacemos un soft delete
        usuario.rol = 'eliminado'
        usuario.email = f"eliminado_{usuario.id}_{usuario.email}"
        db.session.commit()
        flash(f"¡Usuario '{usuario.nombre}' eliminado exitosamente!", "success")
    except Exception as e:
        db.session.rollback()
        flash("Ocurrió un error al intentar eliminar el usuario.", "danger")
        
    return redirect(url_for('admin_bp.vendedores'))

@admin_bp.route('/vendedores/<int:id>/editar', methods=['POST'])
@login_required
@admin_required
def editar_vendedor(id):
    usuario = User.query.get_or_404(id)
    nombre = request.form.get('nombre', '').strip()
    email = request.form.get('email', '').strip()
    telefono = request.form.get('telefono', '').strip()
    rol = request.form.get('rol', '').strip()
    nueva_password = request.form.get('password', '').strip()

    if not nombre or not email:
        flash("El nombre y el correo empresarial son obligatorios.", "danger")
        return redirect(url_for('admin_bp.vendedores'))

    # Validar duplicados de correo en usuarios activos
    usuario_existente = User.query.filter(User.email == email, User.id != id, User.rol != 'eliminado').first()
    if usuario_existente:
        flash(f"El correo '{email}' ya se encuentra registrado por otro usuario en el sistema.", "danger")
        return redirect(url_for('admin_bp.vendedores'))

    roles_permitidos = ['admin', 'vendedor']
    if rol in roles_permitidos:
        # Si el admin actual se edita a sí mismo, no permitir quitarse el rol de admin
        if usuario.id == current_user.id and rol != 'admin':
            flash("No puedes retirar tu propio rol de Administrador.", "warning")
        else:
            usuario.rol = rol

    usuario.nombre = nombre
    usuario.email = email
    usuario.telefono = telefono
    sede = request.form.get('sede', 'bogota').strip().lower()
    if sede in ['bogota', 'bucaramanga']:
        usuario.sede = sede

    if nueva_password:
        usuario.password_hash = generate_password_hash(nueva_password)

    try:
        db.session.commit()
        flash(f"¡Credenciales y perfil de '{usuario.nombre}' actualizados exitosamente!", "success")
    except Exception as e:
        db.session.rollback()
        flash("Ocurrió un error al actualizar la información del usuario.", "danger")

    return redirect(url_for('admin_bp.vendedores'))

@admin_bp.route('/dashboard')
@login_required
@admin_required
def dashboard():
    hoy = obtener_hora_bogota()

    meses_nombres = {
        1: 'Enero', 2: 'Febrero', 3: 'Marzo', 4: 'Abril',
        5: 'Mayo', 6: 'Junio', 7: 'Julio', 8: 'Agosto',
        9: 'Septiembre', 10: 'Octubre', 11: 'Noviembre', 12: 'Diciembre'
    }

    # Determinar el tipo de filtro
    socio_id_filtro = request.args.get('socio_id', type=int)
    socios = Socio.query.filter_by(activo=True).order_by(Socio.id).all()
    socio_activo_obj = Socio.query.get(socio_id_filtro) if socio_id_filtro else None

    filtro_tipo = request.args.get('filtro_tipo')
    if not filtro_tipo:
        if 'fecha_dia' in request.args:
            filtro_tipo = 'dia'
        elif 'fecha_semana' in request.args:
            filtro_tipo = 'semana'
        elif 'quincena_num' in request.args:
            filtro_tipo = 'quincena'
        elif 'fecha_inicio' in request.args or 'fecha_fin' in request.args:
            filtro_tipo = 'personalizado'
        else:
            filtro_tipo = 'mes'

    fecha_dia_str = request.args.get('fecha_dia', hoy.strftime('%Y-%m-%d'))
    fecha_semana_str = request.args.get('fecha_semana', hoy.strftime('%Y-%m-%d'))
    fecha_inicio_str = request.args.get('fecha_inicio', hoy.strftime('%Y-%m-01'))
    fecha_fin_str = request.args.get('fecha_fin', hoy.strftime('%Y-%m-%d'))

    try:
        mes = int(request.args.get('mes', hoy.month))
        if not (1 <= mes <= 12):
            mes = hoy.month
    except (ValueError, TypeError):
        mes = hoy.month

    try:
        anio = int(request.args.get('anio', hoy.year))
        if anio < 2020 or anio > 2035:
            anio = hoy.year
    except (ValueError, TypeError):
        anio = hoy.year

    try:
        quincena_num = int(request.args.get('quincena_num', 1 if hoy.day <= 15 else 2))
        if quincena_num not in [1, 2]:
            quincena_num = 1 if hoy.day <= 15 else 2
    except (ValueError, TypeError):
        quincena_num = 1 if hoy.day <= 15 else 2

    # Cálculo de fechas según filtro
    if filtro_tipo == 'dia':
        try:
            dt_dia = datetime.strptime(fecha_dia_str, '%Y-%m-%d')
        except ValueError:
            dt_dia = hoy
            fecha_dia_str = hoy.strftime('%Y-%m-%d')
        inicio_filtro = datetime(dt_dia.year, dt_dia.month, dt_dia.day, 0, 0, 0)
        fin_filtro = datetime(dt_dia.year, dt_dia.month, dt_dia.day, 23, 59, 59, 999999)
        es_hoy = (dt_dia.date() == hoy.date())
        label_periodo = f"{'Hoy, ' if es_hoy else ''}{dt_dia.day} de {meses_nombres.get(dt_dia.month)} {dt_dia.year}"
        badge_periodo = "Hoy" if es_hoy else dt_dia.strftime('%d/%m/%Y')
        tipo_periodo_nombre = "Día"

    elif filtro_tipo == 'semana':
        try:
            dt_sem = datetime.strptime(fecha_semana_str, '%Y-%m-%d')
        except ValueError:
            dt_sem = hoy
            fecha_semana_str = hoy.strftime('%Y-%m-%d')
        lunes = dt_sem.date() - timedelta(days=dt_sem.weekday())
        domingo = lunes + timedelta(days=6)
        inicio_filtro = datetime(lunes.year, lunes.month, lunes.day, 0, 0, 0)
        fin_filtro = datetime(domingo.year, domingo.month, domingo.day, 23, 59, 59, 999999)
        label_periodo = f"Semana del {lunes.day} {meses_nombres.get(lunes.month)[:3]} al {domingo.day} {meses_nombres.get(domingo.month)[:3]} {domingo.year}"
        badge_periodo = f"{lunes.strftime('%d/%m')} - {domingo.strftime('%d/%m')}"
        tipo_periodo_nombre = "Semana"

    elif filtro_tipo == 'quincena':
        ultimo_dia_mes = calendar.monthrange(anio, mes)[1]
        if quincena_num == 1:
            inicio_filtro = datetime(anio, mes, 1, 0, 0, 0)
            fin_filtro = datetime(anio, mes, 15, 23, 59, 59, 999999)
            label_periodo = f"1ª Quincena de {meses_nombres.get(mes)} {anio} (1 al 15)"
            badge_periodo = f"1ª Q. {meses_nombres.get(mes)[:3]}"
        else:
            inicio_filtro = datetime(anio, mes, 16, 0, 0, 0)
            fin_filtro = datetime(anio, mes, ultimo_dia_mes, 23, 59, 59, 999999)
            label_periodo = f"2ª Quincena de {meses_nombres.get(mes)} {anio} (16 al {ultimo_dia_mes})"
            badge_periodo = f"2ª Q. {meses_nombres.get(mes)[:3]}"
        tipo_periodo_nombre = "Quincena"

    elif filtro_tipo == 'personalizado':
        try:
            dt_ini = datetime.strptime(fecha_inicio_str, '%Y-%m-%d')
        except ValueError:
            dt_ini = hoy.replace(day=1)
            fecha_inicio_str = dt_ini.strftime('%Y-%m-%d')
        try:
            dt_fin = datetime.strptime(fecha_fin_str, '%Y-%m-%d')
        except ValueError:
            dt_fin = hoy
            fecha_fin_str = dt_fin.strftime('%Y-%m-%d')
        if dt_fin < dt_ini:
            dt_ini, dt_fin = dt_fin, dt_ini
            fecha_inicio_str, fecha_fin_str = dt_ini.strftime('%Y-%m-%d'), dt_fin.strftime('%Y-%m-%d')
        inicio_filtro = datetime(dt_ini.year, dt_ini.month, dt_ini.day, 0, 0, 0)
        fin_filtro = datetime(dt_fin.year, dt_fin.month, dt_fin.day, 23, 59, 59, 999999)
        label_periodo = f"Del {dt_ini.strftime('%d/%m/%Y')} al {dt_fin.strftime('%d/%m/%Y')}"
        badge_periodo = f"{dt_ini.strftime('%d/%m')} - {dt_fin.strftime('%d/%m')}"
        tipo_periodo_nombre = "Personalizado"

    else: # mes
        filtro_tipo = 'mes'
        ultimo_dia_mes = calendar.monthrange(anio, mes)[1]
        inicio_filtro = datetime(anio, mes, 1, 0, 0, 0)
        fin_filtro = datetime(anio, mes, ultimo_dia_mes, 23, 59, 59, 999999)
        label_periodo = f"{meses_nombres.get(mes)} {anio}"
        badge_periodo = f"{meses_nombres.get(mes)} {anio}"
        tipo_periodo_nombre = "Mes"

    # 1. Ventas e Ingresos del Periodo (respetando filtro de socio si está activo)
    detalles_todos_rango = SaleDetail.query.join(Sale).filter(
        Sale.fecha_venta >= inicio_filtro,
        Sale.fecha_venta <= fin_filtro
    ).all()

    if socio_id_filtro:
        detalles_en_rango = [d for d in detalles_todos_rango if d.socio_id == socio_id_filtro]
        sale_ids_socio = set(d.sale_id for d in detalles_en_rango)
        ventas_en_rango = [v for v in Sale.query.filter(Sale.id.in_(sale_ids_socio)).all()] if sale_ids_socio else []
        total_ventas = sum((Decimal(str(d.precio_venta_final or 0)) * (d.cantidad_vendida or 0) for d in detalles_en_rango), Decimal('0.00'))
    else:
        detalles_en_rango = detalles_todos_rango
        ventas_en_rango = Sale.query.filter(Sale.fecha_venta >= inicio_filtro, Sale.fecha_venta <= fin_filtro).all()
        total_ventas = sum((v.monto_total or 0) for v in ventas_en_rango)

    conteo_ventas = len(ventas_en_rango)

    # Desglose financiero por método de pago (Efectivo, Nequi, Tarjeta)
    ventas_efectivo = Decimal('0.00')
    ventas_nequi = Decimal('0.00')
    ventas_tarjeta = Decimal('0.00')
    ventas_otros_digital = Decimal('0.00')

    for v in ventas_en_rango:
        if v.pagos and len(v.pagos) > 0:
            for p in v.pagos:
                monto_p = Decimal(str(p.monto or 0))
                m = (p.metodo_pago or '').lower().strip()
                if m == 'efectivo':
                    ventas_efectivo += monto_p
                elif m == 'nequi':
                    ventas_nequi += monto_p
                elif m in ['tarjeta', 'bolt', 'bold', 'datafono']:
                    ventas_tarjeta += monto_p
                else:
                    ventas_otros_digital += monto_p
        elif not v.es_credito:
            monto_v = Decimal(str(v.monto_total or 0))
            m = (v.metodo_pago or '').lower().strip()
            if m == 'efectivo':
                ventas_efectivo += monto_v
            elif m == 'nequi':
                ventas_nequi += monto_v
            elif m in ['tarjeta', 'bolt', 'bold', 'datafono']:
                ventas_tarjeta += monto_v
            else:
                ventas_otros_digital += monto_v

    # Sumar abonos posteriores de cartera recibidos en este rango de fechas
    abonos_q = CreditPayment.query.filter(
        CreditPayment.fecha_pago >= inicio_filtro,
        CreditPayment.fecha_pago <= fin_filtro,
        CreditPayment.observacion != 'Abono inicial en POS'
    )
    if socio_id_filtro:
        abonos_q = abonos_q.join(Sale).join(SaleDetail).filter(SaleDetail.socio_id == socio_id_filtro).distinct()
    for ab in abonos_q.all():
        monto_ab = Decimal(str(ab.monto or 0))
        if socio_id_filtro and ab.venta and float(ab.venta.monto_total or 0) > 0:
            prop_s = sum(
                Decimal(str(d.precio_venta_final or 0)) * (d.cantidad_vendida or 0)
                for d in ab.venta.detalles if d.socio_id == socio_id_filtro
            ) / Decimal(str(ab.venta.monto_total))
            monto_ab = monto_ab * prop_s
        m = (ab.metodo_pago or '').lower().strip()
        if m == 'efectivo':
            ventas_efectivo += monto_ab
        elif m == 'nequi':
            ventas_nequi += monto_ab
        elif m in ['tarjeta', 'bolt', 'bold', 'datafono']:
            ventas_tarjeta += monto_ab
        else:
            ventas_otros_digital += monto_ab

    ventas_transferencia = ventas_nequi + ventas_tarjeta + ventas_otros_digital
    ventas_bancolombia = Decimal('0.00')
    ventas_daviplata = Decimal('0.00')
    ventas_bolt = ventas_tarjeta
    ticket_promedio = (float(total_ventas) / conteo_ventas) if conteo_ventas > 0 else 0.0

    # 2. Unidades y Mercancía Vendida en el Periodo
    unidades_vendidas = sum(d.cantidad_vendida for d in detalles_en_rango)
    referencias_vendidas = len(set(d.product_id for d in detalles_en_rango if d.product_id))
    prod_q = Product.query.filter(Product.activo.is_(True))
    if socio_id_filtro:
        prod_q = prod_q.filter(Product.socio_id == socio_id_filtro)
    total_productos = prod_q.count()

    # Valor de inventario actual (global o filtrado por socio)
    productos_activos_filtro = prod_q.all()
    valor_inventario_costo = 0.0
    valor_inventario_venta = 0.0
    for p in productos_activos_filtro:
        if p.variantes:
            for v in p.variantes:
                st = v.cantidad_stock or 0
                valor_inventario_costo += float(v.precio_costo if v.precio_costo is not None else (p.precio_costo or 0)) * st
                valor_inventario_venta += float(v.precio_sugerido if v.precio_sugerido is not None else (p.precio_sugerido or 0)) * st
        else:
            st = p.cantidad_stock or 0
            valor_inventario_costo += float(p.precio_costo or 0) * st
            valor_inventario_venta += float(p.precio_sugerido or 0) * st

    # 3. Gastos Operativos del Periodo
    gastos_todos_rango = Expense.query.filter(
        Expense.fecha_gasto >= inicio_filtro,
        Expense.fecha_gasto <= fin_filtro
    ).all()
    num_socios = max(len(socios), 1)
    if socio_id_filtro:
        gastos_propios_sel = sum((Decimal(str(g.monto or 0)) for g in gastos_todos_rango if g.socio_id == socio_id_filtro), Decimal('0.00'))
        gastos_compartidos_sel = sum((Decimal(str(g.monto or 0)) for g in gastos_todos_rango if g.socio_id is None), Decimal('0.00')) / Decimal(num_socios)
        gastos_en_rango = [g for g in gastos_todos_rango if g.socio_id == socio_id_filtro or g.socio_id is None]
        total_gastos = gastos_propios_sel + gastos_compartidos_sel
        conteo_gastos = len(gastos_en_rango)
        gastos_diarios = sum((Decimal(str(g.monto or 0)) / (Decimal(num_socios) if g.socio_id is None else Decimal('1')) for g in gastos_en_rango if g.tipo_gasto == 'Gasto Diario'), Decimal('0.00'))
        costos_indirectos = sum((Decimal(str(g.monto or 0)) / (Decimal(num_socios) if g.socio_id is None else Decimal('1')) for g in gastos_en_rango if g.tipo_gasto == 'Costo Indirecto'), Decimal('0.00'))
    else:
        gastos_en_rango = gastos_todos_rango
        total_gastos = sum((g.monto or 0) for g in gastos_en_rango)
        conteo_gastos = len(gastos_en_rango)
        gastos_diarios = sum((g.monto or 0) for g in gastos_en_rango if g.tipo_gasto == 'Gasto Diario')
        costos_indirectos = sum((g.monto or 0) for g in gastos_en_rango if g.tipo_gasto == 'Costo Indirecto')

    # 4. Utilidad / Ganancia Real del Periodo (COGS congelado en costo_unitario)
    costos_directos = Decimal('0.00')
    for d in detalles_en_rango:
        if d.costo_unitario is not None and float(d.costo_unitario) > 0:
            costos_directos += Decimal(str(d.costo_unitario)) * d.cantidad_vendida
        elif d.nombre_manual:
            costos_directos += Decimal(str(d.precio_costo_manual or 0)) * d.cantidad_vendida
        elif d.variant_id and d.variante and d.producto:
            costo_u = d.variante.precio_costo if d.variante.precio_costo is not None else (d.producto.precio_costo or 0)
            costos_directos += Decimal(str(costo_u)) * d.cantidad_vendida
        elif d.product_id and d.producto:
            costos_directos += Decimal(str(d.producto.precio_costo or 0)) * d.cantidad_vendida
    utilidad_neta = float(total_ventas) - float(costos_directos) - float(total_gastos)

    # 4B. Resumen Comparativo y Liquidación por Socio (Santiago vs. Sebastián)
    gastos_compartidos_total = sum((float(g.monto or 0) for g in gastos_todos_rango if g.socio_id is None), 0.0)
    gasto_compartido_por_socio = gastos_compartidos_total / num_socios
    todos_productos_activos = Product.query.filter(Product.activo.is_(True)).all()

    # Cartera pendiente por cobrar (créditos activos en todo el sistema, prorrateados por socio en ventas mixtas)
    creditos_pendientes = Sale.query.filter(Sale.es_credito.is_(True), Sale.saldo_pendiente > 0).all()
    cartera_por_cobrar_total = sum(float(v.saldo_pendiente or 0) for v in creditos_pendientes)
    cartera_por_socio = {s.id: 0.0 for s in socios}
    for vc in creditos_pendientes:
        tot_vc = float(vc.monto_total or 0)
        if tot_vc > 0:
            ratio_pend = float(vc.saldo_pendiente or 0) / tot_vc
            for d in vc.detalles:
                if d.socio_id in cartera_por_socio:
                    cartera_por_socio[d.socio_id] += (float(d.precio_venta_final or 0) * (d.cantidad_vendida or 0)) * ratio_pend
    if socio_id_filtro and socio_id_filtro in cartera_por_socio:
        cartera_por_cobrar_vista = cartera_por_socio[socio_id_filtro]
    else:
        cartera_por_cobrar_vista = cartera_por_cobrar_total

    resumen_socios = []
    for s in socios:
        det_propios = [d for d in detalles_todos_rango if d.socio_id == s.id and not d.es_venta_cruzada]
        det_cruz_dueno = [d for d in detalles_todos_rango if d.socio_id == s.id and d.es_venta_cruzada]
        det_cruz_vend = [d for d in detalles_todos_rango if d.socio_vendedor_id == s.id and d.es_venta_cruzada]

        uds_s = sum(d.cantidad_vendida for d in det_propios) + sum(d.cantidad_vendida for d in det_cruz_dueno)

        # Ingresos brutos propios (cuando vende el dueño o Paula)
        ventas_propias = sum(float(d.precio_venta_final or 0) * (d.cantidad_vendida or 0) for d in det_propios)

        # Cuando otro socio vende mi perfume: recupero mi costo + mi 50% de utilidad
        ingresos_como_dueno_cruzada = sum(
            (float(d.costo_unitario or 0) * (d.cantidad_vendida or 0)) + float(d.utilidad_dueno or 0)
            for d in det_cruz_dueno
        )
        # Cuando yo vendo un perfume del otro socio: recibo mi 50% de utilidad
        comisiones_cruzadas_s = sum(float(d.utilidad_vendedor or 0) for d in det_cruz_vend)

        ventas_s = ventas_propias + ingresos_como_dueno_cruzada + comisiones_cruzadas_s

        costo_s = 0.0
        for d in det_propios + det_cruz_dueno:
            if d.costo_unitario is not None and float(d.costo_unitario) > 0:
                costo_s += float(d.costo_unitario) * d.cantidad_vendida
            elif d.nombre_manual:
                costo_s += float(d.precio_costo_manual or 0) * d.cantidad_vendida
            elif d.variante and d.producto:
                cu = d.variante.precio_costo if d.variante.precio_costo is not None else (d.producto.precio_costo or 0)
                costo_s += float(cu) * d.cantidad_vendida
            elif d.producto:
                costo_s += float(d.producto.precio_costo or 0) * d.cantidad_vendida

        gastos_propios_s = sum(float(g.monto or 0) for g in gastos_todos_rango if g.socio_id == s.id)
        total_gastos_s = gastos_propios_s + gasto_compartido_por_socio
        ganancia_bruta_s = ventas_s - costo_s
        ganancia_neta_s = ganancia_bruta_s - total_gastos_s
        liquidacion_s = ventas_s - total_gastos_s

        prods_s = [p for p in todos_productos_activos if p.socio_id == s.id]
        inv_costo_s = 0.0
        inv_venta_s = 0.0
        inv_uds_s = 0
        for p in prods_s:
            if p.variantes:
                for v in p.variantes:
                    st = v.cantidad_stock or 0
                    inv_uds_s += st
                    inv_costo_s += float(v.precio_costo if v.precio_costo is not None else (p.precio_costo or 0)) * st
                    inv_venta_s += float(v.precio_sugerido if v.precio_sugerido is not None else (p.precio_sugerido or 0)) * st
            else:
                st = p.cantidad_stock or 0
                inv_uds_s += st
                inv_costo_s += float(p.precio_costo or 0) * st
                inv_venta_s += float(p.precio_sugerido or 0) * st

        resumen_socios.append({
            'id': s.id,
            'nombre': s.nombre,
            'color_badge': s.color_badge,
            'unidades_vendidas': uds_s,
            'ventas_brutas': ventas_s,
            'costo_vendido': costo_s,
            'ganancia_bruta': ganancia_bruta_s,
            'comisiones_cruzadas': comisiones_cruzadas_s,
            'gastos_propios': gastos_propios_s,
            'gastos_compartidos': gasto_compartido_por_socio,
            'total_gastos': total_gastos_s,
            'ganancia_neta': ganancia_neta_s,
            'liquidacion_neta': liquidacion_s,
            'cartera_pendiente': cartera_por_socio.get(s.id, 0.0),
            'inv_unidades': inv_uds_s,
            'inv_costo': inv_costo_s,
            'inv_venta': inv_venta_s,
        })

    # 5. Maneos (Préstamos) del Periodo y Estado Global
    maneos_en_rango = Maneo.query.filter(
        Maneo.fecha_prestamo >= inicio_filtro,
        Maneo.fecha_prestamo <= fin_filtro
    ).all()
    maneos_periodo_count = len(maneos_en_rango)
    maneos_periodo_monto = sum(m.subtotal_calculado for m in maneos_en_rango)
    maneos_activos = Maneo.query.filter_by(estado='PENDIENTE').count()

    # 6. Alertas de Stock y Ajustes del Periodo
    productos_bajo_stock = Product.query.filter(Product.activo.is_(True), Product.cantidad_stock <= 10).count()
    ajustes_periodo = StockAdjustment.query.filter(
        StockAdjustment.fecha_ajuste >= inicio_filtro,
        StockAdjustment.fecha_ajuste <= fin_filtro
    ).count()

    # 7. Proveedores del Periodo
    pagos_prov_en_rango = ProviderPayment.query.filter(
        ProviderPayment.fecha_pago >= inicio_filtro,
        ProviderPayment.fecha_pago <= fin_filtro
    ).all()
    pagos_proveedores_periodo = sum((p.monto_abonado or 0) for p in pagos_prov_en_rango)
    conteo_pagos_prov = len(pagos_prov_en_rango)

    # 8. Aprobaciones de Precios del Periodo y Estado Global
    aprobaciones_en_rango = PriceApproval.query.filter(
        PriceApproval.fecha_solicitud >= inicio_filtro,
        PriceApproval.fecha_solicitud <= fin_filtro
    ).all()
    total_aprobaciones_periodo = len(aprobaciones_en_rango)
    aprobadas_periodo = sum(1 for a in aprobaciones_en_rango if a.estado in ('aprobado', 'utilizada'))
    rechazadas_periodo = sum(1 for a in aprobaciones_en_rango if a.estado == 'rechazado')
    pendientes_activas = PriceApproval.query.filter_by(estado='pendiente').count()

    return render_template('admin/dashboard.html',
                           filtro_tipo=filtro_tipo,
                           fecha_dia=fecha_dia_str,
                           fecha_semana=fecha_semana_str,
                           fecha_inicio=fecha_inicio_str,
                           fecha_fin=fecha_fin_str,
                           quincena_num=quincena_num,
                           mes=mes,
                           anio=anio,
                           socios=socios,
                           socio_id_filtro=socio_id_filtro,
                           socio_activo_obj=socio_activo_obj,
                           resumen_socios=resumen_socios,
                           cartera_por_cobrar=cartera_por_cobrar_vista,
                           valor_inventario_costo=valor_inventario_costo,
                           valor_inventario_venta=valor_inventario_venta,
                           label_periodo=label_periodo,
                           badge_periodo=badge_periodo,
                           tipo_periodo_nombre=tipo_periodo_nombre,
                           inicio_filtro=inicio_filtro,
                           fin_filtro=fin_filtro,
                           # Tarjeta 1: Ingresos
                           total_ventas=total_ventas,
                           conteo_ventas=conteo_ventas,
                           ventas_efectivo=ventas_efectivo,
                           ventas_transferencia=ventas_transferencia,
                           ventas_nequi=ventas_nequi,
                           ventas_tarjeta=ventas_tarjeta,
                           ventas_bancolombia=ventas_bancolombia,
                           ventas_daviplata=ventas_daviplata,
                           ventas_bolt=ventas_bolt,
                           ticket_promedio=ticket_promedio,
                           # Tarjeta 2: Unidades vendidas y catálogo
                           unidades_vendidas=unidades_vendidas,
                           referencias_vendidas=referencias_vendidas,
                           total_productos=total_productos,
                           # Tarjeta 3: Gastos
                           total_gastos=total_gastos,
                           conteo_gastos=conteo_gastos,
                           gastos_diarios=gastos_diarios,
                           costos_indirectos=costos_indirectos,
                           # Tarjeta 4: Utilidad
                           utilidad_neta=utilidad_neta,
                           costos_directos=float(costos_directos),
                           # Tarjeta 5: Maneos
                           maneos_periodo_count=maneos_periodo_count,
                           maneos_periodo_monto=maneos_periodo_monto,
                           maneos_activos=maneos_activos,
                           # Tarjeta 6: Alertas de Stock
                           productos_bajo_stock=productos_bajo_stock,
                           ajustes_periodo=ajustes_periodo,
                           # Tarjeta 7: Proveedores
                           pagos_proveedores_periodo=pagos_proveedores_periodo,
                           conteo_pagos_prov=conteo_pagos_prov,
                           # Tarjeta 8: Aprobaciones de Precios
                           total_aprobaciones_periodo=total_aprobaciones_periodo,
                           aprobadas_periodo=aprobadas_periodo,
                           rechazadas_periodo=rechazadas_periodo,
                           pendientes_activas=pendientes_activas,
                           # Retrocompatibilidad
                           nombre_mes=meses_nombres.get(mes, 'Mes Actual'))

@admin_bp.route('/ventas-cruzadas/<int:detail_id>/visto', methods=['POST'])
@login_required
@admin_required
def marcar_venta_cruzada_vista(detail_id):
    detalle = SaleDetail.query.get_or_404(detail_id)
    detalle.notificacion_vista = True
    db.session.commit()
    flash('Notificación de venta cruzada marcada como vista.', 'success')
    return redirect(url_for('admin_bp.dashboard'))

@admin_bp.route('/ventas-cruzadas/marcar-todas', methods=['POST'])
@login_required
@admin_required
def marcar_todas_ventas_cruzadas():
    q = SaleDetail.query.filter(SaleDetail.es_venta_cruzada.is_(True), SaleDetail.notificacion_vista.is_(False))
    if getattr(current_user, 'socio_id', None):
        q = q.filter(SaleDetail.socio_id == current_user.socio_id)
    q.update({SaleDetail.notificacion_vista: True}, synchronize_session=False)
    db.session.commit()
    flash('Todas las notificaciones de ventas cruzadas fueron marcadas como vistas.', 'success')
    return redirect(url_for('admin_bp.dashboard'))

@admin_bp.route('/aprobaciones')
@login_required
@admin_required
def aprobaciones():
    """Vista completa de Historial y Auditoría de Aprobaciones de Precios."""
    # Por requerimiento, por defecto solo se muestran las aprobaciones donde se realizó la venta ('utilizada')
    estado_filtro = request.args.get('estado', 'utilizada')
    vendedor_id = request.args.get('vendedor_id', type=int)
    buscar = request.args.get('buscar', '').strip()
    fecha_inicio_str = request.args.get('fecha_inicio', '')
    fecha_fin_str = request.args.get('fecha_fin', '')

    query = PriceApproval.query

    if estado_filtro and estado_filtro != 'todos':
        query = query.filter(PriceApproval.estado == estado_filtro)

    if vendedor_id:
        query = query.filter(PriceApproval.vendedor_id == vendedor_id)

    if buscar:
        query = query.filter(
            db.or_(
                PriceApproval.nombre_producto.ilike(f'%{buscar}%'),
                PriceApproval.motivo.ilike(f'%{buscar}%'),
                PriceApproval.vendedor.has(User.nombre.ilike(f'%{buscar}%'))
            )
        )

    if fecha_inicio_str:
        try:
            f_ini = datetime.strptime(fecha_inicio_str, '%Y-%m-%d')
            query = query.filter(PriceApproval.fecha_solicitud >= f_ini)
        except ValueError:
            pass

    if fecha_fin_str:
        try:
            f_fin = datetime.strptime(fecha_fin_str, '%Y-%m-%d').replace(hour=23, minute=59, second=59)
            query = query.filter(PriceApproval.fecha_solicitud <= f_fin)
        except ValueError:
            pass

    solicitudes = query.order_by(PriceApproval.fecha_solicitud.desc()).all()

    # Métricas globales para los KPIs
    total_solicitudes = PriceApproval.query.count()
    total_aprobadas = PriceApproval.query.filter(PriceApproval.estado.in_(['aprobado', 'utilizada'])).count()
    total_rechazadas = PriceApproval.query.filter_by(estado='rechazado').count()
    total_pendientes = PriceApproval.query.filter_by(estado='pendiente').count()

    vendedores = User.query.filter(User.rol != 'eliminado').order_by(User.nombre).all()

    return render_template(
        'admin/aprobaciones_historial.html',
        solicitudes=solicitudes,
        total_solicitudes=total_solicitudes,
        total_aprobadas=total_aprobadas,
        total_rechazadas=total_rechazadas,
        total_pendientes=total_pendientes,
        vendedores=vendedores,
        estado_filtro=estado_filtro,
        vendedor_id=vendedor_id,
        buscar=buscar,
        fecha_inicio=fecha_inicio_str,
        fecha_fin=fecha_fin_str
    )

@admin_bp.route('/balance-financiero', methods=['GET', 'POST'])
@login_required
@admin_required
def balance_financiero():
    if request.method == 'POST':
        fecha_inicio_str = request.form.get('fecha_inicio')
        fecha_fin_str = request.form.get('fecha_fin')
    else:
        fecha_inicio_str = request.args.get('fecha_inicio')
        fecha_fin_str = request.args.get('fecha_fin')

    hoy = obtener_hora_bogota()
    import calendar
    if not fecha_inicio_str or not fecha_fin_str:
        # Por defecto, el mes actual
        primer_dia = hoy.replace(day=1)
        ultimo_dia_mes = calendar.monthrange(hoy.year, hoy.month)[1]
        ultimo_dia = hoy.replace(day=ultimo_dia_mes)
        
        fecha_inicio_str = primer_dia.strftime('%Y-%m-%d')
        fecha_fin_str = ultimo_dia.strftime('%Y-%m-%d')

    from datetime import datetime, timedelta
    try:
        inicio_dt = datetime.strptime(fecha_inicio_str, '%Y-%m-%d')
        fin_dt = datetime.strptime(fecha_fin_str, '%Y-%m-%d')
        # Avanzamos límite al inicio del siguiente día matemáticamente
        fin_dt_query = fin_dt + timedelta(days=1)
    except ValueError:
        flash("Formato de fecha inválido.", "danger")
        return redirect(url_for('admin_bp.dashboard'))

    # 1. Ventas Totales
    ventas_query = Sale.query.filter(Sale.fecha_venta >= inicio_dt, Sale.fecha_venta < fin_dt_query).all()
    
    ventas_efectivo = Decimal('0.00')
    ventas_transferencia = Decimal('0.00')
    for v in ventas_query:
        if v.pagos and len(v.pagos) > 0:
            for p in v.pagos:
                m = (p.metodo_pago or '').lower().strip()
                monto_p = Decimal(str(p.monto or 0))
                if m == 'efectivo':
                    ventas_efectivo += monto_p
                else:
                    ventas_transferencia += monto_p
        else:
            m = (v.metodo_pago or '').lower().strip()
            monto_v = Decimal(str(v.monto_total or 0))
            if m == 'efectivo':
                ventas_efectivo += monto_v
            else:
                ventas_transferencia += monto_v

    total_ingresos = ventas_efectivo + ventas_transferencia

    # 2. Costo de Mercancía Vendida (COGS)
    detalles_query = SaleDetail.query.join(Sale).filter(
        Sale.fecha_venta >= inicio_dt,
        Sale.fecha_venta < fin_dt_query
    ).all()
    
    costos_directos = Decimal('0.00')
    for d in detalles_query:
        if d.nombre_manual:
            # Producto manual prestado
            costos_directos += (d.precio_costo_manual or 0) * d.cantidad_vendida
        elif d.variant_id:
            # Producto con variante: Priorizar costo de variante, luego producto
            v = d.variante
            p = d.producto
            if v and p:
                costo_u = v.precio_costo if v.precio_costo is not None else (p.precio_costo or 0)
                costos_directos += Decimal(str(costo_u)) * d.cantidad_vendida
        elif d.product_id:
            # Producto base sin variante
            p = d.producto
            if p:
                costos_directos += (p.precio_costo or 0) * d.cantidad_vendida

    # 3. Costos Indirectos y Gastos Operativos
    gastos_query = Expense.query.filter(Expense.fecha_gasto >= inicio_dt, Expense.fecha_gasto < fin_dt_query).all()
    
    costos_indirectos = sum(g.monto for g in gastos_query if g.tipo_gasto == 'Costo Indirecto')
    gastos_operacionales = sum(g.monto for g in gastos_query if g.tipo_gasto == 'Gasto Diario')
    
    total_salidas = float(costos_directos) + float(costos_indirectos) + float(gastos_operacionales)
    balance_neto = float(total_ingresos) - total_salidas

    # 4. Desglose de Bodega y Cartera Mayorista (B2B)
    facturas_bodega_periodo = FacturaBodega.query.filter(
        FacturaBodega.fecha_subida >= inicio_dt,
        FacturaBodega.fecha_subida < fin_dt_query
    ).all()
    bodega_contado = sum((f.monto_total for f in facturas_bodega_periodo if f.modalidad == 'contado'), Decimal('0'))
    bodega_credito = sum((f.monto_total for f in facturas_bodega_periodo if f.modalidad == 'credito'), Decimal('0'))

    abonos_bodega_periodo = AbonoBodega.query.filter(
        AbonoBodega.fecha_abono >= inicio_dt,
        AbonoBodega.fecha_abono < fin_dt_query
    ).all()
    bodega_abonos = sum((a.monto for a in abonos_bodega_periodo), Decimal('0'))

    clientes_todos = Cliente.query.all()
    bodega_cartera_pendiente = sum((c.deuda_total for c in clientes_todos if c.deuda_total > 0), Decimal('0'))

    datos_financieros = {
        'ventas_efectivo': float(ventas_efectivo),
        'ventas_transferencia': float(ventas_transferencia),
        'total_ingresos': float(total_ingresos),
        'costos_directos': float(costos_directos),
        'costos_indirectos': float(costos_indirectos),
        'gastos_operacionales': float(gastos_operacionales),
        'total_salidas': total_salidas,
        'balance_neto': balance_neto,
        'bodega_contado': float(bodega_contado),
        'bodega_credito': float(bodega_credito),
        'bodega_abonos': float(bodega_abonos),
        'bodega_cartera_pendiente': float(bodega_cartera_pendiente)
    }

    return render_template(
        'admin/balance_reporte.html',
        fecha_inicio=fecha_inicio_str,
        fecha_fin=fecha_fin_str,
        fecha_generacion=hoy.strftime('%Y-%m-%d %H:%M'),
        datos=datos_financieros
    )

@admin_bp.route('/arqueo', methods=['GET'])
@login_required
@admin_required
def arqueo_caja():
    return redirect(url_for('arqueo_bp.nuevo'))

@admin_bp.route('/arqueo/cerrar', methods=['POST'])
@login_required
@admin_required
def cierre_caja():
    hoy = obtener_hora_bogota().date()
    
    # Prevent double closing
    if ArqueoCaja.query.filter(db.func.date(ArqueoCaja.fecha_arqueo) == hoy).first():
        flash('La caja ya fue cerrada el día de hoy.', 'warning')
        return redirect(url_for('admin_bp.arqueo_caja'))

    base_inicial = request.form.get('base_inicial', 0)
    gastos_dia = request.form.get('gastos_dia', 0)
    efectivo_fisico = request.form.get('efectivo_fisico', 0)
    observaciones_diferencia = request.form.get('observaciones_diferencia', '')

    # Re-calculate totals
    inicio_dia = datetime.combine(hoy, datetime.min.time())
    fin_dia = inicio_dia + timedelta(days=1)
    
    ventas = Sale.query.filter(Sale.fecha_venta >= inicio_dia, Sale.fecha_venta < fin_dia).all()
    total_efectivo = 0.0
    total_digital = 0.0
    for venta in ventas:
        for pago in venta.pagos:
            if pago.metodo_pago.lower() == 'efectivo':
                total_efectivo += float(pago.monto)
            else:
                total_digital += float(pago.monto)

    # Save to DB
    nuevo_arqueo = ArqueoCaja(
        vendedor_id=current_user.id,
        fecha_arqueo=hoy,
        base_inicial=float(base_inicial),
        gastos_del_dia=float(gastos_dia),
        total_efectivo_sistema=total_efectivo,
        total_transferencia_sistema=total_digital,
        efectivo_fisico_contado=float(efectivo_fisico),
        observaciones_diferencia=observaciones_diferencia.strip()
    )
    
    try:
        db.session.add(nuevo_arqueo)
        db.session.commit()
        flash('Caja cerrada exitosamente.', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error al cerrar la caja: {str(e)}', 'danger')

    return redirect(url_for('admin_bp.arqueo_caja'))
