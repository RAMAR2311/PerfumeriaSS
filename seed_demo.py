"""Script independiente para poblar o limpiar datos de demostración de alta perfumería (COP)."""
import argparse
from datetime import timedelta
from decimal import Decimal

from app import create_app
from models import (
    db,
    User,
    Socio,
    Product,
    Sale,
    SaleDetail,
    SalePayment,
    Expense,
    StockAdjustment,
    PriceApproval,
    obtener_hora_bogota,
    seed_initial_socios,
)

DEMO_TAG = '[DEMO]'
DEMO_SKUS = {
    'SAU-100',
    'KHA-100',
    'BLEU-100',
    'AVENTUS-100',
    'EROS-100',
    'INVIC-100',
    'YSL-Y-100',
    'BR540-70',
    'GOODGIRL-80',
    'OMBRE-100',
}


def limpiar_demo():
    """Elimina únicamente los registros de demostración sin tocar usuarios ni socios."""
    demo_prods = Product.query.filter(Product.sku.in_(DEMO_SKUS)).all()
    demo_prod_ids = [p.id for p in demo_prods]

    sale_ids = set()
    if demo_prod_ids:
        detalles = SaleDetail.query.filter(SaleDetail.product_id.in_(demo_prod_ids)).all()
        sale_ids = {d.sale_id for d in detalles}

        PriceApproval.query.filter(PriceApproval.product_id.in_(demo_prod_ids)).delete(synchronize_session=False)
        StockAdjustment.query.filter(StockAdjustment.product_id.in_(demo_prod_ids)).delete(synchronize_session=False)

    if sale_ids:
        SalePayment.query.filter(SalePayment.sale_id.in_(sale_ids)).delete(synchronize_session=False)
        SaleDetail.query.filter(SaleDetail.sale_id.in_(sale_ids)).delete(synchronize_session=False)
        Sale.query.filter(Sale.id.in_(sale_ids)).delete(synchronize_session=False)

    if demo_prod_ids:
        Product.query.filter(Product.id.in_(demo_prod_ids)).delete(synchronize_session=False)

    Expense.query.filter(Expense.descripcion.like(f'{DEMO_TAG}%')).delete(synchronize_session=False)
    db.session.commit()
    print('[OK] Datos de demostración eliminados. Usuarios y socios conservados intactos.')


