from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from datetime import datetime
import pytz

db = SQLAlchemy()

def obtener_hora_bogota():
    """Inyecta el uso de red horario en Colombia a nivel de sistema operativo."""
    return datetime.now(pytz.timezone('America/Bogota')).replace(tzinfo=None)

class Socio(db.Model):
    """Catálogo de socios dueños de inventario y ventas (Santiago, Sebastián, etc.)."""
    __tablename__ = 'socios'

    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(100), unique=True, nullable=False)
    slug = db.Column(db.String(50), unique=True, nullable=False, index=True)
    color_badge = db.Column(db.String(30), nullable=False, default='primary')
    activo = db.Column(db.Boolean, default=True, server_default='1', nullable=False)
    fecha_creacion = db.Column(db.DateTime, default=obtener_hora_bogota)

    def __init__(self, **kwargs):
        super(Socio, self).__init__(**kwargs)

def seed_initial_socios():
    """Crea los socios iniciales Santiago y Sebastián si aún no existen."""
    socios_iniciales = [
        {'nombre': 'Santiago', 'slug': 'santiago', 'color_badge': 'primary'},
        {'nombre': 'Sebastián', 'slug': 'sebastian', 'color_badge': 'purple'},
    ]
    creado = False
    for data in socios_iniciales:
        if not Socio.query.filter_by(slug=data['slug']).first():
            db.session.add(Socio(**data))
            creado = True
    if creado:
        db.session.commit()

def seed_initial_profiles():
    """Crea los perfiles de usuario para Santiago, Sebastián y Paula (asistente) si no existen."""
    from werkzeug.security import generate_password_hash
    seed_initial_socios()
    santiago = Socio.query.filter_by(slug='santiago').first()
    sebastian = Socio.query.filter_by(slug='sebastian').first()

    perfiles = [
        {
            'nombre': 'Santiago',
            'email': 'santiago@perfumeriass.com',
            'password': 'Santiago123',
            'rol': 'admin',
            'socio_id': santiago.id if santiago else None,
        },
        {
            'nombre': 'Sebastián',
            'email': 'sebastian@perfumeriass.com',
            'password': 'Sebastian123',
            'rol': 'admin',
            'socio_id': sebastian.id if sebastian else None,
        },
        {
            'nombre': 'Paula',
            'email': 'paula@perfumeriass.com',
            'password': 'Paula123',
            'rol': 'admin',
            'socio_id': None,
        },
    ]

    modificado = False
    for p in perfiles:
        u = User.query.filter_by(email=p['email']).first()
        if not u:
            db.session.add(User(
                nombre=p['nombre'],
                email=p['email'],
                password_hash=generate_password_hash(p['password']),
                rol=p['rol'],
                socio_id=p['socio_id'],
            ))
            modificado = True
        elif u.socio_id != p['socio_id']:
            u.socio_id = p['socio_id']
            modificado = True
    if modificado:
        db.session.commit()

class User(UserMixin, db.Model):
    __tablename__ = 'users'
    
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    telefono = db.Column(db.String(20)) # Nuevo Campo de Contacto (Nullable por Defecto)
    password_hash = db.Column(db.String(256), nullable=False)
    rol = db.Column(db.String(50), nullable=False, default='vendedor')
    socio_id = db.Column(db.Integer, db.ForeignKey('socios.id'), nullable=True, index=True)
    sede = db.Column(db.String(30), nullable=False, default='bogota', server_default='bogota')
    
    socio = db.relationship('Socio', backref='usuarios', lazy=True)
    ventas = db.relationship('Sale', backref='vendedor', lazy=True)
    ajustes_stock = db.relationship('StockAdjustment', backref='admin', lazy=True)
    arqueos = db.relationship('ArqueoCaja', backref='cajero', lazy=True)

    def __init__(self, nombre=None, email=None, telefono=None, password_hash=None, rol=None, **kwargs):
        if nombre is not None: kwargs['nombre'] = nombre
        if email is not None: kwargs['email'] = email
        if telefono is not None: kwargs['telefono'] = telefono
        if password_hash is not None: kwargs['password_hash'] = password_hash
        if rol is not None: kwargs['rol'] = rol
        super(User, self).__init__(**kwargs)

