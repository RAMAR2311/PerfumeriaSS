import os
import uuid
import time
from werkzeug.utils import secure_filename
from flask import current_app, Blueprint, render_template, request, redirect, url_for, flash, abort, send_file, jsonify
from flask_login import login_required, current_user
from models import db, Product, StockAdjustment, ProductVariant, Socio, InventoryTransfer
from decorators import admin_required, admin_or_bodega_required
import pandas as pd
from io import BytesIO

inventory_bp = Blueprint('inventory_bp', __name__)

@inventory_bp.route('/', methods=['GET'])
@login_required
@admin_required
def index():
    tipo = 'tienda'
    page = request.args.get('page', 1, type=int)
    q = request.args.get('q', '').strip()
    socio_id = request.args.get('socio_id', type=int)
    sede = request.args.get('sede', 'todas').strip().lower()
    per_page = 20

    socios = Socio.query.filter_by(activo=True).order_by(Socio.id).all()

    base_query = Product.query.filter_by(tipo_inventario=tipo, activo=True)
    if socio_id:
        base_query = base_query.filter(Product.socio_id == socio_id)
    if sede == 'bucaramanga':
        base_query = base_query.filter(Product.stock_bucaramanga > 0)
    elif sede == 'bogota':
        base_query = base_query.filter((Product.cantidad_stock - Product.stock_bucaramanga) > 0)
    if q:
        from sqlalchemy import or_
        base_query = base_query.filter(
            or_(
                Product.sku.ilike(f'%{q}%'),
                Product.nombre.ilike(f'%{q}%'),
                Product.observacion.ilike(f'%{q}%'),
                Product.variantes.any(ProductVariant.nombre_variante.ilike(f'%{q}%'))
            )
        )

    # Paginación del listado principal
    paginacion = base_query.order_by(Product.nombre).paginate(
        page=page, per_page=per_page, error_out=False
    )
    productos = paginacion.items

    # --- KPIs de Inventario ---
    # Se calcula sobre TODO el inventario activo (filtrado por socio si aplica)
    todos_query = Product.query.filter_by(tipo_inventario=tipo, activo=True)
    if socio_id:
        todos_query = todos_query.filter(Product.socio_id == socio_id)
    todos = todos_query.all()
    total_productos = len(todos)

    valor_costo = 0.0
    valor_sugerido = 0.0
    total_unidades_fisicas = 0
    for p in todos:
        if p.variantes:
            for v in p.variantes:
                costo = float(v.precio_costo or p.precio_costo or 0)
                sugerido = float(v.precio_sugerido or p.precio_sugerido or 0)
                stock = v.cantidad_stock or 0
                valor_costo += costo * stock
                valor_sugerido += sugerido * stock
                total_unidades_fisicas += stock
        else:
            costo = float(p.precio_costo or 0)
            sugerido = float(p.precio_sugerido or 0)
            stock = p.cantidad_stock or 0
            valor_costo += costo * stock
            valor_sugerido += sugerido * stock
            total_unidades_fisicas += stock

    traslados_recientes = InventoryTransfer.query.order_by(InventoryTransfer.fecha.desc()).limit(25).all()
    productos_trasladables = Product.query.filter(
        Product.tipo_inventario == tipo,
        Product.activo.is_(True),
        Product.cantidad_stock > Product.stock_bucaramanga
    ).order_by(Product.nombre.asc()).all()

    return render_template(
        'inventory/index.html',
        productos=productos,
        paginacion=paginacion,
        total_productos=total_productos,
        valor_costo=valor_costo,
        valor_sugerido=valor_sugerido,
        total_unidades_fisicas=total_unidades_fisicas,
        q=q,
        socios=socios,
        socio_id=socio_id,
        sede=sede,
        traslados_recientes=traslados_recientes,
        productos_trasladables=productos_trasladables
    )


@inventory_bp.route('/trasladar/<int:id>', methods=['POST'])
@login_required
@admin_required
def trasladar_producto(id):
    producto = Product.query.get_or_404(id)
    direccion = request.form.get('direccion', 'bog_to_bga').strip()
    observacion = request.form.get('observacion', '').strip() or 'Traslado de mercancía'
    try:
        cantidad = int(request.form.get('cantidad', 0) or 0)
    except (ValueError, TypeError):
        cantidad = 0

    if cantidad <= 0:
        flash('La cantidad a trasladar debe ser mayor a 0.', 'warning')
        return redirect(url_for('inventory_bp.index'))

    if direccion == 'bog_to_bga':
        disp_bog = producto.stock_bogota
        if cantidad > disp_bog:
            flash(f'Stock insuficiente en Bogotá para "{producto.nombre}". Disponible en Bogotá: {disp_bog}.', 'danger')
            return redirect(url_for('inventory_bp.index'))
        producto.stock_bucaramanga = (producto.stock_bucaramanga or 0) + cantidad
        origen, destino = 'bogota', 'bucaramanga'
    elif direccion == 'bga_to_bog':
        disp_bga = producto.stock_bucaramanga or 0
        if cantidad > disp_bga:
            flash(f'Stock insuficiente en Bucaramanga para "{producto.nombre}". Disponible en Bucaramanga: {disp_bga}.', 'danger')
            return redirect(url_for('inventory_bp.index'))
        producto.stock_bucaramanga = disp_bga - cantidad
        origen, destino = 'bucaramanga', 'bogota'
    else:
        flash('Dirección de traslado no válida.', 'danger')
        return redirect(url_for('inventory_bp.index'))

    db.session.add(InventoryTransfer(
        product_id=producto.id,
        socio_id=producto.socio_id,
        origen=origen,
        destino=destino,
        cantidad=cantidad,
        observacion=observacion,
        usuario_id=current_user.id
    ))
    db.session.commit()
    dest_lbl = 'Bucaramanga' if destino == 'bucaramanga' else 'Bogotá'
    flash(f'Traslado exitoso: {cantidad} ud(s) de "{producto.nombre}" movidas a {dest_lbl}.', 'success')
    return redirect(url_for('inventory_bp.index'))