def poblar_demo():
    """Inserta catálogo, ventas (incluyendo mixtas) y gastos realistas en COP."""
    seed_initial_socios()
    santiago = Socio.query.filter_by(slug='santiago').first()
    sebastian = Socio.query.filter_by(slug='sebastian').first()
    vendedor = User.query.filter_by(rol='admin').first() or User.query.first()

    if not santiago or not sebastian:
        raise RuntimeError('No se encontraron los socios Santiago y Sebastián en la base de datos.')
    if not vendedor:
        raise RuntimeError('No existe ningún usuario en la base de datos para registrar ventas/gastos.')

    # Evitar duplicados si se vuelve a ejecutar
    if Product.query.filter(Product.sku.in_(DEMO_SKUS)).first():
        limpiar_demo()

    # 1. Catálogo de 12 fragancias (6 Santiago, 6 Sebastián) con 2 SKUs compartidos (SAU-100 y KHA-100)
    catalogo_data = [
        # --- SANTIAGO (6) ---
        (santiago.id, 'SAU-100', 'Dior Sauvage EDP 100ml', 10, 290000, 390000, 440000),
        (santiago.id, 'KHA-100', 'Lattafa Khamrah 100ml', 8, 180000, 240000, 280000),
        (santiago.id, 'BLEU-100', 'Bleu de Chanel EDP 100ml', 5, 340000, 460000, 520000),
        (santiago.id, 'AVENTUS-100', 'Creed Aventus 100ml', 4, 450000, 590000, 650000),
        (santiago.id, 'EROS-100', 'Versace Eros EDP 100ml', 9, 220000, 310000, 360000),
        (santiago.id, 'INVIC-100', 'Paco Rabanne Invictus 100ml', 7, 210000, 295000, 340000),
        # --- SEBASTIÁN (6) ---
        (sebastian.id, 'SAU-100', 'Dior Sauvage EDP 100ml', 6, 300000, 395000, 450000),
        (sebastian.id, 'KHA-100', 'Lattafa Khamrah 100ml', 11, 185000, 245000, 285000),
        (sebastian.id, 'YSL-Y-100', 'YSL Y EDP 100ml', 7, 310000, 420000, 480000),
        (sebastian.id, 'BR540-70', 'Baccarat Rouge 540 EDP 70ml', 4, 430000, 570000, 640000),
        (sebastian.id, 'GOODGIRL-80', 'CH Good Girl EDP 80ml', 8, 270000, 370000, 420000),
        (sebastian.id, 'OMBRE-100', 'Tom Ford Ombre Leather 100ml', 5, 390000, 520000, 590000),
    ]

    productos = {}
    for socio_id, sku, nombre, stock, costo, minimo, sugerido in catalogo_data:
        prod = Product(
            socio_id=socio_id,
            sku=sku,
            nombre=nombre,
            tipo_inventario='tienda',
            cantidad_stock=stock,
            precio_costo=Decimal(str(costo)),
            precio_minimo=Decimal(str(minimo)),
            precio_sugerido=Decimal(str(sugerido)),
            observacion=f'{DEMO_TAG} Fragancia original de alta perfumería',
            activo=True,
        )
        db.session.add(prod)
        productos[(socio_id, sku)] = prod

    db.session.flush()

    ahora = obtener_hora_bogota()

    # 2. Ventas del mes actual (9 ventas: 3 Santiago, 3 Sebastián, 3 Mixtas)
    ventas_spec = [
        # Solo Santiago
        (ahora - timedelta(days=5), [{'key': (santiago.id, 'SAU-100'), 'cant': 2, 'precio': 440000}], [('efectivo', 880000)]),
        (ahora - timedelta(days=3), [{'key': (santiago.id, 'BLEU-100'), 'cant': 2, 'precio': 520000}], [('nequi', 1040000)]),
        (ahora - timedelta(hours=4), [{'key': (santiago.id, 'EROS-100'), 'cant': 1, 'precio': 360000}], [('efectivo', 360000)]),
        # Solo Sebastián
        (ahora - timedelta(days=4), [{'key': (sebastian.id, 'YSL-Y-100'), 'cant': 2, 'precio': 480000}], [('bancolombia', 960000)]),
        (ahora - timedelta(days=2), [{'key': (sebastian.id, 'BR540-70'), 'cant': 2, 'precio': 640000}], [('efectivo', 600000), ('nequi', 680000)]),
        (ahora - timedelta(hours=2), [{'key': (sebastian.id, 'GOODGIRL-80'), 'cant': 1, 'precio': 420000}], [('daviplata', 420000)]),
        # Mixtas (ambos socios en el mismo ticket)
        (
            ahora - timedelta(days=2, hours=3),
            [
                {'key': (santiago.id, 'KHA-100'), 'cant': 2, 'precio': 280000},
                {'key': (sebastian.id, 'SAU-100'), 'cant': 1, 'precio': 450000},
            ],
            [('efectivo', 1010000)],
        ),
        (
            ahora - timedelta(days=1),
            [
                {'key': (santiago.id, 'AVENTUS-100'), 'cant': 1, 'precio': 650000},
                {'key': (sebastian.id, 'OMBRE-100'), 'cant': 2, 'precio': 590000},
            ],
            [('bancolombia', 1830000)],
        ),
        (
            ahora - timedelta(minutes=35),
            [
                {'key': (santiago.id, 'SAU-100'), 'cant': 1, 'precio': 440000},
                {'key': (sebastian.id, 'KHA-100'), 'cant': 2, 'precio': 285000},
            ],
            [('efectivo', 500000), ('nequi', 510000)],
        ),
    ]

    for fecha_v, items, pagos in ventas_spec:
        metodo_principal = pagos[0][0] if len(pagos) == 1 else 'mixto'
        total_v = sum(Decimal(str(it['precio'])) * it['cant'] for it in items)
        venta = Sale(
            vendedor_id=vendedor.id,
            fecha_venta=fecha_v,
            monto_total=total_v,
            metodo_pago=metodo_principal,
        )
        db.session.add(venta)
        db.session.flush()

        for it in items:
            prod = productos[it['key']]
            stock_ant = prod.cantidad_stock
            prod.cantidad_stock -= it['cant']
            db.session.add(
                SaleDetail(
                    sale_id=venta.id,
                    socio_id=prod.socio_id,
                    product_id=prod.id,
                    cantidad_vendida=it['cant'],
                    precio_venta_final=Decimal(str(it['precio'])),
                    costo_unitario=prod.precio_costo,
                )
            )
            db.session.add(
                StockAdjustment(
                    product_id=prod.id,
                    admin_id=vendedor.id,
                    tipo_movimiento=f'Venta Demo #{venta.id}',
                    stock_anterior=stock_ant,
                    stock_nuevo=prod.cantidad_stock,
                    fecha_ajuste=fecha_v,
                )
            )

        for metodo_p, monto_p in pagos:
            db.session.add(
                SalePayment(
                    sale_id=venta.id,
                    metodo_pago=metodo_p,
                    monto=Decimal(str(monto_p)),
                )
            )

    # 3. Gastos del mes actual (1 Santiago, 1 Sebastián, 1 Compartido 50/50)
    gastos_demo = [
        Expense(
            usuario_id=vendedor.id,
            socio_id=santiago.id,
            tipo_gasto='Gasto Diario',
            categoria='Empaques e Insumos',
            descripcion=f'{DEMO_TAG} Cajas y bolsas de lujo',
            monto=Decimal('85000.00'),
            metodo_pago='efectivo',
            fecha_gasto=ahora - timedelta(days=2),
        ),
        Expense(
            usuario_id=vendedor.id,
            socio_id=sebastian.id,
            tipo_gasto='Gasto Diario',
            categoria='Transporte / Fletes',
            descripcion=f'{DEMO_TAG} Domicilios y envíos',
            monto=Decimal('60000.00'),
            metodo_pago='nequi',
            fecha_gasto=ahora - timedelta(days=1),
        ),
        Expense(
            usuario_id=vendedor.id,
            socio_id=None,
            tipo_gasto='Costo Indirecto',
            categoria='Servicios Públicos',
            descripcion=f'{DEMO_TAG} Servicios públicos y aseo boutique',
            monto=Decimal('240000.00'),
            metodo_pago='bancolombia',
            fecha_gasto=ahora - timedelta(days=3),
        ),
    ]
    db.session.add_all(gastos_demo)
    db.session.commit()

    # 4. Imprimir resumen esperado en el Dashboard
    inicio_mes = ahora.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    detalles_mes = SaleDetail.query.join(Sale).filter(Sale.fecha_venta >= inicio_mes).all()
    gastos_mes = Expense.query.filter(Expense.fecha_gasto >= inicio_mes).all()
    gastos_compartidos = sum(float(g.monto or 0) for g in gastos_mes if g.socio_id is None) / 2.0

    print('\n=== RESUMEN DEMO CARGADO EN POSTGRESQL ===')
    for s in [santiago, sebastian]:
        det_s = [d for d in detalles_mes if d.socio_id == s.id]
        uds = sum(d.cantidad_vendida for d in det_s)
        bruto = sum(float(d.precio_venta_final) * d.cantidad_vendida for d in det_s)
        costo = sum(float(d.costo_unitario) * d.cantidad_vendida for d in det_s)
        g_propio = sum(float(g.monto or 0) for g in gastos_mes if g.socio_id == s.id)
        g_total = g_propio + gastos_compartidos
        liq = bruto - g_total
        neta = (bruto - costo) - g_total
        print(
            f'- {s.nombre}: {uds} perfumes vendidos | Ventas Brutas: ${bruto:,.0f} | '
            f'Gastos (Prop.+50%): ${g_total:,.0f} | Ganancia Neta: ${neta:,.0f} | '
            f'Total a Recibir (Liquidación): ${liq:,.0f}'
        )
    bajos = Product.query.filter(Product.activo.is_(True), Product.cantidad_stock <= 10).count()
    print(f'- Productos con stock bajo (<=10 uds.): {bajos}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Seed de demostración para Perfumería SS')
    parser.add_argument('--limpiar', action='store_true', help='Elimina únicamente los datos de demostración')
    args = parser.parse_args()

    app = create_app()
    with app.app_context():
        if args.limpiar:
            limpiar_demo()
        else:
            poblar_demo()