class Product(db.Model):
    __tablename__ = 'products'
    __table_args__ = (
        db.UniqueConstraint('sku', 'socio_id', name='uq_products_sku_socio'),
    )
    
    id = db.Column(db.Integer, primary_key=True)
    socio_id = db.Column(db.Integer, db.ForeignKey('socios.id'), nullable=False, index=True)
    nombre = db.Column(db.String(150), nullable=False)
    sku = db.Column(db.String(50), nullable=False, index=True)
    tipo_inventario = db.Column(db.String(50), nullable=False, server_default='tienda') # 'tienda' o 'bodega'
    cantidad_stock = db.Column(db.Integer, nullable=False, default=0)
    stock_bucaramanga = db.Column(db.Integer, nullable=False, default=0, server_default='0')
    precio_costo = db.Column(db.Numeric(10, 2), nullable=False, default=0.00) # El Costo de Bodega
    precio_minimo = db.Column(db.Numeric(10, 2), nullable=False)
    precio_sugerido = db.Column(db.Numeric(10, 2), nullable=False)
    imagen = db.Column(db.String(255), nullable=True) # Nombre de la foto subida
    observacion = db.Column(db.Text, nullable=True) # Nota descriptiva
    activo = db.Column(db.Boolean, default=True, server_default='1', nullable=False)
    fecha_creacion = db.Column(db.DateTime, default=obtener_hora_bogota)
    
    
    socio = db.relationship('Socio', backref='productos', lazy=True)
    detalles_venta = db.relationship('SaleDetail', backref='producto', lazy=True)
    ajustes_stock = db.relationship('StockAdjustment', backref='producto_rel', lazy=True)
    variantes = db.relationship('ProductVariant', backref='producto', lazy=True, cascade="all, delete-orphan")

    def __init__(self, **kwargs):
        super(Product, self).__init__(**kwargs)

    @property
    def total_stock(self):
        if self.variantes:
            return sum(v.cantidad_stock for v in self.variantes)
        return self.cantidad_stock

    @property
    def stock_bogota(self):
        return max(0, int(self.total_stock or 0) - int(self.stock_bucaramanga or 0))

    @property
    def rango_precios(self):
        if not self.variantes:
            return None
        precios = [v.precio_sugerido for v in self.variantes if v.precio_sugerido is not None]
        if not precios:
            return None
        min_p = min(precios)
        max_p = max(precios)
        if min_p == max_p:
            return min_p
        return (min_p, max_p)

    @property
    def rango_costos(self):
        if not self.variantes:
            return None
        precios = [v.precio_costo for v in self.variantes if v.precio_costo is not None]
        if not precios:
            return None
        min_p = min(precios)
        max_p = max(precios)
        if min_p == max_p:
            return min_p
        return (min_p, max_p)

    @property
    def rango_minimos(self):
        if not self.variantes:
            return None
        precios = [v.precio_minimo for v in self.variantes if v.precio_minimo is not None]
        if not precios:
            return None
        min_p = min(precios)
        max_p = max(precios)
        if min_p == max_p:
            return min_p
        return (min_p, max_p)

class ProductVariant(db.Model):
    __tablename__ = 'product_variants'

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=False)
    nombre_variante = db.Column(db.String(100), nullable=False)
    cantidad_stock = db.Column(db.Integer, nullable=False, default=0)
    
    # Nuevos precios específicos para variantes
    precio_costo = db.Column(db.Numeric(10, 2), nullable=True) 
    precio_minimo = db.Column(db.Numeric(10, 2), nullable=True)
    precio_sugerido = db.Column(db.Numeric(10, 2), nullable=True)

    def __init__(self, **kwargs):
        super(ProductVariant, self).__init__(**kwargs)

