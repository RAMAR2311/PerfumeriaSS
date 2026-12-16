from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from flask_login import login_required, current_user
from decimal import Decimal
from models import db, Cliente, Maneo, Product, ProductVariant, Sale, SaleDetail, SalePayment, StockAdjustment, CreditPayment, CreditReturn, Socio, obtener_hora_bogota

clientes_bp = Blueprint('clientes_bp', __name__)

@clientes_bp.route('/', methods=['GET'])
@login_required
def index():
    q = request.args.get('q', '').strip()
    filtro = request.args.get('filtro', 'todos').strip()
    socio_id_filtro = request.args.get('socio_id', type=int)
    socios = Socio.query.filter_by(activo=True).order_by(Socio.id).all()

    query = Cliente.query
    if q:
        from sqlalchemy import or_
        query = query.filter(
            or_(
                Cliente.nombre_o_razon_social.ilike(f'%{q}%'),
                Cliente.telefono.ilike(f'%{q}%'),
                Cliente.contacto_persona.ilike(f'%{q}%'),
                Cliente.local_numero.ilike(f'%{q}%'),
                Cliente.documento_o_nit.ilike(f'%{q}%')
            )
        )

    todos_los_clientes = Cliente.query.filter(Cliente.activo.is_(True)).all()
    # Cartera / Créditos: solo clientes que tienen o han tenido ventas a crédito
    clientes_cartera = [c for c in todos_los_clientes if any(v.es_credito for v in c.ventas)]

    def _saldo_para_vista(cli):
        if not socio_id_filtro:
            return cli.saldo_credito_pendiente
        return sum(d['monto'] for d in cli.deuda_por_socio if d['socio_id'] == socio_id_filtro)

    if socio_id_filtro:
        clientes_cartera_vista = [
            c for c in clientes_cartera
            if c.socio_id == socio_id_filtro or any(d['socio_id'] == socio_id_filtro for d in c.deuda_por_socio)
        ]
    else:
        clientes_cartera_vista = clientes_cartera

    total_clientes = len(clientes_cartera_vista)
    cartera_total_cobrar = sum(_saldo_para_vista(c) for c in clientes_cartera_vista)
    clientes_con_deuda_count = sum(1 for c in clientes_cartera_vista if _saldo_para_vista(c) > 0)

    lista_clientes = [
        c for c in query.filter(Cliente.activo.is_(True)).order_by(Cliente.nombre_o_razon_social.asc()).all()
        if any(v.es_credito for v in c.ventas)
    ]

    if socio_id_filtro:
        lista_clientes = [
            c for c in lista_clientes
            if c.socio_id == socio_id_filtro or any(d['socio_id'] == socio_id_filtro for d in c.deuda_por_socio)
        ]

    if filtro == 'con_deuda':
        lista_clientes = [c for c in lista_clientes if _saldo_para_vista(c) > 0]
    elif filtro == 'al_dia':
        lista_clientes = [c for c in lista_clientes if _saldo_para_vista(c) == 0]

    return render_template(
        'clientes/index.html',
        clientes=lista_clientes,
        total_clientes=total_clientes,
        cartera_total_cobrar=cartera_total_cobrar,
        clientes_con_deuda_count=clientes_con_deuda_count,
        q=q,
        filtro=filtro,
        socios=socios,
        socio_id_filtro=socio_id_filtro
    )


