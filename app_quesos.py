from datetime import datetime
import re
import pandas as pd
import pdfplumber
import psycopg2
import streamlit as st

st.set_page_config(page_title="Distribuidora de Quesos", layout="wide")

if "autenticado" not in st.session_state:
  st.session_state.autenticado = False

if not st.session_state.autenticado:
  st.title("Acceso al Sistema Contable")
  st.caption("Distribuidora de Quesos | Acceso Restringido")
  clave = st.text_input("Ingresá la contraseña de la empresa:", type="password")
  if st.button("Ingresar", type="primary"):
    if clave == st.secrets["APP_PASSWORD"]:
      st.session_state.autenticado = True
      st.rerun()
    else:
      st.error("Contraseña incorrecta.")
  st.stop()

@st.cache_resource
def get_conn():
  conn = psycopg2.connect(st.secrets["DB_URI"])
  conn.autocommit = True
  c = conn.cursor()
  c.execute(
      "CREATE TABLE IF NOT EXISTS clientes (id SERIAL PRIMARY KEY, nombre"
      " TEXT, cuit TEXT, condicion_iva TEXT, telefono TEXT, direccion TEXT,"
      " dia_reparto TEXT)"
  )
  c.execute(
      "CREATE TABLE IF NOT EXISTS productos (id SERIAL PRIMARY KEY, codigo"
      " TEXT, nombre TEXT, costo_kg REAL, precio_kg REAL, alicuota_iva REAL,"
      " stock_kg REAL, stock_hormas INTEGER)"
  )
  c.execute(
      "CREATE TABLE IF NOT EXISTS pedidos (id SERIAL PRIMARY KEY, cliente_id"
      " INTEGER, fecha TEXT, dia_entrega TEXT, tipo_factura TEXT, neto REAL,"
      " iva REAL, total REAL, costo_total REAL, detalle_resumen TEXT)"
  )
  c.execute(
      "CREATE TABLE IF NOT EXISTS cuenta_corriente (id SERIAL PRIMARY KEY,"
      " cliente_id INTEGER, fecha TEXT, concepto TEXT, referencia_banco TEXT,"
      " monto REAL)"
  )
  c.execute(
      "CREATE TABLE IF NOT EXISTS gastos (id SERIAL PRIMARY KEY, fecha TEXT,"
      " categoria TEXT, descripcion TEXT, monto REAL)"
  )
  c.execute(
      "ALTER TABLE pedidos ADD COLUMN IF NOT EXISTS detalle_resumen TEXT"
  )
  return conn

conn = get_conn()

def limpiar_importe_ar(valor):
  if pd.isna(valor):
    return 0.0
  if isinstance(valor, (int, float)):
    return float(valor)
  txt = str(valor).replace("$", "").strip()
  if "," in txt and "." in txt:
    txt = txt.replace(".", "").replace(",", ".")
  elif "," in txt:
    txt = txt.replace(",", ".")
  try:
    return float(txt)
  except ValueError:
    return 0.0

