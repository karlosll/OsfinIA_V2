"""Datos base: categorías del sistema, comercios frecuentes de Ecuador, planes y roles.

Se aplican con migraciones de datos y con `manage.py seed_base` (idempotente).
"""
from decimal import Decimal

from django.utils.text import slugify

EXPENSE_CATEGORIES = [
    # nombre, icono, color, palabras clave
    ("Comida y restaurantes", "utensils", "#E0A62E",
     "almuerzo,desayuno,merienda,cena,comida,restaurante,pizza,hamburguesa,pollo,encebollado,cafe,café,"
     "helado,snack,antojo,menestra,ceviche,hornado,salchipapa,sanduche,pan,bolón,bolon,tigrillo,delivery"),
    ("Supermercado", "cart", "#2BA24C",
     "supermercado,super,despensa,mercado,compras del mes,víveres,viveres,abarrotes,tienda,frutas,verduras"),
    ("Transporte", "bus", "#0087F6",
     "taxi,bus,metro,uber,cabify,indrive,didi,pasaje,peaje,parqueo,parqueadero,trole,ecovía,ecovia,metrovía"),
    ("Gasolina", "fuel", "#E5576F", "gasolina,combustible,diesel,diésel,tanqueo,tanquear,súper,extra,ecopaís"),
    ("Vivienda", "home", "#8FC0A9", "arriendo,alquiler,renta,alícuota,alicuota,condominio,hipoteca"),
    ("Servicios básicos", "bolt", "#2A97FF",
     "luz,agua,internet,teléfono,telefono,celular,plan celular,recarga,gas,cable,electricidad"),
    ("Salud", "heart", "#E5576F", "farmacia,medicina,medicinas,doctor,médico,medico,consulta,dentista,seguro médico,"
                                  "laboratorio,examen,pastillas,vitaminas,óptica"),
    ("Educación", "book", "#0087F6", "colegio,escuela,universidad,pensión,pension,matrícula,matricula,curso,libros,"
                                     "útiles,utiles,clases"),
    ("Entretenimiento", "film", "#E0A62E", "cine,concierto,fiesta,bar,discoteca,juego,juegos,salida,paseo,entrada"),
    ("Suscripciones", "repeat", "#2A97FF", "netflix,spotify,disney,hbo,max,prime,youtube,icloud,suscripción,"
                                           "suscripcion,membresía,gimnasio,gym"),
    ("Ropa y calzado", "shirt", "#8FC0A9", "ropa,zapatos,camisa,pantalón,pantalon,vestido,zapatillas,calzado"),
    ("Compras", "bag", "#9A9CAE", "compra,amazon,shein,temu,tecnología,celular nuevo,electrodoméstico,regalo"),
    ("Hogar", "sofa", "#8FC0A9", "ferretería,ferreteria,muebles,limpieza,detergente,reparación,arreglo,plomero"),
    ("Cuidado personal", "sparkles", "#E0A62E", "peluquería,peluqueria,barbería,barberia,corte,uñas,spa,cosméticos,"
                                                "maquillaje,shampoo"),
    ("Mascotas", "paw", "#2BA24C", "veterinario,mascota,perro,gato,balanceado,croquetas"),
    ("Deudas y préstamos", "credit-card", "#E5576F", "préstamo,prestamo,cuota del préstamo,pago de tarjeta,deuda,interés,intereses"),
    ("Viajes", "plane", "#0087F6", "viaje,hotel,vuelo,pasaje aéreo,hospedaje,airbnb,turismo"),
    ("Impuestos y trámites", "file", "#9A9CAE", "sri,impuesto,matrícula vehicular,multa,trámite,tramite,notaría"),
    ("Donaciones y regalos", "gift", "#E0A62E", "donación,donacion,diezmo,ofrenda,regalo,cumpleaños"),
    ("Otros gastos", "dots", "#62667A", ""),
]

INCOME_CATEGORIES = [
    ("Sueldo", "wallet", "#2BA24C", "sueldo,salario,quincena,pago de la empresa,rol de pagos,nómina,nomina"),
    ("Honorarios y freelance", "briefcase", "#33B356", "freelance,honorarios,proyecto,cliente me pagó,factura cobrada"),
    ("Ventas", "store", "#8FC0A9", "venta,vendí,vendi,negocio,emprendimiento"),
    ("Transferencias recibidas", "arrow-down", "#2A97FF", "me transfirieron,me depositaron,me pagaron,transferencia"),
    ("Décimos y bonos", "star", "#E0A62E", "décimo,decimo,bono,utilidades,aguinaldo"),
    ("Otros ingresos", "dots", "#62667A", ""),
]