@clientes_bp.route('/<int:id>/asignar_socio', methods=['POST'])
@login_required
def asignar_socio(id):
    """Permite asignar o cambiar rápidamente el socio dueño del cliente desde el Directorio."""
    cliente = Cliente.query.get_or_404(id)
    socio_id = request.form.get('socio_id', type=int) or None
    cliente.socio_id = socio_id
    try:
        db.session.commit()
        socio_txt = cliente.socio.nombre if cliente.socio else 'Boutique / Compartido'
        flash(f'Cliente "{cliente.nombre}" asignado a {socio_txt}.', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error al asignar socio: {str(e)}', 'danger')
    q = request.form.get('q', '')
    socio_filtro = request.form.get('socio_id_filtro', '')
    return redirect(url_for('clientes_bp.directorio', q=q, socio_id=socio_filtro or None))


@clientes_bp.route('/directorio', methods=['GET'])
@login_required
def directorio():
    """Directorio general de compradores (independiente de la cartera de crédito)."""
    q = request.args.get('q', '').strip()
    socio_id_filtro = request.args.get('socio_id', type=int)
    socios = Socio.query.filter_by(activo=True).order_by(Socio.id).all()

    query = Cliente.query.filter(Cliente.activo.is_(True))
    if socio_id_filtro:
        query = query.filter(Cliente.socio_id == socio_id_filtro)
    if q:
        from sqlalchemy import or_
        query = query.filter(
            or_(
                Cliente.nombre_o_razon_social.ilike(f'%{q}%'),
                Cliente.telefono.ilike(f'%{q}%'),
                Cliente.documento_o_nit.ilike(f'%{q}%'),
                Cliente.email.ilike(f'%{q}%')
            )
        )

    compradores = query.order_by(Cliente.nombre_o_razon_social.asc()).all()
    todos_q = Cliente.query.filter(Cliente.activo.is_(True))
    if socio_id_filtro:
        todos_q = todos_q.filter(Cliente.socio_id == socio_id_filtro)
    todos = todos_q.all()
    total_compradores = len(todos)
    compradores_con_compras = sum(1 for c in todos if len(c.ventas) > 0)
    total_facturado = sum(
        sum(float(v.monto_total or 0) for v in c.ventas)
        for c in todos
    )

    resumen_clientes = []
    for c in compradores:
        num_compras = len(c.ventas)
        total_c = sum(float(v.monto_total or 0) for v in c.ventas)
        ultima = c.ventas[0].fecha_venta if c.ventas else None
        resumen_clientes.append({
            'cliente': c,
            'num_compras': num_compras,
            'total_comprado': total_c,
            'ultima_compra': ultima
        })

    return render_template(
        'clientes/directorio.html',
        resumen_clientes=resumen_clientes,
        total_compradores=total_compradores,
        compradores_con_compras=compradores_con_compras,
        total_facturado=total_facturado,
        q=q,
        socios=socios,
        socio_id_filtro=socio_id_filtro
    )

@clientes_bp.route('/nuevo', methods=['GET', 'POST'])
@login_required
def nuevo():
    socios = Socio.query.filter_by(activo=True).order_by(Socio.id).all()
    if request.method == 'POST':
        nombre = request.form.get('nombre', '').strip()
        contacto_persona = request.form.get('contacto_persona', '').strip()
        local_numero = request.form.get('local_numero', '').strip()
        telefono = request.form.get('telefono', '').strip()
        email = request.form.get('email', '').strip()
        direccion = request.form.get('direccion', '').strip()
        documento_o_nit = request.form.get('documento_o_nit', '').strip() or None
        notas = request.form.get('notas', '').strip()
        socio_id = request.form.get('socio_id', type=int) or None

        if not nombre:
            flash('El nombre del local o persona es obligatorio.', 'danger')
            return render_template('clientes/form.html', cliente=None, socios=socios)

        if documento_o_nit:
            existente = Cliente.query.filter_by(documento_o_nit=documento_o_nit).first()
            if existente:
                flash(f'Ya existe un cliente con el documento/NIT "{documento_o_nit}".', 'warning')
                return render_template('clientes/form.html', cliente=None, socios=socios)

        nuevo_cliente = Cliente(
            nombre_o_razon_social=nombre,
            contacto_persona=contacto_persona,
            local_numero=local_numero,
            telefono=telefono,
            email=email,
            direccion=direccion,
            documento_o_nit=documento_o_nit,
            notas=notas,
            socio_id=socio_id,
            creado_por_id=current_user.id
        )

        try:
            db.session.add(nuevo_cliente)
            db.session.commit()
            flash(f'Cliente "{nombre}" registrado exitosamente.', 'success')
            return redirect(url_for('clientes_bp.perfil', id=nuevo_cliente.id))
        except Exception as e:
            db.session.rollback()
            flash(f'Error al guardar el cliente: {str(e)}', 'danger')

    return render_template('clientes/form.html', cliente=None, socios=socios)

@clientes_bp.route('/api/crear_rapido', methods=['POST'])
@login_required
def api_crear_rapido():
    """Endpoint AJAX para crear un local o persona rápidamente desde la vista de Maneos."""
    data = request.get_json(silent=True) or request.form
    nombre = (data.get('nombre') or '').strip()
    local_numero = (data.get('local_numero') or '').strip()
    contacto_persona = (data.get('contacto_persona') or '').strip()
    telefono = (data.get('telefono') or '').strip()

    if not nombre:
        return jsonify({'success': False, 'message': 'El nombre del local o persona es obligatorio.'}), 400

    # Buscar si ya existe uno con ese nombre para evitar duplicados accidentales
    existente = Cliente.query.filter(Cliente.nombre_o_razon_social.ilike(nombre)).first()
    if existente:
        return jsonify({
            'success': True,
            'cliente': {
                'id': existente.id,
                'nombre': existente.nombre_o_razon_social,
                'local': existente.local_numero or '',
                'saldo': existente.saldo_maneos_pendiente
            },
            'ya_existia': True
        })

    nuevo_c = Cliente(
        nombre_o_razon_social=nombre,
        local_numero=local_numero,
        contacto_persona=contacto_persona,
        telefono=telefono,
        creado_por_id=current_user.id
    )

    try:
        db.session.add(nuevo_c)
        db.session.commit()
        return jsonify({
            'success': True,
            'cliente': {
                'id': nuevo_c.id,
                'nombre': nuevo_c.nombre_o_razon_social,
                'local': nuevo_c.local_numero or '',
                'saldo': 0
            },
            'ya_existia': False
        })
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': f'Error en base de datos: {str(e)}'}), 500

@clientes_bp.route('/<int:id>', methods=['GET'])
@login_required
def perfil(id):
    cliente = Cliente.query.get_or_404(id)
    ventas = Sale.query.filter_by(cliente_id=cliente.id).order_by(Sale.fecha_venta.desc()).all()
    total_comprado = sum(float(v.monto_total or 0) for v in ventas)
    total_abonado = sum(float(v.monto_abonado or 0) if v.es_credito else float(v.monto_total or 0) for v in ventas)
    saldo_pendiente = sum(float(v.saldo_pendiente or 0) for v in ventas if v.es_credito and float(v.saldo_pendiente or 0) > 0)

    return render_template(
        'clientes/perfil.html',
        cliente=cliente,
        ventas=ventas,
        total_comprado=total_comprado,
        total_abonado=total_abonado,
        saldo_pendiente=saldo_pendiente
    )

@clientes_bp.route('/<int:id>/abonar/<int:sale_id>', methods=['POST'])
@login_required
def registrar_abono(id, sale_id):
    cliente = Cliente.query.get_or_404(id)
    venta = Sale.query.filter_by(id=sale_id, cliente_id=cliente.id).first_or_404()

    if not venta.es_credito or float(venta.saldo_pendiente or 0) <= 0:
        flash('Esta factura no tiene saldo pendiente por cobrar.', 'warning')
        return redirect(url_for('clientes_bp.perfil', id=cliente.id))

    try:
        raw_monto = (request.form.get('monto') or '0').replace('.', '').replace(',', '').replace('$', '').strip()
        monto = Decimal(raw_monto or '0')
    except Exception:
        monto = Decimal('0')

    saldo_actual = Decimal(str(venta.saldo_pendiente or 0))
    if monto <= 0:
        flash('El monto del abono debe ser mayor a $0.', 'warning')
        return redirect(url_for('clientes_bp.perfil', id=cliente.id))
    if monto > saldo_actual:
        flash(f'El abono (${monto:,.0f}) no puede superar el saldo pendiente (${saldo_actual:,.0f}).', 'danger')
        return redirect(url_for('clientes_bp.perfil', id=cliente.id))

    metodo_pago = (request.form.get('metodo_pago') or 'efectivo').strip().lower()
    observacion = (request.form.get('observacion') or '').strip() or 'Abono en Cartera'

    try:
        abono = CreditPayment(
            sale_id=venta.id,
            cliente_id=cliente.id,
            monto=monto,
            metodo_pago=metodo_pago,
            observacion=observacion,
            usuario_id=current_user.id
        )
        db.session.add(abono)

        venta.monto_abonado = Decimal(str(venta.monto_abonado or 0)) + monto
        venta.saldo_pendiente = saldo_actual - monto
        venta.estado_pago = 'pagado' if venta.saldo_pendiente <= 0 else 'abono_parcial'

        db.session.commit()
        flash(f'Abono de ${monto:,.0f} registrado correctamente en la factura #{venta.id}.', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error al registrar el abono: {str(e)}', 'danger')

    return redirect(url_for('clientes_bp.perfil', id=cliente.id))

def _recalcular_saldo_venta(venta):
    """Recalcula monto_abonado, saldo_pendiente y estado_pago a partir de los CreditPayment actuales."""
    total_abonado = sum((Decimal(str(ab.monto or 0)) for ab in CreditPayment.query.filter_by(sale_id=venta.id).all()), Decimal('0.00'))
    total_venta = Decimal(str(venta.monto_total or 0))
    venta.monto_abonado = total_abonado
    venta.saldo_pendiente = max(Decimal('0.00'), total_venta - total_abonado)
    if venta.saldo_pendiente <= 0:
        venta.estado_pago = 'pagado'
    elif total_abonado > 0:
        venta.estado_pago = 'abono_parcial'
    else:
        venta.estado_pago = 'pendiente'


@clientes_bp.route('/<int:id>/abono/<int:abono_id>/editar', methods=['POST'])
@login_required
def editar_abono(id, abono_id):
    cliente = Cliente.query.get_or_404(id)
    abono = CreditPayment.query.filter_by(id=abono_id, cliente_id=cliente.id).first_or_404()
    venta = Sale.query.get_or_404(abono.sale_id)

    try:
        raw_monto = (request.form.get('monto') or '0').replace('.', '').replace(',', '').replace('$', '').strip()
        nuevo_monto = Decimal(raw_monto or '0')
    except Exception:
        nuevo_monto = Decimal('0')

    if nuevo_monto <= 0:
        flash('El monto del abono debe ser mayor a $0.', 'warning')
        return redirect(url_for('clientes_bp.perfil', id=cliente.id))

    otros_abonos = sum(
        (Decimal(str(a.monto or 0)) for a in CreditPayment.query.filter(CreditPayment.sale_id == venta.id, CreditPayment.id != abono.id).all()),
        Decimal('0.00')
    )
    total_venta = Decimal(str(venta.monto_total or 0))
    if otros_abonos + nuevo_monto > total_venta:
        max_permitido = max(Decimal('0.00'), total_venta - otros_abonos)
        flash(f'El abono (${nuevo_monto:,.0f}) supera el saldo permitido (${max_permitido:,.0f}).', 'danger')
        return redirect(url_for('clientes_bp.perfil', id=cliente.id))

    nuevo_metodo = (request.form.get('metodo_pago') or 'efectivo').strip().lower()
    nueva_obs = (request.form.get('observacion') or '').strip() or abono.observacion

    try:
        monto_anterior = Decimal(str(abono.monto or 0))
        metodo_anterior = (abono.metodo_pago or '').strip().lower()

        if abono.observacion == 'Abono inicial en POS':
            sp = SalePayment.query.filter_by(sale_id=venta.id, metodo_pago=metodo_anterior, monto=monto_anterior).first()
            if sp:
                sp.monto = nuevo_monto
                sp.metodo_pago = nuevo_metodo

        abono.monto = nuevo_monto
        abono.metodo_pago = nuevo_metodo
        abono.observacion = nueva_obs

        _recalcular_saldo_venta(venta)
        db.session.commit()
        flash(f'Abono actualizado a ${nuevo_monto:,.0f} ({nuevo_metodo.capitalize()}).', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error al editar el abono: {str(e)}', 'danger')

    return redirect(url_for('clientes_bp.perfil', id=cliente.id))


@clientes_bp.route('/<int:id>/abono/<int:abono_id>/eliminar', methods=['POST'])
@login_required
def eliminar_abono(id, abono_id):
    cliente = Cliente.query.get_or_404(id)
    abono = CreditPayment.query.filter_by(id=abono_id, cliente_id=cliente.id).first_or_404()
    venta = Sale.query.get_or_404(abono.sale_id)

    try:
        monto_elim = Decimal(str(abono.monto or 0))
        if abono.observacion == 'Abono inicial en POS':
            sp = SalePayment.query.filter_by(
                sale_id=venta.id,
                metodo_pago=(abono.metodo_pago or '').strip().lower(),
                monto=monto_elim
            ).first()
            if sp:
                db.session.delete(sp)

        db.session.delete(abono)
        db.session.flush()
        _recalcular_saldo_venta(venta)
        db.session.commit()
        flash(f'Abono de ${monto_elim:,.0f} eliminado. Saldo actualizado a ${venta.saldo_pendiente:,.0f}.', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error al eliminar el abono: {str(e)}', 'danger')

    return redirect(url_for('clientes_bp.perfil', id=cliente.id))


@clientes_bp.route('/<int:id>/devolver/<int:sale_id>', methods=['POST'])
@login_required
def devolver_unidades(id, sale_id):
    """Devuelve unidades de una factura a crédito al inventario de su socio y las descuenta de la deuda."""
    cliente = Cliente.query.get_or_404(id)
    venta = Sale.query.filter_by(id=sale_id, cliente_id=cliente.id).first_or_404()

    if not venta.es_credito or float(venta.saldo_pendiente or 0) <= 0:
        flash('Esta factura no tiene saldo pendiente para descontar devoluciones.', 'warning')
        return redirect(url_for('clientes_bp.perfil', id=cliente.id))

    devoluciones = []
    total_descuento = Decimal('0.00')
    total_unidades_dev = 0

    for d in list(venta.detalles):
        try:
            cant_dev = int(request.form.get(f'devolver_{d.id}', 0) or 0)
        except (ValueError, TypeError):
            cant_dev = 0
        if cant_dev < 0:
            cant_dev = 0
        if cant_dev > d.cantidad_vendida:
            flash(f'No puedes devolver más unidades de las facturadas ({d.cantidad_vendida}).', 'danger')
            return redirect(url_for('clientes_bp.perfil', id=cliente.id))
        if cant_dev > 0:
            devoluciones.append((d, cant_dev))
            total_descuento += Decimal(str(d.precio_venta_final or 0)) * cant_dev
            total_unidades_dev += cant_dev

    if not devoluciones:
        flash('Debes indicar al menos 1 unidad para devolver.', 'warning')
        return redirect(url_for('clientes_bp.perfil', id=cliente.id))

    saldo_actual = Decimal(str(venta.saldo_pendiente or 0))
    if total_descuento > saldo_actual:
        flash(
            f'El valor a descontar (${total_descuento:,.0f}) supera el saldo pendiente actual (${saldo_actual:,.0f}).',
            'danger'
        )
        return redirect(url_for('clientes_bp.perfil', id=cliente.id))

    try:
        for d, cant_dev in devoluciones:
            if d.variant_id:
                variante = db.session.get(ProductVariant, d.variant_id)
                if variante:
                    ant = variante.cantidad_stock or 0
                    variante.cantidad_stock = ant + cant_dev
                    if d.product_id:
                        db.session.add(StockAdjustment(
                            product_id=d.product_id,
                            admin_id=current_user.id,
                            tipo_movimiento=f"Devolución Cartera #{venta.id}",
                            stock_anterior=ant,
                            stock_nuevo=variante.cantidad_stock
                        ))
            elif d.product_id:
                producto = db.session.get(Product, d.product_id)
                if producto:
                    ant = producto.cantidad_stock or 0
                    producto.cantidad_stock = ant + cant_dev
                    if venta.sede == 'bucaramanga':
                        producto.stock_bucaramanga = (producto.stock_bucaramanga or 0) + cant_dev
                    db.session.add(StockAdjustment(
                        product_id=producto.id,
                        admin_id=current_user.id,
                        tipo_movimiento=f"Devolución Cartera #{venta.id}",
                        stock_anterior=ant,
                        stock_nuevo=producto.cantidad_stock
                    ))

            # Guardar registro persistente en el historial de devoluciones
            nombre_prod = d.nombre_manual if d.nombre_manual else (d.producto.nombre if d.producto else 'Fragancia')
            precio_u = Decimal(str(d.precio_venta_final or 0))
            db.session.add(CreditReturn(
                sale_id=venta.id,
                cliente_id=cliente.id,
                product_id=d.product_id,
                socio_id=d.socio_id,
                nombre_producto=nombre_prod,
                cantidad_devuelta=cant_dev,
                precio_unitario=precio_u,
                monto_descontado=precio_u * cant_dev,
                usuario_id=current_user.id
            ))

            d.cantidad_vendida -= cant_dev
            if d.cantidad_vendida <= 0:
                db.session.delete(d)
            else:
                util_total = (Decimal(str(d.precio_venta_final or 0)) - Decimal(str(d.costo_unitario or 0))) * d.cantidad_vendida
                if d.es_venta_cruzada:
                    mitad = (util_total / Decimal('2')).quantize(Decimal('0.01'))
                    d.utilidad_dueno = mitad
                    d.utilidad_vendedor = util_total - mitad
                else:
                    d.utilidad_dueno = util_total
                    d.utilidad_vendedor = Decimal('0.00')

        venta.monto_total = max(Decimal('0.00'), Decimal(str(venta.monto_total or 0)) - total_descuento)
        venta.saldo_pendiente = max(Decimal('0.00'), venta.monto_total - Decimal(str(venta.monto_abonado or 0)))
        if venta.saldo_pendiente <= 0:
            venta.estado_pago = 'pagado'
        elif float(venta.monto_abonado or 0) > 0:
            venta.estado_pago = 'abono_parcial'
        else:
            venta.estado_pago = 'pendiente'

        db.session.commit()
        flash(
            f'Devolución registrada: {total_unidades_dev} ud(s) retornaron al inventario y se descontaron ${total_descuento:,.0f} de la factura #{venta.id}.',
            'success'
        )
    except Exception as e:
        db.session.rollback()
        flash(f'Error al procesar la devolución: {str(e)}', 'danger')

    return redirect(url_for('clientes_bp.perfil', id=cliente.id))


@clientes_bp.route('/<int:id>/estado_cuenta', methods=['GET'])
@login_required
def estado_cuenta(id):
    cliente = Cliente.query.get_or_404(id)

    # Ordenar maneos
    maneos_ordenados = sorted(cliente.maneos, key=lambda m: m.fecha_prestamo or obtener_hora_bogota(), reverse=True)
    maneos_activos = [m for m in maneos_ordenados if m.estado == 'PENDIENTE']
    maneos_historial = [m for m in maneos_ordenados if m.estado != 'PENDIENTE']

    saldo_pendiente = cliente.saldo_maneos_pendiente
    unidades_pendientes = cliente.unidades_maneos_pendientes
    total_prestado = cliente.total_historico_prestado
    total_cobrado = cliente.total_historico_cobrado
    total_devuelto = cliente.total_historico_devuelto

    return render_template(
        'clientes/estado_cuenta.html',
        cliente=cliente,
        maneos_activos=maneos_activos,
        maneos_historial=maneos_historial,
        saldo_pendiente=saldo_pendiente,
        unidades_pendientes=unidades_pendientes,
        total_prestado=total_prestado,
        total_cobrado=total_cobrado,
        total_devuelto=total_devuelto
    )

@clientes_bp.route('/<int:id>/editar', methods=['GET', 'POST'])
@login_required
def editar(id):
    cliente = Cliente.query.get_or_404(id)
    socios = Socio.query.filter_by(activo=True).order_by(Socio.id).all()

    if request.method == 'POST':
        nombre = request.form.get('nombre', '').strip()
        contacto_persona = request.form.get('contacto_persona', '').strip()
        local_numero = request.form.get('local_numero', '').strip()
        telefono = request.form.get('telefono', '').strip()
        email = request.form.get('email', '').strip()
        direccion = request.form.get('direccion', '').strip()
        documento_o_nit = request.form.get('documento_o_nit', '').strip() or None
        notas = request.form.get('notas', '').strip()
        socio_id = request.form.get('socio_id', type=int) or None

        if not nombre:
            flash('El nombre del local o persona es obligatorio.', 'danger')
            return render_template('clientes/form.html', cliente=cliente, socios=socios)

        if documento_o_nit and documento_o_nit != cliente.documento_o_nit:
            existente = Cliente.query.filter_by(documento_o_nit=documento_o_nit).first()
            if existente:
                flash(f'Ya existe otro cliente con el documento/NIT "{documento_o_nit}".', 'warning')
                return render_template('clientes/form.html', cliente=cliente, socios=socios)

        cliente.nombre_o_razon_social = nombre
        cliente.contacto_persona = contacto_persona
        cliente.local_numero = local_numero
        cliente.telefono = telefono
        cliente.email = email
        cliente.direccion = direccion
        cliente.documento_o_nit = documento_o_nit
        cliente.notas = notas
        cliente.socio_id = socio_id

        try:
            db.session.commit()
            flash(f'Datos del cliente "{nombre}" actualizados correctamente.', 'success')
            return redirect(url_for('clientes_bp.perfil', id=cliente.id))
        except Exception as e:
            db.session.rollback()
            flash(f'Error al actualizar el cliente: {str(e)}', 'danger')

    return render_template('clientes/form.html', cliente=cliente, socios=socios)

@clientes_bp.route('/<int:id>/eliminar', methods=['POST'])
@login_required
def eliminar(id):
    cliente = Cliente.query.get_or_404(id)

    if cliente.saldo_maneos_pendiente > 0 or len(cliente.maneos_activos) > 0:
        flash(f'No es posible eliminar a "{cliente.nombre_o_razon_social}" porque tiene {len(cliente.maneos_activos)} maneos pendientes por resolver (Saldo: ${cliente.saldo_maneos_pendiente:,.0f}).', 'danger')
        return redirect(url_for('clientes_bp.index'))

    try:
        # Desvincular maneos históricos para no romper integridad
        for m in cliente.maneos:
            m.cliente_id = None
        db.session.delete(cliente)
        db.session.commit()
        flash('Cliente / Local eliminado exitosamente.', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error al eliminar cliente: {str(e)}', 'danger')

    return redirect(url_for('clientes_bp.index'))