def analizar_resumen_pdf_bbva(archivo_pdf):
  creditos_clientes, pagos_proveedores, gastos_bancarios = [], [], []
  anio_actual = datetime.now().strftime("%Y")
  patron_fecha = re.compile(r"^(\d{2}/\d{2}(?:/\d{2,4})?)")
  patron_montos = re.compile(r"-?\d{1,3}(?:\.\d{3})*,\d{2}")
  patron_cuit = re.compile(r"\b(\d{2}-?\d{8}-?\d)\b")

  pal_imp = [
      "COMISION",
      "COMISIÓN",
      "IMP.",
      "IMPUESTO",
      "LEY 25.413",
      "LEY 25413",
      "IVA ",
      "PERCEP",
      "IIBB",
      "ING. BRUTOS",
      "SIRCREB",
      "SELLOS",
      "MANTENIMIENTO",
      "CARGO ",
  ]
  pal_prov = [
      "PAGO A PROVEEDORES",
      "PAGO PROVEEDORES",
      "TRANSF. A TERCEROS",
      "TRANSFERENCIA EMITIDA",
      "DEBITO TRANSFERENCIA",
      "DÉBITO TRANSFERENCIA",
      "PAGOS AFIP",
      "VEP ",
  ]
  pal_ign = ["SALDO ANTERIOR", "SALDO FINAL", "TRANSPORTE", "TOTAL "]

  en_caja_ahorro = False
  with pdfplumber.open(archivo_pdf) as pdf:
    for page in pdf.pages:
      texto = page.extract_text() or ""
      lineas = texto.split("\n")
      i = 0
      while i < len(lineas):
        linea = lineas[i].strip()
        linea_up = linea.upper()
        if "CAJA DE AHORRO" in linea_up or "CAJA AHORRO" in linea_up:
          en_caja_ahorro = True
        elif "CUENTA CORRIENTE" in linea_up:
          en_caja_ahorro = False
        if en_caja_ahorro:
          i += 1
          continue
        m_fecha = patron_fecha.match(linea)
        montos = patron_montos.findall(linea)
        if m_fecha and montos:
          fecha_raw = m_fecha.group(1)
          fecha_fmt = (
              f"{fecha_raw}/{anio_actual}" if len(fecha_raw) == 5 else fecha_raw
          )
          detalle = linea
          if (
              i + 1 < len(lineas)
              and not patron_fecha.match(lineas[i + 1].strip())
              and not patron_montos.findall(lineas[i + 1])
          ):
            detalle += " " + lineas[i + 1].strip()
            i += 1
          det_up = detalle.upper()
          if any(p in det_up for p in pal_ign):
            i += 1
            continue
          importe = abs(limpiar_importe_ar(montos[0]))
          if importe <= 0:
            i += 1
            continue
          m_cuit = patron_cuit.search(detalle)
          cuit_encontrado = re.sub(r"\D", "", m_cuit.group(1)) if m_cuit else ""
          desc_limpia = patron_fecha.sub("", detalle).strip()
          for m in montos:
            desc_limpia = desc_limpia.replace(m, "").strip()
          item = {
              "fecha": fecha_fmt,
              "descripcion": desc_limpia,
              "cuit": cuit_encontrado,
              "importe": importe,
          }
          if any(p in det_up for p in pal_imp):
            gastos_bancarios.append(item)
          elif any(p in det_up for p in pal_prov) or montos[0].startswith("-"):
            pagos_proveedores.append(item)
          else:
            creditos_clientes.append(item)
        i += 1
  return creditos_clientes, pagos_proveedores, gastos_bancarios

st.sidebar.title("Sistema Contable")
st.sidebar.caption("Resp. Inscripto | Banco BBVA")

if st.sidebar.button("Cerrar Sesión"):
  st.session_state.autenticado = False
  st.rerun()

opcion = st.sidebar.radio(
    "Ir a:",
    [
        "1 - Tablero",
        "2 - Pedidos",
        "3 - Stock",
        "4 - Clientes",
        "5 - Banco BBVA",
        "6 - Gastos",
    ],
)

if opcion == "1 - Tablero":
  st.title("Tablero de Rentabilidad")
  df_v = pd.read_sql_query("SELECT neto, costo_total FROM pedidos", conn)
  df_g = pd.read_sql_query("SELECT monto FROM gastos", conn)
  df_c = pd.read_sql_query("SELECT monto FROM cuenta_corriente", conn)
  v_netas = float(df_v["neto"].sum()) if not df_v.empty else 0.0
  c_merc = float(df_v["costo_total"].sum()) if not df_v.empty else 0.0
  g_op = float(df_g["monto"].sum()) if not df_g.empty else 0.0
  deuda = float(df_c["monto"].sum()) if not df_c.empty else 0.0
  c1, c2, c3, c4 = st.columns(4)
  c1.metric("Ventas Netas", f"${v_netas:,.2f}")
  c2.metric("Margen Bruto", f"${v_netas - c_merc:,.2f}")
  c3.metric("Gastos", f"${g_op:,.2f}")
  c4.metric("Rentabilidad Neta", f"${v_netas - c_merc - g_op:,.2f}")
  st.divider()
  st.subheader(f"Total por Cobrar en Calle: ${deuda:,.2f}")
  st.divider()
  with st.expander("Mantenimiento: Vaciar datos de prueba"):
    if st.checkbox("Confirmar borrado total de datos"):
      if st.button("Borrar Todos los Datos de Prueba", type="primary"):
        cur = conn.cursor()
        cur.execute(
            "TRUNCATE TABLE cuenta_corriente, pedidos, gastos, productos,"
            " clientes RESTART IDENTITY;"
        )
        st.success("Base de datos vaciada por completo.")
        st.rerun()