# Comercios frecuentes en Ecuador -> categoría por defecto
MERCHANTS = [
    ("kfc", "KFC", "Comida y restaurantes", "kfc"),
    ("mcdonalds", "McDonald's", "Comida y restaurantes", "mcdonald,mc donalds,mcdonalds,mc"),
    ("burger king", "Burger King", "Comida y restaurantes", "burger king,bk"),
    ("pizza hut", "Pizza Hut", "Comida y restaurantes", "pizza hut"),
    ("dominos", "Domino's", "Comida y restaurantes", "domino,dominos"),
    ("juan valdez", "Juan Valdez", "Comida y restaurantes", "juan valdez"),
    ("sweet coffee", "Sweet & Coffee", "Comida y restaurantes", "sweet and coffee,sweet & coffee,sweet coffee"),
    ("menestras del negro", "Menestras del Negro", "Comida y restaurantes", "menestras del negro,menestras"),
    ("pedidosya", "PedidosYa", "Comida y restaurantes", "pedidos ya,pedidosya"),
    ("rappi", "Rappi", "Comida y restaurantes", "rappi"),
    ("supermaxi", "Supermaxi", "Supermercado", "supermaxi,megamaxi,maxi"),
    ("mi comisariato", "Mi Comisariato", "Supermercado", "mi comisariato,comisariato"),
    ("tia", "Almacenes Tía", "Supermercado", "tia,tía,almacenes tia"),
    ("coral", "Coral Hipermercados", "Supermercado", "coral"),
    ("aki", "Akí", "Supermercado", "aki,akí"),
    ("santa maria", "Santa María", "Supermercado", "santa maria,santa maría"),
    ("primax", "Primax", "Gasolina", "primax"),
    ("petroecuador", "Petroecuador", "Gasolina", "petroecuador,ep petroecuador"),
    ("terpel", "Terpel", "Gasolina", "terpel"),
    ("uber", "Uber", "Transporte", "uber"),
    ("cabify", "Cabify", "Transporte", "cabify"),
    ("indrive", "inDrive", "Transporte", "indrive,in drive"),
    ("didi", "DiDi", "Transporte", "didi"),
    ("netflix", "Netflix", "Suscripciones", "netflix"),
    ("spotify", "Spotify", "Suscripciones", "spotify"),
    ("disney", "Disney+", "Suscripciones", "disney,disney plus"),
    ("claro", "Claro", "Servicios básicos", "claro"),
    ("movistar", "Movistar", "Servicios básicos", "movistar"),
    ("cnt", "CNT", "Servicios básicos", "cnt"),
    ("netlife", "Netlife", "Servicios básicos", "netlife"),
    ("cnel", "CNEL", "Servicios básicos", "cnel,empresa electrica,empresa eléctrica"),
    ("fybeca", "Fybeca", "Salud", "fybeca"),
    ("sana sana", "Sana Sana", "Salud", "sana sana"),
    ("pharmacys", "Pharmacy's", "Salud", "pharmacys,pharmacy's"),
    ("cruz azul", "Farmacias Cruz Azul", "Salud", "cruz azul"),
    ("de prati", "De Prati", "Ropa y calzado", "de prati,deprati"),
    ("etafashion", "Etafashion", "Ropa y calzado", "etafashion"),
    ("marathon", "Marathon Sports", "Ropa y calzado", "marathon"),
    ("kywi", "Kywi", "Hogar", "kywi"),
    ("ferrisariato", "Ferrisariato", "Hogar", "ferrisariato"),
    ("pycca", "Pycca", "Hogar", "pycca"),
    ("cinemark", "Cinemark", "Entretenimiento", "cinemark"),
    ("supercines", "Supercines", "Entretenimiento", "supercines"),
    ("amazon", "Amazon", "Compras", "amazon"),
]

PLANS = [
    {
        "code": "free", "name": "Free", "price": Decimal("0.00"), "interval": "none", "is_premium": False,
        "wa_monthly_limit": 30, "sort_order": 0,
        "features": ["Registro ilimitado en la web", "Hasta 30 registros por WhatsApp al mes",
                     "Dashboard básico", "Hasta 2 presupuestos"],
    },
    {
        "code": "premium_monthly", "name": "Premium mensual", "price": Decimal("3.99"), "interval": "month",
        "is_premium": True, "wa_monthly_limit": None, "sort_order": 1,
        "features": ["WhatsApp sin límite", "Notas de voz y fotos de comprobantes", "Lectura de correos bancarios",
                     "Alertas de presupuesto", "Deudas y pagos fijos", "Reportes mensuales"],
    },
    {
        "code": "premium_annual", "name": "Premium anual", "price": Decimal("39.99"), "interval": "year",
        "is_premium": True, "wa_monthly_limit": None, "sort_order": 2,
        "features": ["Todo Premium", "Dos meses gratis", "Un solo pago al año"],
    },
]

STAFF_ROLES = [
    {"slug": "superadmin", "name": "Superadmin", "description": "Fundadores: todo el panel",
     "permissions": ["*"]},
    {"slug": "pagos", "name": "Operador de pagos", "description": "Valida transferencias y activa suscripciones",
     "permissions": ["payments.view", "payments.review", "users.view"]},
    {"slug": "soporte", "name": "Soporte", "description": "Atiende cuentas y errores de procesamiento",
     "permissions": ["users.view", "users.block", "support.reply", "finance.request"]},
]


def seed_categories(Category):
    for kind, items in (("expense", EXPENSE_CATEGORIES), ("income", INCOME_CATEGORIES)):
        for name, icon, color, keywords in items:
            Category.objects.update_or_create(
                ledger=None, slug=slugify(name), kind=kind,
                defaults={"name": name, "icon": icon, "color": color, "keywords": keywords},
            )


def seed_merchants(Merchant, Category):
    for key, display, cat_name, aliases in MERCHANTS:
        cat = Category.objects.filter(ledger=None, name=cat_name).first()
        Merchant.objects.update_or_create(
            key=key, defaults={"display_name": display, "default_category": cat, "aliases": aliases}
        )


def seed_plans(Plan):
    for p in PLANS:
        code = p["code"]
        Plan.objects.update_or_create(code=code, defaults={k: v for k, v in p.items() if k != "code"})


def seed_roles(StaffRole):
    from osfin.accounts.models import Perm

    for r in STAFF_ROLES:
        perms = Perm.ALL if r["permissions"] == ["*"] else r["permissions"]
        StaffRole.objects.update_or_create(
            slug=r["slug"], defaults={"name": r["name"], "description": r["description"], "permissions": perms}
        )


def seed_all():
    from osfin.accounts.models import StaffRole
    from osfin.billing.models import Plan
    from osfin.ingestion.models import Merchant
    from osfin.ledger.models import Category

    seed_categories(Category)
    seed_merchants(Merchant, Category)
    seed_plans(Plan)
    seed_roles(StaffRole)
