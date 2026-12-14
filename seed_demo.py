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
    Cliente,
    CreditPayment,
    obtener_hora_bogota,
    seed_initial_socios,
)

DEMO_TAG = '[DEMO]'
DEMO_CLIENT_DOCS = {'DEMO-CLI-01', 'DEMO-CLI-02', 'DEMO-CLI-03'}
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
        CreditPayment.query.filter(CreditPayment.sale_id.in_(sale_ids)).delete(synchronize_session=False)
        SalePayment.query.filter(SalePayment.sale_id.in_(sale_ids)).delete(synchronize_session=False)
        SaleDetail.query.filter(SaleDetail.sale_id.in_(sale_ids)).delete(synchronize_session=False)
        Sale.query.filter(Sale.id.in_(sale_ids)).delete(synchronize_session=False)

    if demo_prod_ids:
        Product.query.filter(Product.id.in_(demo_prod_ids)).delete(synchronize_session=False)

    Cliente.query.filter(Cliente.documento_o_nit.in_(DEMO_CLIENT_DOCS)).delete(synchronize_session=False)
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

    # 3B. Clientes y Ventas a Crédito de Demostración (3 casos: Abono Parcial, Pendiente, Pagado)
    cli_laura = Cliente(nombre_o_razon_social='Laura Gómez', telefono='3104567890', documento_o_nit='DEMO-CLI-01', notas=f'{DEMO_TAG} Cliente frecuente - crédito mixto', creado_por_id=vendedor.id, activo=True)
    cli_carlos = Cliente(nombre_o_razon_social='Carlos Mendoza', telefono='3209876543', documento_o_nit='DEMO-CLI-02', notas=f'{DEMO_TAG} Crédito pendiente sin abono', creado_por_id=vendedor.id, activo=True)
    cli_sofia = Cliente(nombre_o_razon_social='Sofía Martínez', telefono='3153334455', documento_o_nit='DEMO-CLI-03', notas=f'{DEMO_TAG} Crédito cancelado en 2 cuotas', creado_por_id=vendedor.id, activo=True)
    db.session.add_all([cli_laura, cli_carlos, cli_sofia])
    db.session.flush()

    creditos_spec = [
        # 1. Laura: Mixta Santiago + Sebastián ($860.000), abono inicial $300k + 2do abono $200k -> Saldo $360.000
        (
            cli_laura,
            ahora - timedelta(days=3),
            [
                {'key': (santiago.id, 'SAU-100'), 'cant': 1, 'precio': 440000},
                {'key': (sebastian.id, 'GOODGIRL-80'), 'cant': 1, 'precio': 420000},
            ],
            [
                (ahora - timedelta(days=3), 'efectivo', 300000, 'Abono inicial en POS'),
                (ahora - timedelta(days=1), 'nequi', 200000, 'Segundo abono quincena'),
            ],
        ),
        # 2. Carlos: Solo Santiago ($520.000), $0 abonado -> Saldo $520.000
        (
            cli_carlos,
            ahora - timedelta(days=2),
            [{'key': (santiago.id, 'BLEU-100'), 'cant': 1, 'precio': 520000}],
            [],
        ),
        # 3. Sofía: Solo Sebastián ($285.000), pagado completo en 2 abonos -> Saldo $0
        (
            cli_sofia,
            ahora - timedelta(days=4),
            [{'key': (sebastian.id, 'KHA-100'), 'cant': 1, 'precio': 285000}],
            [
                (ahora - timedelta(days=4), 'efectivo', 150000, 'Abono inicial en POS'),
                (ahora - timedelta(hours=5), 'tarjeta', 135000, 'Cancelación total'),
            ],
        ),
    ]

    for cli, fecha_c, items_c, abonos_c in creditos_spec:
        total_c = sum(Decimal(str(it['precio'])) * it['cant'] for it in items_c)
        abonado_c = sum(Decimal(str(ab[2])) for ab in abonos_c)
        saldo_c = total_c - abonado_c
        estado_c = 'pagado' if saldo_c <= 0 else ('abono_parcial' if abonado_c > 0 else 'pendiente')

        v_cred = Sale(
            vendedor_id=vendedor.id,
            cliente_id=cli.id,
            fecha_venta=fecha_c,
            monto_total=total_c,
            metodo_pago='credito',
            es_credito=True,
            monto_abonado=abonado_c,
            saldo_pendiente=saldo_c,
            estado_pago=estado_c,
        )
        db.session.add(v_cred)
        db.session.flush()

        for it in items_c:
            prod = productos[it['key']]
            stock_ant = prod.cantidad_stock
            prod.cantidad_stock -= it['cant']
            db.session.add(SaleDetail(
                sale_id=v_cred.id,
                socio_id=prod.socio_id,
                product_id=prod.id,
                cantidad_vendida=it['cant'],
                precio_venta_final=Decimal(str(it['precio'])),
                costo_unitario=prod.precio_costo,
            ))
            db.session.add(StockAdjustment(
                product_id=prod.id,
                admin_id=vendedor.id,
                tipo_movimiento=f'Venta Crédito Demo #{v_cred.id}',
                stock_anterior=stock_ant,
                stock_nuevo=prod.cantidad_stock,
                fecha_ajuste=fecha_c,
            ))

        if abonos_c:
            # Primer abono como SalePayment en la fecha de la venta
            db.session.add(SalePayment(sale_id=v_cred.id, metodo_pago=abonos_c[0][1], monto=Decimal(str(abonos_c[0][2]))))
            for f_ab, met_ab, mon_ab, obs_ab in abonos_c:
                db.session.add(CreditPayment(
                    sale_id=v_cred.id,
                    cliente_id=cli.id,
                    monto=Decimal(str(mon_ab)),
                    metodo_pago=met_ab,
                    fecha_pago=f_ab,
                    observacion=obs_ab,
                    usuario_id=vendedor.id,
                ))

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