elif opcion == "2 - Pedidos":
  st.title("Pedidos y Reparto (Múltiples Quesos)")
  clientes = pd.read_sql_query("SELECT * FROM clientes", conn)
  productos = pd.read_sql_query("SELECT * FROM productos", conn)
  if "carrito" not in st.session_state:
    st.session_state.carrito = []
  if clientes.empty or productos.empty:
    st.warning(
        "Primero cargá al menos 1 cliente (opción 4) y 1 queso (opción 3)."
    )
  else:
    c1, c2 = st.columns(2)
    cli_id = c1.selectbox(
        "Cliente",
        clientes["id"],
        format_func=lambda x: clientes[clientes["id"] == x]["nombre"].values[0],
    )
    dia_ent = c2.selectbox("Día de Reparto", ["Jueves", "Viernes"])
    st.subheader("Agregar quesos al pedido")
    col_p1, col_p2, col_p3, col_p4 = st.columns([3, 1, 1, 1])
    prod_id = col_p1.selectbox(
        "Variedad de Queso",
        productos["id"],
        format_func=lambda x: (
            f"{productos[productos['id']==x]['nombre'].values[0]} (Stock:"
            f" {productos[productos['id']==x]['stock_kg'].values[0]} kg)"
        ),
    )
    hormas = col_p2.number_input("Hormas", min_value=1, step=1)
    kilos = col_p3.number_input("Kilos Reales", min_value=0.1, step=0.1)
    if col_p4.button("Agregar ítem"):
      p = productos[productos["id"] == prod_id].iloc[0]
      if kilos > p["stock_kg"]:
        st.error("Stock insuficiente.")
      else:
        neto_item = round(float(p["precio_kg"]) * kilos, 2)
        iva_item = round(neto_item * (float(p["alicuota_iva"]) / 100), 2)
        st.session_state.carrito.append({
            "prod_id": int(prod_id),
            "nombre": p["nombre"],
            "hormas": int(hormas),
            "kilos": float(kilos),
            "neto": neto_item,
            "iva": iva_item,
            "total": round(neto_item + iva_item, 2),
            "costo": round(float(p["costo_kg"]) * kilos, 2),
        })
    if st.session_state.carrito:
      df_car = pd.DataFrame(st.session_state.carrito)
      st.dataframe(
          df_car[["nombre", "hormas", "kilos", "neto", "iva", "total"]],
          use_container_width=True,
      )
      tot_ped = df_car["total"].sum()
      st.write(f"**Total del Pedido (IVA incluido): ${tot_ped:,.2f}**")
      b1, b2 = st.columns(2)
      if b1.button("Confirmar Pedido Completo", type="primary"):
        cl = clientes[clientes["id"] == cli_id].iloc[0]
        tfac = "A" if cl["condicion_iva"] == "RI" else "B"
        fecha = datetime.now().strftime("%Y-%m-%d")
        resumen_txt = ", ".join(
            [f"{r['nombre']} ({r['kilos']}kg)" for r in st.session_state.carrito]
        )
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO pedidos (cliente_id, fecha, dia_entrega, tipo_factura,"
            " neto, iva, total, costo_total, detalle_resumen) VALUES"
            " (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (
                int(cli_id),
                fecha,
                dia_ent,
                tfac,
                round(float(df_car["neto"].sum()), 2),
                round(float(df_car["iva"].sum()), 2),
                round(float(tot_ped), 2),
                round(float(df_car["costo"].sum()), 2),
                resumen_txt,
            ),
        )
        pid = cur.fetchone()[0]
        for item in st.session_state.carrito:
          cur.execute(
              "UPDATE productos SET stock_kg = stock_kg - %s, stock_hormas ="
              " stock_hormas - %s WHERE id = %s",
              (item["kilos"], item["hormas"], item["prod_id"]),
          )
        cur.execute(
            "INSERT INTO cuenta_corriente (cliente_id, fecha, concepto,"
            " referencia_banco, monto) VALUES (%s,%s,%s,%s,%s)",
            (int(cli_id), fecha, f"Pedido {tfac} #{pid}", "-", float(tot_ped)),
        )
        st.session_state.carrito = []
        st.success(
            f"Pedido #{pid} confirmado. Factura {tfac} por ${tot_ped:,.2f}"
        )
        st.rerun()
      if b2.button("Vaciar Lista"):
        st.session_state.carrito = []
        st.rerun()
  st.divider()
  dia_f = st.radio("Ver Reparto:", ["Jueves", "Viernes"], horizontal=True)
  df_r = pd.read_sql_query(
      "SELECT p.id AS Nro, c.nombre AS Cliente, c.direccion AS Direccion,"
      " p.detalle_resumen AS Mercaderia, p.tipo_factura AS Fac, p.total AS"
      " Total FROM pedidos p JOIN clientes c ON p.cliente_id = c.id WHERE"
      f" p.dia_entrega = '{dia_f}' ORDER BY p.id DESC",
      conn,
  )
  st.dataframe(df_r, use_container_width=True)