@inventory_bp.route('/traslados', methods=['GET'])
@login_required
@admin_required
def traslados_historial():
    direccion = request.args.get('direccion', '').strip()
    socio_id = request.args.get('socio_id', type=int)
    socios = Socio.query.filter_by(activo=True).order_by(Socio.id).all()

    q = InventoryTransfer.query
    if direccion == 'bog_to_bga':
        q = q.filter(InventoryTransfer.destino == 'bucaramanga')
    elif direccion == 'bga_to_bog':
        q = q.filter(InventoryTransfer.destino == 'bogota')
    if socio_id:
        q = q.filter(InventoryTransfer.socio_id == socio_id)

    traslados = q.order_by(InventoryTransfer.fecha.desc()).all()
    total_enviado_bga = sum(t.cantidad for t in traslados if t.destino == 'bucaramanga')
    total_retornado_bog = sum(t.cantidad for t in traslados if t.destino == 'bogota')

    return render_template(
        'inventory/traslados.html',
        traslados=traslados,
        socios=socios,
        direccion=direccion,
        socio_id=socio_id,
        total_enviado_bga=total_enviado_bga,
        total_retornado_bog=total_retornado_bog
    )


@inventory_bp.route('/trasladar_lote', methods=['POST'])
@login_required
@admin_required
def trasladar_lote():
    direccion = request.form.get('direccion', 'bog_to_bga').strip()
    default_obs = 'Envío en lote a Bucaramanga' if direccion == 'bog_to_bga' else 'Retorno en lote a Bogotá'
    observacion = request.form.get('observacion', '').strip() or default_obs
    prod_ids = request.form.getlist('product_id[]')
    cantidades = request.form.getlist('cantidad[]')
    movidos = 0
    total_uds = 0

    for pid_raw, cant_raw in zip(prod_ids, cantidades):
        if not pid_raw or not cant_raw:
            continue
        try:
            pid = int(pid_raw)
            cant = int(cant_raw)
        except (ValueError, TypeError):
            continue
        if cant <= 0:
            continue
        prod = db.session.get(Product, pid)
        if not prod:
            continue
        if direccion == 'bga_to_bog':
            disp_bga = prod.stock_bucaramanga or 0
            if cant > disp_bga:
                flash(f'Stock insuficiente en Bucaramanga para "{prod.nombre}" (disp: {disp_bga}).', 'warning')
                db.session.rollback()
                return redirect(url_for('inventory_bp.index'))
            prod.stock_bucaramanga = disp_bga - cant
            origen, destino = 'bucaramanga', 'bogota'
        else:
            if cant > prod.stock_bogota:
                flash(f'Stock insuficiente en Bogotá para "{prod.nombre}" (disp: {prod.stock_bogota}).', 'warning')
                db.session.rollback()
                return redirect(url_for('inventory_bp.index'))
            prod.stock_bucaramanga = (prod.stock_bucaramanga or 0) + cant
            origen, destino = 'bogota', 'bucaramanga'
        db.session.add(InventoryTransfer(
            product_id=prod.id,
            socio_id=prod.socio_id,
            origen=origen,
            destino=destino,
            cantidad=cant,
            observacion=observacion,
            usuario_id=current_user.id
        ))
        movidos += 1
        total_uds += cant

    if movidos == 0:
        flash('Selecciona al menos un producto con cantidad mayor a 0 para enviar.', 'warning')
        return redirect(url_for('inventory_bp.index'))

    db.session.commit()
    dest_lbl = 'Bogotá' if direccion == 'bga_to_bog' else 'Bucaramanga'
    flash(f'¡Traslado a {dest_lbl} registrado! {movidos} referencia(s), {total_uds} unidad(es) movidas.', 'success')
    return redirect(url_for('inventory_bp.index'))