class Sale(db.Model):
    __tablename__ = 'sales'
    
    id = db.Column(db.Integer, primary_key=True)
    vendedor_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    cliente_id = db.Column(db.Integer, db.ForeignKey('clientes.id'), nullable=True, index=True)
    fecha_venta = db.Column(db.DateTime, default=obtener_hora_bogota)
    monto_total = db.Column(db.Numeric(10, 2), nullable=False, default=0.0)
    metodo_pago = db.Column(db.String(50), nullable=False, default='efectivo')
    es_credito = db.Column(db.Boolean, default=False, server_default='0', nullable=False)
    monto_abonado = db.Column(db.Numeric(10, 2), nullable=False, default=0.0)
    saldo_pendiente = db.Column(db.Numeric(10, 2), nullable=False, default=0.0)
    estado_pago = db.Column(db.String(30), nullable=False, default='pagado', server_default='pagado')
    sede = db.Column(db.String(30), nullable=False, default='bogota', server_default='bogota', index=True)

    
    detalles = db.relationship('SaleDetail', backref='venta', lazy=True, cascade="all, delete-orphan")
    pagos = db.relationship('SalePayment', backref='venta', lazy=True, cascade="all, delete-orphan")
    abonos_credito = db.relationship('CreditPayment', backref='venta', lazy=True, cascade="all, delete-orphan", order_by='CreditPayment.fecha_pago.desc()')
    devoluciones_credito = db.relationship('CreditReturn', backref='venta', lazy=True, cascade="all, delete-orphan", order_by='CreditReturn.fecha_devolucion.desc()')


    def __init__(self, **kwargs):
        super(Sale, self).__init__(**kwargs)

    @property
    def metodo_pago_display(self):
        """Retorna un resumen legible del método de pago.
        Si es pago único, retorna el nombre del método.
        Si es mixto, retorna 'Pago Mixto' con desglose."""
        if not self.pagos:
            # Retrocompatibilidad con ventas antiguas que solo tienen metodo_pago
            return self.metodo_pago.capitalize() if self.metodo_pago else 'Efectivo'
        if len(self.pagos) == 1:
            return self.pagos[0].metodo_pago.capitalize()
        return 'Pago Mixto'

class SalePayment(db.Model):
    """Modelo para soportar pagos mixtos/parciales por venta.
    Permite registrar múltiples métodos de pago en una sola venta.
    Ej: $50.000 en efectivo + $30.000 por Nequi = $80.000 total."""
    __tablename__ = 'sale_payments'

    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey('sales.id'), nullable=False)
    metodo_pago = db.Column(db.String(50), nullable=False)  # efectivo, nequi, bancolombia, daviplata
    monto = db.Column(db.Numeric(10, 2), nullable=False)

    def __init__(self, **kwargs):
        super(SalePayment, self).__init__(**kwargs)



class CreditPayment(db.Model):
    """Historial de abonos a ventas a crédito (cartera por cobrar)."""
    __tablename__ = 'credit_payments'

    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey('sales.id'), nullable=False, index=True)
    cliente_id = db.Column(db.Integer, db.ForeignKey('clientes.id'), nullable=False, index=True)
    monto = db.Column(db.Numeric(10, 2), nullable=False)
    metodo_pago = db.Column(db.String(50), nullable=False, default='efectivo')
    fecha_pago = db.Column(db.DateTime, default=obtener_hora_bogota, index=True)
    observacion = db.Column(db.String(255), nullable=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)

    usuario = db.relationship('User', backref='abonos_credito_recibidos', lazy=True)

    def __init__(self, **kwargs):
        super(CreditPayment, self).__init__(**kwargs)


class CreditReturn(db.Model):
    """Historial de devoluciones parciales/totales en ventas a crédito."""
    __tablename__ = 'credit_returns'

    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey('sales.id'), nullable=False, index=True)
    cliente_id = db.Column(db.Integer, db.ForeignKey('clientes.id'), nullable=False, index=True)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    socio_id = db.Column(db.Integer, db.ForeignKey('socios.id'), nullable=True)
    nombre_producto = db.Column(db.String(200), nullable=False)
    cantidad_devuelta = db.Column(db.Integer, nullable=False)
    precio_unitario = db.Column(db.Numeric(10, 2), nullable=False)
    monto_descontado = db.Column(db.Numeric(10, 2), nullable=False)
    fecha_devolucion = db.Column(db.DateTime, default=obtener_hora_bogota, index=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)

    socio = db.relationship('Socio', lazy=True)
    usuario = db.relationship('User', lazy=True)

    def __init__(self, **kwargs):
        super(CreditReturn, self).__init__(**kwargs)