elif opcion == "3 - Stock":
  st.title("Stock de Quesos")
  c1, c2, c3 = st.columns(3)
  cod = c1.text_input("Código")
  nom = c2.text_input("Nombre del Queso")
  ali = c3.selectbox("IVA %", [21.0, 10.5])
  c4, c5, c6, c7 = st.columns(4)
  costo = c4.number_input("Costo por Kg", min_value=0.0, step=100.0)
  precio = c5.number_input("Precio Venta Neto Kg", min_value=0.0, step=100.0)
  kg = c6.number_input("Kilos", min_value=0.0, step=1.0)
  hormas = c7.number_input("Hormas", min_value=0, step=1)
  if st.button("Guardar Queso", type="primary"):
    if nom:
      cur = conn.cursor()
      cur.execute(
          "INSERT INTO productos (codigo, nombre, costo_kg, precio_kg,"
          " alicuota_iva, stock_kg, stock_hormas) VALUES"
          " (%s,%s,%s,%s,%s,%s,%s)",
          (cod, nom, costo, precio, ali, kg, hormas),
      )
      st.success("Queso guardado.")
      st.rerun()
  st.dataframe(
      pd.read_sql_query("SELECT * FROM productos", conn),
      use_container_width=True,
  )

elif opcion == "4 - Clientes":
  st.title("Clientes y Cuentas Corrientes")
  c1, c2, c3 = st.columns(3)
  nom = c1.text_input("Nombre / Razón Social")
  cuit = c2.text_input("CUIT (sin guiones)")
  iva = c3.selectbox("Condición IVA", ["RI", "Monotributo", "Consumidor Final"])
  c4, c5, c6 = st.columns(3)
  tel = c4.text_input("WhatsApp (ej: 54911...)")
  dire = c5.text_input("Dirección")
  dia = c6.selectbox("Día Reparto", ["Jueves", "Viernes"])
  if st.button("Guardar Cliente", type="primary"):
    if nom:
      cur = conn.cursor()
      cuit_limpio = "".join(filter(str.isdigit, cuit))
      cur.execute(
          "INSERT INTO clientes (nombre, cuit, condicion_iva, telefono,"
          " direccion, dia_reparto) VALUES (%s,%s,%s,%s,%s,%s)",
          (nom, cuit_limpio, iva, tel, dire, dia),
      )
      st.success(f"Cliente {nom} guardado.")
      st.rerun()
  df_cl = pd.read_sql_query("SELECT * FROM clientes", conn)
  st.dataframe(df_cl, use_container_width=True)
  if not df_cl.empty:
    st.divider()
    sel_c = st.selectbox(
        "Ver Cuenta Corriente de:",
        df_cl["id"],
        format_func=lambda x: df_cl[df_cl["id"] == x]["nombre"].values[0],
    )
    df_m = pd.read_sql_query(
        "SELECT fecha, concepto, referencia_banco, monto FROM cuenta_corriente"
        f" WHERE cliente_id = {sel_c} ORDER BY id ASC",
        conn,
    )
    if not df_m.empty:
      df_m["Saldo"] = df_m["monto"].cumsum()
      st.dataframe(df_m, use_container_width=True)
      st.metric("Saldo Actual", f"${df_m['monto'].sum():,.2f}")