@inventory_bp.route('/nuevo', methods=['GET', 'POST'])
@login_required
@admin_or_bodega_required
def nuevo():
    socios = Socio.query.filter_by(activo=True).order_by(Socio.id).all()
    if request.method == 'POST':
        socio_id = request.form.get('socio_id', type=int)
        if not socio_id or not Socio.query.get(socio_id):
            flash('Debes seleccionar un Dueño / Socio válido para el producto.', 'warning')
            return render_template('inventory/form.html', socios=socios)
        # --- Manejo de Imagen ---
        imagen_filename = None
        if 'imagen' in request.files:
            file = request.files['imagen']
            if file and file.filename != '':
                sec_name = secure_filename(file.filename)
                ext = sec_name.rsplit('.', 1)[-1].lower() if '.' in sec_name else 'jpg'
                filename = f"prod_{uuid.uuid4().hex[:8]}_{int(time.time())}.{ext}"
                try:
                    os.makedirs(current_app.config['UPLOAD_FOLDER'], exist_ok=True)
                    file.save(os.path.join(current_app.config['UPLOAD_FOLDER'], filename))
                    imagen_filename = filename
                except OSError as e:
                    flash(f'Error al guardar la imagen (Revisa permisos o la ruta en el VPS): {str(e)}', 'danger')
                    return redirect(url_for('inventory_bp.nuevo'))

        # La instanciación agrupa todos los parámetros del nuevo producto
        tipo = 'bodega' if current_user.rol == 'bodega' else 'tienda'
        
        # Recibir variantes
        v_nombres = request.form.getlist('v_nombre[]')
        v_stocks = request.form.getlist('v_stock[]')
        v_costos = request.form.getlist('v_costo[]')
        v_mins = request.form.getlist('v_min[]')
        v_sugs = request.form.getlist('v_sug[]')

        # Si hay variantes, el stock base del producto maestro se ignora o se pone en 0
        stock_base = 0 if v_nombres else int(request.form.get('cantidad_stock') or 0)

        # Validar unicidad del SKU por socio antes de guardar
        sku_candidato = request.form.get('sku', '').strip()
        if not sku_candidato:
            flash('Debes ingresar un código SKU para el producto.', 'warning')
            return render_template('inventory/form.html', socios=socios)

        prod_existente = Product.query.filter_by(sku=sku_candidato, socio_id=socio_id, activo=True).first()
        if prod_existente:
            flash(f'El código SKU "{sku_candidato}" ya existe en el inventario de este socio (pertenece a "{prod_existente.nombre}").', 'warning')
            return render_template('inventory/form.html', socios=socios)

        nuevo_prod = Product(
            socio_id=socio_id,
            sku=sku_candidato,
            nombre=request.form.get('nombre').strip(),
            tipo_inventario=tipo,
            cantidad_stock=stock_base,
            precio_costo=float(request.form.get('precio_costo') or 0.0),
            precio_minimo=float(request.form.get('precio_minimo') or 0.0),
            precio_sugerido=float(request.form.get('precio_sugerido') or 0.0),
            imagen=imagen_filename,
            observacion=request.form.get('observacion')
        )
        
        try:
            db.session.add(nuevo_prod)
            db.session.flush() # Para obtener el ID del producto
            
            # Crear variantes si existen
            for i in range(len(v_nombres)):
                if not v_nombres[i]: continue
                nueva_v = ProductVariant(
                    product_id=nuevo_prod.id,
                    nombre_variante=v_nombres[i],
                    cantidad_stock=int(v_stocks[i] or 0),
                    precio_costo=float(v_costos[i]) if v_costos[i] else nuevo_prod.precio_costo,
                    precio_minimo=float(v_mins[i]) if v_mins[i] else nuevo_prod.precio_minimo,
                    precio_sugerido=float(v_sugs[i]) if v_sugs[i] else nuevo_prod.precio_sugerido
                )
                db.session.add(nueva_v)

            db.session.commit()
            
            # Crear ajuste inicial automáticamente en el Kardex
            ajuste_inicial = StockAdjustment(
                product_id=nuevo_prod.id,
                admin_id=current_user.id,
                tipo_movimiento='Creación Inicial' + (' (con Variantes)' if v_nombres else ''),
                stock_anterior=0,
                stock_nuevo=nuevo_prod.total_stock
            )
            db.session.add(ajuste_inicial)
            db.session.commit()

            flash('Producto Maestro y sus subcategorías creados exitosamente.', 'success')
            return redirect(url_for('inventory_bp.index'))
        except Exception as e:
            db.session.rollback()
            if 'unique' in str(e).lower() and 'sku' in str(e).lower():
                flash(f'El SKU "{sku_candidato}" ya se encuentra registrado. Utiliza un código diferente.', 'danger')
            else:
                flash(f'Error al intentar guardar el producto: {str(e)}', 'danger')
            
    return render_template('inventory/form.html', socios=socios)