class InventoryTransfer(db.Model):
    """Historial de traslados de mercancía entre Bogotá y Bucaramanga."""
    __tablename__ = 'inventory_transfers'

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=False, index=True)
    socio_id = db.Column(db.Integer, db.ForeignKey('socios.id'), nullable=True)
    origen = db.Column(db.String(30), nullable=False, default='bogota')
    destino = db.Column(db.String(30), nullable=False, default='bucaramanga')
    cantidad = db.Column(db.Integer, nullable=False)
    observacion = db.Column(db.String(255), nullable=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    fecha = db.Column(db.DateTime, default=obtener_hora_bogota, index=True)

    producto = db.relationship('Product', lazy=True)
    socio = db.relationship('Socio', lazy=True)
    usuario = db.relationship('User', lazy=True)

    def __init__(self, **kwargs):
        super(InventoryTransfer, self).__init__(**kwargs)

class SaleDetail(db.Model):
    __tablename__ = 'sale_details'
    
    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey('sales.id'), nullable=False)
    socio_id = db.Column(db.Integer, db.ForeignKey('socios.id'), nullable=False, index=True)
    socio_vendedor_id = db.Column(db.Integer, db.ForeignKey('socios.id'), nullable=True, index=True)
    es_venta_cruzada = db.Column(db.Boolean, default=False, server_default='0', nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    variant_id = db.Column(db.Integer, db.ForeignKey('product_variants.id'), nullable=True)
    cantidad_vendida = db.Column(db.Integer, nullable=False)
    precio_venta_final = db.Column(db.Numeric(10, 2), nullable=False)
    costo_unitario = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    utilidad_dueno = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    utilidad_vendedor = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    notificacion_vista = db.Column(db.Boolean, default=False, server_default='0', nullable=False)
    # Campos para productos manuales (prestados de otros locales)
    nombre_manual = db.Column(db.String(200), nullable=True)
    precio_costo_manual = db.Column(db.Numeric(10, 2), nullable=True)

    socio = db.relationship('Socio', foreign_keys=[socio_id], backref='detalles_venta', lazy=True)
    socio_vendedor = db.relationship('Socio', foreign_keys=[socio_vendedor_id], lazy=True)
    variante = db.relationship('ProductVariant', backref='ventas_rel', lazy=True)

    def __init__(self, **kwargs):
        super(SaleDetail, self).__init__(**kwargs)

    @property
    def subtotal(self):
        return float(self.precio_venta_final or 0) * (self.cantidad_vendida or 0)

    @property
    def ganancia_neta(self):
        precio = float(self.precio_venta_final or 0)
        costo = float(self.costo_unitario or 0)
        return (precio - costo) * (self.cantidad_vendida or 0)

class StockAdjustment(db.Model):
    __tablename__ = 'stock_adjustments'
    
    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=False)
    admin_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    tipo_movimiento = db.Column(db.String(100), nullable=True) # Ej: Creación Inicial, Ajuste Manual
    stock_anterior = db.Column(db.Integer, nullable=False)
    stock_nuevo = db.Column(db.Integer, nullable=False)
    fecha_ajuste = db.Column(db.DateTime, default=obtener_hora_bogota)

    def __init__(self, **kwargs):
        super(StockAdjustment, self).__init__(**kwargs)