elif opcion == "5 - Banco BBVA":
  st.title("Conciliación Integral - Resumen Mensual BBVA (PDF)")
  archivo = st.file_uploader(
      "Subir Resumen Mensual BBVA (.pdf)", type=["pdf"]
  )
  df_cl = pd.read_sql_query("SELECT id, nombre, cuit FROM clientes", conn)
  if archivo is not None:
    creditos, proveedores, impuestos = analizar_resumen_pdf_bbva(archivo)
    tab_cli, tab_imp, tab_prov = st.tabs([
        f"1. Cobros Clientes ({len(creditos)})",
        f"2. Comisiones e Impuestos ({len(impuestos)})",
        f"3. Pagos a Proveedores ({len(proveedores)})",
    ])
    with tab_cli:
      if not creditos:
        st.info("No se detectaron transferencias de clientes en este PDF.")
      elif df_cl.empty:
        st.warning("Primero cargá tus clientes en la opción 4.")
      else:
        df_ya = pd.read_sql_query(
            "SELECT fecha, monto FROM cuenta_corriente WHERE monto < 0", conn
        )
        mapa_cuit = {}
        opciones_cli = {0: "-- Ignorar / No es cliente --"}
        for _, r in df_cl.iterrows():
          cid = int(r["id"])
          opciones_cli[cid] = f"{r['nombre']} (CUIT: {r['cuit']})"
                    c_dig = "".join(filter(str.isdigit, str(r["cuit"] or "")))
          if len(c_dig) == 11:
            mapa_cuit[c_dig] = cid
        seleccionados = []
        for idx, item in enumerate(creditos):
          match_id = mapa_cuit.get(item["cuit"], 0)
          if match_id == 0:
            desc_up = item["descripcion"].upper()
            for _, r in df_cl.iterrows():
              nom_up = str(r["nombre"]).strip().upper()
              if len(nom_up) >= 4 and nom_up in desc_up:
                match_id = int(r["id"])
                break
          duplicado = False
          if not df_ya.empty:
            dup_c = df_ya[
                (df_ya["fecha"] == item["fecha"])
                & ((df_ya["monto"].abs() - item["importe"]).abs() < 0.5)
            ]
            if not dup_c.empty:
              duplicado = True
          c1, c2, c3, c4 = st.columns([1.2, 3.8, 1.5, 2.5])
          c1.write(item["fecha"])
          c2.write(
              f"{item['descripcion']} ⚠️ (Ya acreditado)"
              if duplicado
              else item["descripcion"]
          )
          c3.write(f"**${item['importe']:,.2f}**")
          keys_l = list(opciones_cli.keys())
          def_idx = 0 if duplicado else keys_l.index(match_id)
          cli_el = c4.selectbox(
              "Asignar",
              keys_l,
              index=def_idx,
              format_func=lambda x: opciones_cli[x],
              key=f"pdf_cli_{idx}",
              label_visibility="collapsed",
          )
          if cli_el != 0:
            seleccionados.append((cli_el, item))
        if seleccionados and st.button(
            f"Acreditar {len(seleccionados)} Cobros en Cuenta Corriente",
            type="primary",
        ):
          cur = conn.cursor()
          for cid, it in seleccionados:
            cur.execute(
                "INSERT INTO cuenta_corriente (cliente_id, fecha, concepto,"
                " referencia_banco, monto) VALUES (%s,%s,%s,%s,%s)",
                (
                    int(cid),
                    it["fecha"],
                    "Transferencia BBVA (PDF)",
                    it["descripcion"][:35],
                    -abs(it["importe"]),
                ),
            )
          st.success(f"Se acreditaron {len(seleccionados)} cobros.")
          st.rerun()
    with tab_imp:
      if not impuestos:
        st.info("No se detectaron comisiones ni impuestos bancarios.")
      else:
        df_imp = pd.DataFrame(impuestos)
        st.dataframe(
            df_imp[["fecha", "descripcion", "importe"]],
            use_container_width=True,
        )
        st.metric(
            "Total Comisiones e Impuestos", f"${df_imp['importe'].sum():,.2f}"
        )
        if st.button(
            "Enviar Todos a Gastos (Impuestos y Bancarios)", type="primary"
        ):
          cur = conn.cursor()
          for it in impuestos:
            cur.execute(
                "INSERT INTO gastos (fecha, categoria, descripcion, monto)"
                " VALUES (%s,%s,%s,%s)",
                (
                    it["fecha"],
                    "Impuestos / Bancarios",
                    it["descripcion"][:50],
                    float(it["importe"]),
                ),
            )
          st.success(
              f"Se registraron {len(impuestos)} débitos bancarios en Gastos."
          )
          st.rerun()
    with tab_prov:
      if not proveedores:
        st.info("No se detectaron transferencias a proveedores.")
      else:
        df_prov = pd.DataFrame(proveedores)
        st.dataframe(
            df_prov[["fecha", "descripcion", "cuit", "importe"]],
            use_container_width=True,
        )
        st.metric(
            "Total Pagado a Proveedores", f"${df_prov['importe'].sum():,.2f}"
        )
  st.divider()
  st.subheader("Registro Manual Rápido de Transferencia")
  if not df_cl.empty:
    c1, c2, c3 = st.columns(3)
    cli_p = c1.selectbox(
        "Cliente",
        df_cl["id"],
        format_func=lambda x: df_cl[df_cl["id"] == x]["nombre"].values[0],
    )
    monto_p = c2.number_input("Monto Transferido", min_value=0.0)
    ref_p = c3.text_input("Nro Operación BBVA")
    if st.button("Acreditar Pago Manual", type="primary"):
      fecha = datetime.now().strftime("%Y-%m-%d")
      cur = conn.cursor()
      cur.execute(
          "INSERT INTO cuenta_corriente (cliente_id, fecha, concepto,"
          " referencia_banco, monto) VALUES (%s,%s,%s,%s,%s)",
          (int(cli_p), fecha, "Transferencia BBVA", ref_p, -abs(monto_p)),
      )
      st.success("Pago acreditado.")
      st.rerun()

elif opcion == "6 - Gastos":
  st.title("Control de Gastos")
  c1, c2, c3 = st.columns(3)
  cat = c1.selectbox(
      "Categoría",
      [
          "Combustible / Flete",
          "Impuestos / Bancarios",
          "Energía",
          "Sueldos",
          "Otros",
      ],
  )
  desc = c2.text_input("Detalle")
  monto = c3.number_input("Importe", min_value=0.0)
  if st.button("Registrar Gasto", type="primary"):
    fecha = datetime.now().strftime("%Y-%m-%d")
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO gastos (fecha, categoria, descripcion, monto) VALUES"
        " (%s,%s,%s,%s)",
        (fecha, cat, desc, monto),
    )
    st.success("Gasto registrado.")
    st.rerun()
  st.dataframe(
      pd.read_sql_query("SELECT * FROM gastos ORDER BY id DESC", conn),
      use_container_width=True,
  )