@inventory_bp.route('/editar/<int:id>', methods=['GET', 'POST'])
@login_required
@admin_or_bodega_required
def editar_producto(id):
    # get_or_404 protege la ruta en caso de que se envíe un ID inexistente en la URL
    producto = Product.query.get_or_404(id)
    socios = Socio.query.filter_by(activo=True).order_by(Socio.id).all()
    tipo = 'bodega' if current_user.rol in ['bodega', 'vendedor_bodega'] else 'tienda'
    if current_user.rol != 'admin' and producto.tipo_inventario != tipo:
        abort(403)
    
    if request.method == 'POST':
        stock_total_anterior = producto.total_stock
        
        # Actualizar Imagen si se sube una nueva
        if 'imagen' in request.files:
            file = request.files['imagen']
            if file and file.filename != '':
                sec_name = secure_filename(file.filename)
                ext = sec_name.rsplit('.', 1)[-1].lower() if '.' in sec_name else 'jpg'
                filename = f"prod_{producto.id}_{uuid.uuid4().hex[:8]}_{int(time.time())}.{ext}"
                try:
                    os.makedirs(current_app.config['UPLOAD_FOLDER'], exist_ok=True)
                    file.save(os.path.join(current_app.config['UPLOAD_FOLDER'], filename))
                    producto.imagen = filename
                except OSError as e:
                    flash(f'Error al guardar la imagen (Revisa permisos o la ruta en el VPS): {str(e)}', 'danger')
                    return redirect(url_for('inventory_bp.editar_producto', id=id))
                
                
        # Datos básicos con validación de SKU único por socio
        socio_id = request.form.get('socio_id', type=int) or producto.socio_id
        if not Socio.query.get(socio_id):
            flash('Debes seleccionar un Dueño / Socio válido.', 'warning')
            return redirect(url_for('inventory_bp.editar_producto', id=id))

        nuevo_sku = request.form.get('sku', '').strip()
        if not nuevo_sku:
            flash('El código SKU no puede estar vacío.', 'warning')
            return redirect(url_for('inventory_bp.editar_producto', id=id))

        otro_con_sku = Product.query.filter(Product.sku == nuevo_sku, Product.socio_id == socio_id, Product.id != id).first()
        if otro_con_sku:
            flash(f'El SKU "{nuevo_sku}" ya pertenece a otro producto de este socio ("{otro_con_sku.nombre}").', 'warning')
            return redirect(url_for('inventory_bp.editar_producto', id=id))

        producto.socio_id = socio_id
        producto.sku = nuevo_sku
        producto.nombre = request.form.get('nombre').strip()
        producto.precio_costo = float(request.form.get('precio_costo') or 0.0)
        producto.precio_minimo = float(request.form.get('precio_minimo') or 0.0)
        producto.precio_sugerido = float(request.form.get('precio_sugerido') or 0.0)
        producto.observacion = request.form.get('observacion')
        
        # Sincronización de Variantes
        v_ids = request.form.getlist('variant_id[]')
        v_nombres = request.form.getlist('v_nombre[]')
        v_stocks = request.form.getlist('v_stock[]')
        v_costos = request.form.getlist('v_costo[]')
        v_mins = request.form.getlist('v_min[]')
        v_sugs = request.form.getlist('v_sug[]')

        ids_en_formulario = [int(vid) for vid in v_ids if vid]
        
        # 1. Eliminar las que ya no están en el formulario
        for v_existente in producto.variantes[:]:
            if v_existente.id not in ids_en_formulario:
                db.session.delete(v_existente)
        
        # 2. Actualizar o crear
        if not v_nombres:
            # Si no hay variantes, el stock es el base
            producto.cantidad_stock = int(request.form.get('cantidad_stock') or 0)
        else:
            # Si hay variantes, el stock base es 0
            producto.cantidad_stock = 0
            for i in range(len(v_nombres)):
                nombre_v = v_nombres[i]
                if not nombre_v: continue
                
                vid = v_ids[i] if i < len(v_ids) else None
                stock_v = int(v_stocks[i] or 0)
                costo_v = float(v_costos[i]) if v_costos[i] else producto.precio_costo
                min_v = float(v_mins[i]) if v_mins[i] else producto.precio_minimo
                sug_v = float(v_sugs[i]) if v_sugs[i] else producto.precio_sugerido

                if vid:
                    # Actualizar existente
                    v_obj = ProductVariant.query.get(int(vid))
                    if v_obj:
                        v_obj.nombre_variante = nombre_v
                        v_obj.cantidad_stock = stock_v
                        v_obj.precio_costo = costo_v
                        v_obj.precio_minimo = min_v
                        v_obj.precio_sugerido = sug_v
                else:
                    # Crear nueva
                    nueva_v = ProductVariant(
                        product_id=producto.id,
                        nombre_variante=nombre_v,
                        cantidad_stock=stock_v,
                        precio_costo=costo_v,
                        precio_minimo=min_v,
                        precio_sugerido=sug_v
                    )
                    db.session.add(nueva_v)

        try:
            print("DEBUG: Attempting db.session.commit()")
            db.session.commit()
            print("DEBUG: db.session.commit() successful")
            
            # Registrar ajuste de stock si el TOTAL cambió
            stock_total_nuevo = producto.total_stock
            if stock_total_anterior != stock_total_nuevo:
                ajuste = StockAdjustment(
                    product_id=producto.id,
                    admin_id=current_user.id,
                    tipo_movimiento='Ajuste en Edición Maestro',
                    stock_anterior=stock_total_anterior,
                    stock_nuevo=stock_total_nuevo
                )
                db.session.add(ajuste)
                db.session.commit()
                
            flash('Producto Maestro actualizado correctamente.', 'success')
            return redirect(url_for('inventory_bp.index'))
        except Exception as e:
            print("DEBUG: Exception during commit! Exception:", str(e))
            db.session.rollback()
            if 'unique' in str(e).lower() and 'sku' in str(e).lower():
                flash('No se pudo actualizar: El código SKU ya pertenece a otro producto. Cada producto debe tener un SKU único.', 'danger')
            else:
                flash(f'Error en la base de datos: {str(e)}', 'danger')

    # El objeto producto se pasa a Jinja para auto-poblar (pre-llenar) el formulario en modo edición
    return render_template('inventory/form.html', producto=producto, socios=socios)

@inventory_bp.route('/historial-ajustes')
@login_required
@admin_or_bodega_required
def historial_ajustes():
    tipo = 'bodega' if current_user.rol == 'bodega' else 'tienda'
    ajustes = StockAdjustment.query.join(Product).filter(Product.tipo_inventario == tipo).order_by(StockAdjustment.fecha_ajuste.desc()).all()
    return render_template('inventory/historial_ajustes.html', ajustes=ajustes)