class ArqueoCaja(db.Model):
    __tablename__ = 'arqueo_caja'
    
    id = db.Column(db.Integer, primary_key=True)
    vendedor_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    fecha_arqueo = db.Column(db.Date, nullable=False, unique=True, index=True)

    base_inicial = db.Column(db.Numeric(10, 2), nullable=False, default=0.0)
    gastos_del_dia = db.Column(db.Numeric(10, 2), nullable=False, default=0.0)
    observaciones_gastos = db.Column(db.String(255), nullable=True)
    total_efectivo_sistema = db.Column(db.Numeric(10, 2), nullable=False, default=0.0)
    total_transferencia_sistema = db.Column(db.Numeric(10, 2), nullable=False, default=0.0)
    efectivo_fisico_contado = db.Column(db.Numeric(10, 2), nullable=True)
    diferencia = db.Column(db.Numeric(10, 2), nullable=True)
    observaciones = db.Column(db.Text, nullable=True)
    observaciones_diferencia = db.Column(db.Text, nullable=True) # Retrocompatibilidad

    fecha_cierre = db.Column(db.DateTime, default=obtener_hora_bogota)
    fecha_creacion = db.Column(db.DateTime, default=obtener_hora_bogota) # Retrocompatibilidad

    def __init__(self, **kwargs):
        # Mapear cajero_id a vendedor_id si se pasa como cajero_id
        if 'cajero_id' in kwargs and 'vendedor_id' not in kwargs:
            kwargs['vendedor_id'] = kwargs.pop('cajero_id')
        if 'observaciones' in kwargs and 'observaciones_diferencia' not in kwargs:
            kwargs['observaciones_diferencia'] = kwargs['observaciones']
        super(ArqueoCaja, self).__init__(**kwargs)

    @property
    def cajero_id(self):
        return self.vendedor_id

    @cajero_id.setter
    def cajero_id(self, val):
        self.vendedor_id = val

    @property
    def efectivo_esperado(self):
        base = float(self.base_inicial or 0)
        efectivo_sys = float(self.total_efectivo_sistema or 0)
        gastos = float(self.gastos_del_dia or 0)
        return (base + efectivo_sys) - gastos

    @property
    def total_recaudado_neto(self):
        efectivo_sys = float(self.total_efectivo_sistema or 0)
        digital_sys = float(self.total_transferencia_sistema or 0)
        gastos = float(self.gastos_del_dia or 0)
        return (efectivo_sys + digital_sys) - gastos

    @property
    def total_venta_bruta(self):
        return float(self.total_efectivo_sistema or 0) + float(self.total_transferencia_sistema or 0)

class Maneo(db.Model):
    __tablename__ = 'maneos'

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=False)
    variant_id = db.Column(db.Integer, db.ForeignKey('product_variants.id'), nullable=True)
    cliente_id = db.Column(db.Integer, db.ForeignKey('clientes.id'), nullable=True) # Enlace al módulo de Clientes / Locales
    local_vecino = db.Column(db.String(150), nullable=False) # Nombre para histórico o compatibilidad
    cantidad = db.Column(db.Integer, nullable=False)
    valor_fijo = db.Column(db.Numeric(10, 2), nullable=True) # Valor fijo asignado manualmente
    estado = db.Column(db.String(50), nullable=False, default='PENDIENTE') # PENDIENTE, FACTURADO, DEVUELTO
    fecha_prestamo = db.Column(db.DateTime, default=obtener_hora_bogota)
    fecha_resolucion = db.Column(db.DateTime, nullable=True)

    producto = db.relationship('Product', backref='maneos', lazy=True)
    variante = db.relationship('ProductVariant', backref='maneos_rel', lazy=True)
    cliente = db.relationship('Cliente', backref='maneos', lazy=True)

    def __init__(self, **kwargs):
        super(Maneo, self).__init__(**kwargs)

    @property
    def nombre_cliente_o_local(self):
        if self.cliente:
            return self.cliente.nombre_o_razon_social
        return self.local_vecino or "Sin especificar"

    @property
    def valor_unitario_calculado(self):
        if self.valor_fijo is not None:
            return float(self.valor_fijo)
        if self.variante and self.variante.precio_minimo:
            return float(self.variante.precio_minimo)
        return float(self.producto.precio_minimo or self.producto.precio_sugerido or 0)

    @property
    def subtotal_calculado(self):
        return self.cantidad * self.valor_unitario_calculado

