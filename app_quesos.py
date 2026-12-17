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
  creditos_clientes = []
  pagos_proveedores = []
  gastos_bancarios = []

  anio_actual = datetime.now().strftime("%Y")
  patron_fecha = re.compile(r"^(\d{2}/\d{2}(?:/\d{2,4})?)")
  patron_montos = re.compile(r"-?\d{1,3}(?:\.\d{3})*,\d{2}")
  patron_cuit = re.compile(r"\b(\d{2}-?\d{8}-?\d)\b")

  palabras_impuestos = [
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
  palabras_proveedores = [
      "PAGO A PROVEEDORES",
      "PAGO PROVEEDORES",
      "TRANSF. A TERCEROS",
      "TRANSFERENCIA EMITIDA",
      "DEBITO TRANSFERENCIA",
      "DÉBITO TRANSFERENCIA",
      "PAGOS AFIP",
      "VEP ",
  ]
  palabras_ignorar = [
      "SALDO ANTERIOR",
      "SALDO FINAL",
      "TRANSPORTE",
      "TOTAL ",
  ]

  with pdfplumber.open(archivo_pdf) as pdf:
    for page in pdf.pages:
      texto = page.extract_text() or ""
      lineas = texto.split("\n")
      i = 0
      while i < len(lineas):
        linea = lineas[i].strip()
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
          if any(p in det_up for p in palabras_ignorar):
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

          es_negativo = montos[0].startswith("-")
          if any(p in det_up for p in palabras_impuestos):
            gastos_bancarios.append(item)
          elif any(p in det_up for p in palabras_proveedores) or es_negativo:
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

if opcion.startswith("1"):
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

elif opcion.startswith("2"):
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