@inventory_bp.route('/ver/<int:id>', methods=['GET'])
@login_required
@admin_or_bodega_required
def ver_producto(id):
    producto = Product.query.get_or_404(id)
    tipo = 'bodega' if current_user.rol == 'bodega' else 'tienda'
    if producto.tipo_inventario != tipo:
        abort(403)
    ajustes = StockAdjustment.query.filter_by(product_id=id).order_by(StockAdjustment.fecha_ajuste.desc()).all()
    return render_template('inventory/ver.html', producto=producto, ajustes=ajustes)

@inventory_bp.route('/eliminar/<int:id>', methods=['POST'])
@login_required
@admin_or_bodega_required
def eliminar_producto(id):
    producto = Product.query.get_or_404(id)
    tipo = 'bodega' if current_user.rol == 'bodega' else 'tienda'
    
    if producto.tipo_inventario != tipo:
        abort(403)
        
    nombre = producto.nombre
    try:
        # 1. Liberar el código SKU agregando sufijo para que el cliente pueda volver a usarlo en otro producto
        if not producto.sku.endswith(f"_arch_{producto.id}"):
            producto.sku = f"{producto.sku}_arch_{producto.id}"
            
        # 2. Borrado Lógico: Marcar como inactivo
        # El producto desaparece del inventario visible y de la caja POS, pero todas sus ventas pasadas,
        # facturas, arqueos y reportes anteriores quedan 100% íntegros y legibles.
        producto.activo = False
        db.session.commit()
        flash(f'Producto "{nombre}" fue eliminado del catálogo. Las ventas pasadas y reportes se conservan intactos.', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Ocurrió un error al eliminar el producto: {str(e)}', 'danger')
        
    return redirect(url_for('inventory_bp.index'))

@inventory_bp.route('/producto/<int:id>/agregar_variante', methods=['POST'])
@login_required
@admin_or_bodega_required
def agregar_variante(id):
    producto = Product.query.get_or_404(id)
    nombre_variante = request.form.get('nombre_variante')
    cantidad_stock = int(request.form.get('cantidad_stock', 0))
    
    precio_costo_req = request.form.get('precio_costo')
    precio_minimo_req = request.form.get('precio_minimo')
    precio_sugerido_req = request.form.get('precio_sugerido')

    if not nombre_variante:
        flash('El nombre de la variante es obligatorio.', 'danger')
        return redirect(url_for('inventory_bp.index'))

    nueva_variante = ProductVariant(
        product_id=producto.id,
        nombre_variante=nombre_variante,
        cantidad_stock=cantidad_stock,
        precio_costo=float(precio_costo_req) if precio_costo_req else producto.precio_costo,
        precio_minimo=float(precio_minimo_req) if precio_minimo_req else producto.precio_minimo,
        precio_sugerido=float(precio_sugerido_req) if precio_sugerido_req else producto.precio_sugerido
    )
    try:
        db.session.add(nueva_variante)
        
        # Forzar el stock base a 0 para que el sistema calcule el valor usando solo las variantes
        producto.cantidad_stock = 0
        
        if cantidad_stock > 0:
            ajuste = StockAdjustment(
                product_id=producto.id,
                admin_id=current_user.id,
                tipo_movimiento=f'Creación de Subcategoría: {nombre_variante}',
                stock_anterior=0,
                stock_nuevo=cantidad_stock
            )
            db.session.add(ajuste)
            
        db.session.commit()
        flash(f'Variante "{nombre_variante}" agregada con éxito.', 'success')
    except Exception as e:
        db.session.rollback()
        flash('Error al agregar la variante.', 'danger')

    return redirect(url_for('inventory_bp.index'))

@inventory_bp.route('/variante/<int:id>/editar', methods=['POST'])
@login_required
@admin_or_bodega_required
def editar_variante(id):
    variante = ProductVariant.query.get_or_404(id)
    
    variante.nombre_variante = request.form.get('nombre_variante')
    stock_anterior = variante.cantidad_stock
    
    cantidad_stock_req = request.form.get('cantidad_stock')
    cantidad_sumar = request.form.get('cantidad_sumar')
    
    if cantidad_sumar and int(cantidad_sumar) != 0:
        variante.cantidad_stock += int(cantidad_sumar)
    elif cantidad_stock_req is not None:
        variante.cantidad_stock = int(cantidad_stock_req)
    
    precio_costo_req = request.form.get('precio_costo')
    precio_minimo_req = request.form.get('precio_minimo')
    precio_sugerido_req = request.form.get('precio_sugerido')
    
    if precio_costo_req: variante.precio_costo = float(precio_costo_req)
    if precio_minimo_req: variante.precio_minimo = float(precio_minimo_req)
    if precio_sugerido_req: variante.precio_sugerido = float(precio_sugerido_req)
    
    try:
        if stock_anterior != variante.cantidad_stock:
            ajuste = StockAdjustment(
                product_id=variante.product_id,
                admin_id=current_user.id,
                tipo_movimiento=f'Edición de stock Subcategoría: {variante.nombre_variante}',
                stock_anterior=stock_anterior,
                stock_nuevo=variante.cantidad_stock
            )
            db.session.add(ajuste)

        db.session.commit()
        flash('Variante editada con éxito.', 'success')
    except Exception as e:
        db.session.rollback()
        flash('Error al editar la variante.', 'danger')
        
    return redirect(url_for('inventory_bp.index'))

@inventory_bp.route('/variantes_masivo/<int:producto_id>', methods=['POST'])
@login_required
@admin_or_bodega_required
def editar_variantes_masivo(producto_id):
    v_ids = request.form.getlist('v_id[]')
    nombres = request.form.getlist('nombre_variante[]')
    sumas = request.form.getlist('cantidad_sumar[]')
    costos = request.form.getlist('precio_costo[]')
    minimos = request.form.getlist('precio_minimo[]')
    sugs = request.form.getlist('precio_sugerido[]')
    
    cambios_realizados = 0

    for i, vid_str in enumerate(v_ids):
        try:
            vid = int(vid_str)
            variante = ProductVariant.query.get(vid)
            if not variante or variante.product_id != producto_id:
                continue
                
            # Actualizar nombres si cambiaron
            if nombres[i].strip() and variante.nombre_variante != nombres[i].strip():
                variante.nombre_variante = nombres[i].strip()
                cambios_realizados += 1
            
            # Sumar stock
            stock_anterior = variante.cantidad_stock
            if sumas[i] and int(sumas[i]) != 0:
                variante.cantidad_stock += int(sumas[i])
                ajuste = StockAdjustment(
                    product_id=variante.product_id,
                    admin_id=current_user.id,
                    tipo_movimiento=f'Edición masiva de stock Subcategoría: {variante.nombre_variante}',
                    stock_anterior=stock_anterior,
                    stock_nuevo=variante.cantidad_stock
                )
                db.session.add(ajuste)
                cambios_realizados += 1
                
            # Precios
            if costos[i] and float(costos[i]) != variante.precio_costo:
                variante.precio_costo = float(costos[i])
                cambios_realizados += 1
            if minimos[i] and float(minimos[i]) != variante.precio_minimo:
                variante.precio_minimo = float(minimos[i])
                cambios_realizados += 1
            if sugs[i] and float(sugs[i]) != variante.precio_sugerido:
                variante.precio_sugerido = float(sugs[i])
                cambios_realizados += 1

        except Exception as e:
            continue
            
    if cambios_realizados > 0:
        try:
            db.session.commit()
            flash('Subcategorías actualizadas masivamente con éxito.', 'success')
        except Exception as e:
            db.session.rollback()
            flash('Error al guardar los cambios masivos.', 'danger')
    else:
        flash('No se detectaron cambios en las subcategorías.', 'info')
        
    return redirect(url_for('inventory_bp.index'))

@inventory_bp.route('/variante/<int:id>/eliminar', methods=['POST'])
@login_required
@admin_or_bodega_required
def eliminar_variante(id):
    variante = ProductVariant.query.get_or_404(id)
    
    from models import SaleDetail
    # Validar si ya hay ventas facturadas con esta variante para evitar conflictos en el Balance Financiero
    if SaleDetail.query.filter_by(variant_id=variante.id).first():
        flash('Acción denegada: No se puede eliminar una variante que tiene ventas facturadas (por integridad financiera). Sugerencia: Actualiza su stock a 0.', 'warning')
        return redirect(url_for('inventory_bp.index'))
        
    try:
        nombre = variante.nombre_variante
        product_id = variante.product_id
        stock_anterior = variante.cantidad_stock
        
        db.session.delete(variante)
        
        if stock_anterior > 0:
            ajuste = StockAdjustment(
                product_id=product_id,
                admin_id=current_user.id,
                tipo_movimiento=f'Eliminación de Subcategoría: {nombre}',
                stock_anterior=stock_anterior,
                stock_nuevo=0
            )
            db.session.add(ajuste)
            
        db.session.commit()
        flash(f'La subcategoría "{nombre}" fue borrada exitosamente.', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error grave en servidor al eliminar la variante: {str(e)}', 'danger')
        
    return redirect(url_for('inventory_bp.index'))

def _normalizar_col(nombre):
    import unicodedata, re
    txt = unicodedata.normalize('NFKD', str(nombre or ''))
    txt = ''.join(ch for ch in txt if not unicodedata.combining(ch))
    txt = txt.lower().replace('_', ' ')
    return re.sub(r'\s+', ' ', txt).strip()

def _parse_num(val, default=0.0):
    if pd.isna(val):
        return default
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace('$', '').replace(' ', '')
    if not s or s.lower() == 'nan':
        return default
    # Quitar separadores de miles si viene formato COP (ej: 240.000 o 240,000)
    if s.count('.') > 1 or ('.' in s and len(s.split('.')[-1]) == 3):
        s = s.replace('.', '')
    if s.count(',') > 1 or (',' in s and len(s.split(',')[-1]) == 3):
        s = s.replace(',', '')
    s = s.replace(',', '.')
    try:
        return float(s)
    except ValueError:
        return default

@inventory_bp.route('/plantilla-importacion')
@login_required
@admin_or_bodega_required
def descargar_plantilla():
    # Crear un DataFrame compatible con Inventario_Perfumeria_Limpio.xlsx
    df = pd.DataFrame(columns=[
        'SKU', 'Nombre', 'Pertenece', 'Cantidad', 'Precio Costo',
        'Precio Minimo', 'Precio Sugerido', 'Tipo / concentracion',
        'Publico', 'Medida', 'Codigo de barras', 'Referencia de fabrica', 'Observacion'
    ])
    df.loc[0] = ['SAU-100', 'Dior Sauvage EDP 100ml', 'Santiago', 5, 290000, 390000, 440000, 'EDP', 'Hombre', '100ml', '', '', '']
    df.loc[1] = ['SAU-100', 'Dior Sauvage EDP 100ml', 'Sebastián', 3, 300000, 395000, 450000, 'EDP', 'Hombre', '100ml', '', '', 'Mismo SKU permitido para otro socio']

    output = BytesIO()
    df.to_excel(output, index=False, engine='openpyxl')
    output.seek(0)
    return send_file(output, download_name="plantilla_importacion.xlsx", as_attachment=True)

@inventory_bp.route('/importar', methods=['POST'])
@login_required
@admin_or_bodega_required
def importar_inventario():
    if 'archivo' not in request.files:
        flash('No se seleccionó ningún archivo.', 'danger')
        return redirect(url_for('inventory_bp.index'))

    archivo = request.files['archivo']
    if archivo.filename == '':
        flash('Ningún archivo seleccionado.', 'danger')
        return redirect(url_for('inventory_bp.index'))

    if not (archivo.filename.endswith('.xlsx') or archivo.filename.endswith('.csv')):
        flash('Formato no válido. Solo debes subir archivos .xlsx o .csv', 'warning')
        return redirect(url_for('inventory_bp.index'))

    try:
        if archivo.filename.endswith('.csv'):
            df = pd.read_csv(archivo)
        else:
            df = pd.read_excel(archivo)

        df.columns = [_normalizar_col(c) for c in df.columns]

        # Mapeo flexible de columnas (Excel limpio y formato legacy con guiones bajos)
        col_sku = next((c for c in ['sku'] if c in df.columns), None)
        col_nombre = next((c for c in ['nombre'] if c in df.columns), None)
        col_cant = next((c for c in ['cantidad', 'cantidad stock'] if c in df.columns), None)
        col_costo = next((c for c in ['precio costo'] if c in df.columns), None)
        col_min = next((c for c in ['precio minimo'] if c in df.columns), None)
        col_sug = next((c for c in ['precio sugerido'] if c in df.columns), None)
        col_socio = next((c for c in ['pertenece', 'socio'] if c in df.columns), None)

        faltantes = [lbl for lbl, col in [
            ('SKU', col_sku), ('Nombre', col_nombre), ('Cantidad', col_cant),
            ('Precio Costo', col_costo), ('Precio Minimo', col_min), ('Precio Sugerido', col_sug)
        ] if not col]
        if faltantes:
            flash(f"Archivo rechazado. Faltan las columnas requeridas: {', '.join(faltantes)}", 'danger')
            return redirect(url_for('inventory_bp.index'))

        tipo = 'bodega' if current_user.rol == 'bodega' else 'tienda'
        socios_list = Socio.query.filter_by(activo=True).order_by(Socio.id).all()
        socio_por_nombre = {_normalizar_col(s.nombre): s.id for s in socios_list}
        socio_por_nombre.update({_normalizar_col(s.slug): s.id for s in socios_list})
        default_socio_id = request.form.get('socio_id', type=int) or (socios_list[0].id if socios_list else None)

        campos_desc = [
            ('Tipo', ['tipo / concentracion', 'tipo/concentracion', 'tipo', 'concentracion']),
            ('Público', ['publico']),
            ('Medida', ['medida']),
            ('Cód. Barras', ['codigo de barras']),
            ('Ref. Fábrica', ['referencia de fabrica']),
        ]

        creados = 0
        actualizados = 0
        omitidos = 0

        for _, row in df.iterrows():
            sku_raw = str(row[col_sku]).strip() if pd.notna(row[col_sku]) else ''
            nombre_val = str(row[col_nombre]).strip() if pd.notna(row[col_nombre]) else ''
            if not sku_raw or sku_raw.lower() == 'nan' or not nombre_val or nombre_val.lower() == 'nan':
                omitidos += 1
                continue

            cant = int(_parse_num(row[col_cant], 0))
            costo = _parse_num(row[col_costo], 0.0)
            minimo = _parse_num(row[col_min], 0.0)
            sugerido = _parse_num(row[col_sug], 0.0)

            subcat_val = ''
            if 'subcategoria' in df.columns and pd.notna(row['subcategoria']):
                subcat_val = str(row['subcategoria']).strip()
                if subcat_val.lower() == 'nan':
                    subcat_val = ''

            obs_val = ''
            if 'observacion' in df.columns and pd.notna(row['observacion']):
                obs_val = str(row['observacion']).strip()
                if obs_val.lower() == 'nan':
                    obs_val = ''

            if not obs_val:
                partes_obs = []
                for etiqueta, candidatos in campos_desc:
                    col_match = next((c for c in candidatos if c in df.columns), None)
                    if col_match and pd.notna(row[col_match]):
                        v_txt = str(row[col_match]).strip()
                        if v_txt and v_txt.lower() != 'nan':
                            partes_obs.append(f"{etiqueta}: {v_txt}")
                obs_val = ' | '.join(partes_obs)

            socio_raw = _normalizar_col(row[col_socio]) if (col_socio and pd.notna(row[col_socio])) else ''
            row_socio_id = socio_por_nombre.get(socio_raw) or default_socio_id
            if not row_socio_id:
                raise ValueError('No hay socios configurados en el sistema para asignar el inventario.')

            prod = Product.query.filter_by(sku=sku_raw, socio_id=row_socio_id, tipo_inventario=tipo).first()

            if prod:
                prod.activo = True
                if subcat_val:
                    variante = ProductVariant.query.filter_by(product_id=prod.id, nombre_variante=subcat_val).first()
                    if variante:
                        stock_anterior = variante.cantidad_stock
                        variante.cantidad_stock += cant
                        variante.precio_costo = costo
                        variante.precio_minimo = minimo
                        variante.precio_sugerido = sugerido
                        if cant > 0:
                            db.session.add(StockAdjustment(
                                product_id=prod.id,
                                admin_id=current_user.id,
                                tipo_movimiento=f'Ingreso Masivo Subcategoría {subcat_val}',
                                stock_anterior=stock_anterior,
                                stock_nuevo=variante.cantidad_stock
                            ))
                        actualizados += 1
                    else:
                        db.session.add(ProductVariant(
                            product_id=prod.id,
                            nombre_variante=subcat_val,
                            cantidad_stock=cant,
                            precio_costo=costo,
                            precio_minimo=minimo,
                            precio_sugerido=sugerido
                        ))
                        db.session.add(StockAdjustment(
                            product_id=prod.id,
                            admin_id=current_user.id,
                            tipo_movimiento=f'Creación Excel Subcategoría {subcat_val}',
                            stock_anterior=0,
                            stock_nuevo=cant
                        ))
                        creados += 1
                else:
                    stock_anterior = prod.cantidad_stock
                    prod.cantidad_stock += cant
                    prod.precio_costo = costo
                    prod.precio_minimo = minimo
                    prod.precio_sugerido = sugerido
                    prod.nombre = nombre_val
                    if obs_val:
                        prod.observacion = obs_val
                    if cant > 0:
                        db.session.add(StockAdjustment(
                            product_id=prod.id,
                            admin_id=current_user.id,
                            tipo_movimiento='Suma por Ingreso Masivo (Excel)',
                            stock_anterior=stock_anterior,
                            stock_nuevo=prod.cantidad_stock
                        ))
                    actualizados += 1
            else:
                nuevo_prod = Product(
                    socio_id=row_socio_id,
                    sku=sku_raw,
                    nombre=nombre_val,
                    tipo_inventario=tipo,
                    cantidad_stock=cant if not subcat_val else 0,
                    precio_costo=costo,
                    precio_minimo=minimo,
                    precio_sugerido=sugerido,
                    observacion=obs_val
                )
                db.session.add(nuevo_prod)
                db.session.flush()
                if subcat_val:
                    db.session.add(ProductVariant(
                        product_id=nuevo_prod.id,
                        nombre_variante=subcat_val,
                        cantidad_stock=cant,
                        precio_costo=costo,
                        precio_minimo=minimo,
                        precio_sugerido=sugerido
                    ))
                    db.session.add(StockAdjustment(
                        product_id=nuevo_prod.id,
                        admin_id=current_user.id,
                        tipo_movimiento=f'Cr. Inicial Excel + Subcat {subcat_val}',
                        stock_anterior=0,
                        stock_nuevo=cant
                    ))
                else:
                    db.session.add(StockAdjustment(
                        product_id=nuevo_prod.id,
                        admin_id=current_user.id,
                        tipo_movimiento='Creación Inicial (Excel)',
                        stock_anterior=0,
                        stock_nuevo=nuevo_prod.cantidad_stock
                    ))
                creados += 1

        db.session.commit()
        flash(f'Carga masiva completada. Creados: {creados} | Actualizados: {actualizados} | Omitidos: {omitidos}.', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Ocurrió un error leyendo las filas de tu archivo: {str(e)}', 'danger')

    return redirect(url_for('inventory_bp.index'))

@inventory_bp.route('/api/search')
@login_required
@admin_or_bodega_required
def api_search():
    query = request.args.get('q', '').strip()
    socio_id = request.args.get('socio_id', type=int)
    tipo = 'bodega' if current_user.rol == 'bodega' else 'tienda'
    
    if len(query) < 1:
        return jsonify([])
    
    from sqlalchemy import or_
    q_base = Product.query.filter_by(tipo_inventario=tipo, activo=True)
    if socio_id:
        q_base = q_base.filter(Product.socio_id == socio_id)
    productos = q_base.filter(
        or_(
            Product.sku.ilike(f'%{query}%'),
            Product.nombre.ilike(f'%{query}%'),
            Product.observacion.ilike(f'%{query}%'),
            Product.variantes.any(ProductVariant.nombre_variante.ilike(f'%{query}%'))
        )
    ).limit(15).all()
    
    results = []
    q_lower = query.lower()
    for p in productos:
        variantes_list = []
        if p.variantes:
            for v in p.variantes:
                variantes_list.append({
                    'id': v.id,
                    'nombre': v.nombre_variante,
                    'stock': v.cantidad_stock or 0,
                    'matches': q_lower in v.nombre_variante.lower()
                })
        results.append({
            'id': p.id,
            'sku': p.sku,
            'nombre': p.nombre,
            'socio_id': p.socio_id,
            'socio_nombre': p.socio.nombre if p.socio else '',
            'socio_color': p.socio.color_badge if p.socio else 'secondary',
            'stock': p.total_stock,
            'precio_sugerido': float(p.precio_sugerido or 0),
            'variantes': variantes_list,
            'url_ver': url_for('inventory_bp.ver_producto', id=p.id),
            'url_editar': url_for('inventory_bp.editar_producto', id=p.id)
        })
    
    return jsonify(results)