class Expense(db.Model):
    __tablename__ = 'expenses'
    
    id = db.Column(db.Integer, primary_key=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    socio_id = db.Column(db.Integer, db.ForeignKey('socios.id'), nullable=True, index=True)
    tipo_gasto = db.Column(db.String(50), nullable=False) # 'Gasto Diario' o 'Costo Indirecto'
    categoria = db.Column(db.String(100), nullable=False)
    descripcion = db.Column(db.String(255), nullable=True)
    monto = db.Column(db.Numeric(10, 2), nullable=False)
    metodo_pago = db.Column(db.String(50), nullable=False, default='efectivo')
    fecha_gasto = db.Column(db.DateTime, default=obtener_hora_bogota)

    usuario = db.relationship('User', backref='gastos', lazy=True)
    socio = db.relationship('Socio', backref='gastos', lazy=True)

    def __init__(self, **kwargs):
        super(Expense, self).__init__(**kwargs)

class Cliente(db.Model):
    __tablename__ = 'clientes'

    id = db.Column(db.Integer, primary_key=True)
    nombre_o_razon_social = db.Column(db.String(150), nullable=False)
    documento_o_nit = db.Column(db.String(50), unique=True, nullable=True, index=True)
    telefono = db.Column(db.String(50), nullable=True)
    contacto_persona = db.Column(db.String(100), nullable=True) # Nombre de la persona encargada
    local_numero = db.Column(db.String(50), nullable=True) # Número o identificación del local
    email = db.Column(db.String(120), nullable=True)
    direccion = db.Column(db.String(255), nullable=True)
    zona = db.Column(db.String(100), nullable=True) # Zona geográfica: Centro, Norte, San José, etc.
    notas = db.Column(db.Text, nullable=True)
    creado_por_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True) # ID del vendedor/admin que lo creó
    socio_id = db.Column(db.Integer, db.ForeignKey('socios.id'), nullable=True, index=True)
    activo = db.Column(db.Boolean, default=True, server_default='1', nullable=False)
    fecha_registro = db.Column(db.DateTime, default=obtener_hora_bogota)

    socio = db.relationship('Socio', lazy=True)

    facturas = db.relationship('FacturaBodega', backref='cliente', lazy=True)
    abonos = db.relationship('AbonoBodega', backref='cliente', lazy=True)
    ventas = db.relationship('Sale', backref='cliente', lazy=True, order_by='Sale.fecha_venta.desc()')
    abonos_credito = db.relationship('CreditPayment', backref='cliente', lazy=True, order_by='CreditPayment.fecha_pago.desc()')

    def __init__(self, **kwargs):
        if 'nombre' in kwargs and 'nombre_o_razon_social' not in kwargs:
            kwargs['nombre_o_razon_social'] = kwargs.pop('nombre')
        if 'documento' in kwargs and 'documento_o_nit' not in kwargs:
            kwargs['documento_o_nit'] = kwargs.pop('documento')
        super(Cliente, self).__init__(**kwargs)

    @property
    def nombre(self):
        return self.nombre_o_razon_social

    @nombre.setter
    def nombre(self, val):
        self.nombre_o_razon_social = val

    @property
    def documento(self):
        return self.documento_o_nit

    @documento.setter
    def documento(self, val):
        self.documento_o_nit = val

    @property
    def total_comprado_pos(self):
        return sum(float(v.monto_total or 0) for v in self.ventas)

    @property
    def total_abonado_pos(self):
        return sum(float(v.monto_abonado or 0) if v.es_credito else float(v.monto_total or 0) for v in self.ventas)

    @property
    def saldo_credito_pendiente(self):
        return sum(float(v.saldo_pendiente or 0) for v in self.ventas if v.es_credito and float(v.saldo_pendiente or 0) > 0)

    @property
    def deuda_por_socio(self):
        """Retorna lista ordenada [{'socio_id', 'nombre', 'color_badge', 'monto'}] prorrateada según los perfumes de cada factura."""
        acum = {}
        for v in self.ventas:
            if not v.es_credito or float(v.saldo_pendiente or 0) <= 0:
                continue
            tot_v = float(v.monto_total or 0)
            saldo_v = float(v.saldo_pendiente or 0)
            if tot_v <= 0:
                continue
            ratio = saldo_v / tot_v
            for d in v.detalles:
                if not d.socio:
                    continue
                sid = d.socio_id
                if sid not in acum:
                    acum[sid] = {
                        'socio_id': sid,
                        'nombre': d.socio.nombre,
                        'color_badge': d.socio.color_badge or 'primary',
                        'monto': 0.0
                    }
                acum[sid]['monto'] += (float(d.precio_venta_final or 0) * (d.cantidad_vendida or 0)) * ratio
        return sorted([x for x in acum.values() if x['monto'] > 0.01], key=lambda x: x['socio_id'])

    @property
    def maneos_activos(self):
        return [m for m in self.maneos if m.estado == 'PENDIENTE']

    @property
    def saldo_maneos_pendiente(self):
        return sum(m.subtotal_calculado for m in self.maneos if m.estado == 'PENDIENTE')

    @property
    def unidades_maneos_pendientes(self):
        return sum(m.cantidad for m in self.maneos if m.estado == 'PENDIENTE')

    @property
    def total_historico_prestado(self):
        return sum(m.subtotal_calculado for m in self.maneos)

    @property
    def total_historico_cobrado(self):
        return sum(m.subtotal_calculado for m in self.maneos if m.estado == 'FACTURADO')

    @property
    def total_historico_devuelto(self):
        return sum(m.subtotal_calculado for m in self.maneos if m.estado == 'DEVUELTO')

    @property
    def total_contado(self):
        return sum(f.monto_total for f in self.facturas if f.modalidad == 'contado')

    @property
    def total_credito(self):
        return sum(f.monto_total for f in self.facturas if f.modalidad == 'credito')

    @property
    def total_abonado(self):
        return sum(a.monto for a in self.abonos if not (a.factura and a.factura.modalidad == 'contado'))

    @property
    def deuda_total(self):
        return self.total_credito - self.total_abonado

    @property
    def estado_global(self):
        return "Con Deuda" if (self.deuda_total > 0 or self.saldo_maneos_pendiente > 0) else "Al Día"

class FacturaBodega(db.Model):
    __tablename__ = 'facturas_bodega'

    id = db.Column(db.Integer, primary_key=True)
    cliente_id = db.Column(db.Integer, db.ForeignKey('clientes.id'), nullable=False)
    usuario_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    numero_factura = db.Column(db.String(100), nullable=False)
    archivo_ruta = db.Column(db.String(255), nullable=True)
    monto_total = db.Column(db.Numeric(10, 2), nullable=False, default=0.0)
    modalidad = db.Column(db.String(50), nullable=False, default='credito') # contado o credito
    estado = db.Column(db.String(50), nullable=False, default='Pendiente') # Pendiente, Parcial, Pagado
    fecha_subida = db.Column(db.DateTime, default=obtener_hora_bogota)

    usuario = db.relationship('User', backref='facturas_subidas', lazy=True)
    abonos = db.relationship('AbonoBodega', backref='factura', lazy=True, cascade="all, delete-orphan")
    detalles = db.relationship('FacturaBodegaDetalle', backref='factura', lazy=True, cascade="all, delete-orphan")

    def __init__(self, **kwargs):
        super(FacturaBodega, self).__init__(**kwargs)

    @property
    def saldo_pendiente(self):
        # Esta propiedad se vuelve menos relevante con abonos globales, 
        # pero podemos mantenerla como una referencia teórica si no hay abonos.
        # Sin embargo, para no romper código existente, la dejamos así por ahora.
        total_abonado_factura = sum(abono.monto for abono in self.abonos) or 0
        return self.monto_total - total_abonado_factura

class FacturaBodegaDetalle(db.Model):
    __tablename__ = 'facturas_bodega_detalles'

    id = db.Column(db.Integer, primary_key=True)
    factura_id = db.Column(db.Integer, db.ForeignKey('facturas_bodega.id'), nullable=False)
    producto_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=False)
    variant_id = db.Column(db.Integer, db.ForeignKey('product_variants.id'), nullable=True)
    cantidad = db.Column(db.Integer, nullable=False)
    precio_venta = db.Column(db.Numeric(10, 2), nullable=True) # Opcional para futuros análisis

    producto = db.relationship('Product', backref='detalles_factura_bodega', lazy=True)
    variante = db.relationship('ProductVariant', backref='detalles_factura_bodega_rel', lazy=True)

    def __init__(self, **kwargs):
        super(FacturaBodegaDetalle, self).__init__(**kwargs)

class AbonoBodega(db.Model):
    __tablename__ = 'abonos_bodega'

    id = db.Column(db.Integer, primary_key=True)
    cliente_id = db.Column(db.Integer, db.ForeignKey('clientes.id'), nullable=False)
    factura_id = db.Column(db.Integer, db.ForeignKey('facturas_bodega.id'), nullable=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    monto = db.Column(db.Numeric(10, 2), nullable=False)
    metodo_pago = db.Column(db.String(50), nullable=False, default='efectivo')
    observacion = db.Column(db.String(255), nullable=True)
    fecha_abono = db.Column(db.DateTime, default=obtener_hora_bogota)

    usuario = db.relationship('User', backref='abonos_registrados', lazy=True)

    def __init__(self, **kwargs):
        super(AbonoBodega, self).__init__(**kwargs)

class Provider(db.Model):
    __tablename__ = 'providers'
    
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(150), nullable=False)
    empresa = db.Column(db.String(150), nullable=True)
    telefono = db.Column(db.String(50), nullable=True)
    fecha_creacion = db.Column(db.DateTime, default=obtener_hora_bogota)
    
    facturas = db.relationship('ProviderInvoice', backref='provider', cascade='all, delete-orphan', lazy=True)
    pagos = db.relationship('ProviderPayment', backref='provider', cascade='all, delete-orphan', lazy=True)

class ProviderInvoice(db.Model):
    __tablename__ = 'provider_invoices'
    
    id = db.Column(db.Integer, primary_key=True)
    provider_id = db.Column(db.Integer, db.ForeignKey('providers.id'), nullable=False)
    monto_total = db.Column(db.Numeric(10, 2), nullable=False)
    numero_factura = db.Column(db.String(100), nullable=True)
    descripcion = db.Column(db.String(255), nullable=True)
    comprobante = db.Column(db.String(255), nullable=True)
    fecha_factura = db.Column(db.DateTime, default=obtener_hora_bogota)

class ProviderPayment(db.Model):
    __tablename__ = 'provider_payments'
    
    id = db.Column(db.Integer, primary_key=True)
    provider_id = db.Column(db.Integer, db.ForeignKey('providers.id'), nullable=False)
    monto_abonado = db.Column(db.Numeric(10, 2), nullable=False)
    observacion = db.Column(db.String(255), nullable=True)
    fecha_pago = db.Column(db.DateTime, default=obtener_hora_bogota)

class ServerPayment(db.Model):
    __tablename__ = 'server_payments'

    id = db.Column(db.Integer, primary_key=True)
    anio = db.Column(db.Integer, nullable=False)
    mes = db.Column(db.Integer, nullable=False)
    estado = db.Column(db.String(20), nullable=False, default='pagado')
    fecha_pago = db.Column(db.DateTime, default=obtener_hora_bogota)
    observacion = db.Column(db.String(255), nullable=True)

    def __init__(self, **kwargs):
        super(ServerPayment, self).__init__(**kwargs)

class PriceApproval(db.Model):
    """Modelo para solicitudes y aprobaciones remotas de precios en tiempo real."""
    __tablename__ = 'price_approvals'

    id = db.Column(db.Integer, primary_key=True)
    vendedor_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True, index=True)
    variant_id = db.Column(db.Integer, db.ForeignKey('product_variants.id'), nullable=True)
    nombre_producto = db.Column(db.String(200), nullable=False)
    precio_original = db.Column(db.Numeric(10, 2), nullable=False)
    precio_solicitado = db.Column(db.Numeric(10, 2), nullable=False)
    precio_aprobado = db.Column(db.Numeric(10, 2), nullable=True)
    estado = db.Column(db.String(20), nullable=False, default='pendiente', index=True)  # 'pendiente', 'aprobado', 'rechazado', 'cancelada', 'utilizada'
    admin_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    motivo = db.Column(db.String(255), nullable=True) # Justificación del vendedor
    motivo_rechazo = db.Column(db.Text, nullable=True)
    fecha_solicitud = db.Column(db.DateTime, default=obtener_hora_bogota, index=True)
    fecha_resolucion = db.Column(db.DateTime, nullable=True)

    sale_id = db.Column(db.Integer, db.ForeignKey('sales.id'), nullable=True, index=True)

    vendedor = db.relationship('User', foreign_keys=[vendedor_id], backref='solicitudes_precio')
    admin = db.relationship('User', foreign_keys=[admin_id], backref='aprobaciones_resueltas')
    producto = db.relationship('Product', foreign_keys=[product_id], backref='aprobaciones_precio')
    variante = db.relationship('ProductVariant', foreign_keys=[variant_id], backref='aprobaciones_precio')
    sale = db.relationship('Sale', foreign_keys=[sale_id], backref='aprobaciones_precio')

    def __init__(self, **kwargs):
        super(PriceApproval, self).__init__(**kwargs)


