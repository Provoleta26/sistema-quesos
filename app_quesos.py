from datetime import datetime
import pandas as pd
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
      " iva REAL, total REAL, costo_total REAL)"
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
  return conn


conn = get_conn()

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
  st.title("Pedidos y Reparto")
  clientes = pd.read_sql_query("SELECT * FROM clientes", conn)
  productos = pd.read_sql_query("SELECT * FROM productos", conn)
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
    prod_id = st.selectbox(
        "Queso",
        productos["id"],
        format_func=lambda x: (
            f"{productos[productos['id']==x]['nombre'].values[0]} (Stock:"
            f" {productos[productos['id']==x]['stock_kg'].values[0]} kg)"
        ),
    )
    c3, c4 = st.columns(2)
    hormas = c3.number_input("Hormas", min_value=1, step=1)
    kilos = c4.number_input("Kilos Reales", min_value=0.1, step=0.1)
    if st.button("Confirmar Pedido", type="primary"):
      p = productos[productos["id"] == prod_id].iloc[0]
      cl = clientes[clientes["id"] == cli_id].iloc[0]
      if kilos > p["stock_kg"]:
        st.error("Stock insuficiente.")
      else:
        neto = round(float(p["precio_kg"]) * kilos, 2)
        iva = round(neto * (float(p["alicuota_iva"]) / 100), 2)
        tot = round(neto + iva, 2)
        costo_t = round(float(p["costo_kg"]) * kilos, 2)
        tfac = "A" if cl["condicion_iva"] == "RI" else "B"
        fecha = datetime.now().strftime("%Y-%m-%d")
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO pedidos (cliente_id, fecha, dia_entrega, tipo_factura,"
            " neto, iva, total, costo_total) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)"
            " RETURNING id",
            (int(cli_id), fecha, dia_ent, tfac, neto, iva, tot, costo_t),
        )
        pid = cur.fetchone()[0]
        cur.execute(
            "UPDATE productos SET stock_kg = stock_kg - %s, stock_hormas ="
            " stock_hormas - %s WHERE id = %s",
            (kilos, hormas, int(prod_id)),
        )
        cur.execute(
            "INSERT INTO cuenta_corriente (cliente_id, fecha, concepto,"
            " referencia_banco, monto) VALUES (%s,%s,%s,%s,%s)",
            (int(cli_id), fecha, f"Pedido {tfac} #{pid}", "-", tot),
        )
        st.success(f"Pedido #{pid} guardado. Factura {tfac} por ${tot:,.2f}")
  st.divider()
  dia_f = st.radio("Ver Reparto:", ["Jueves", "Viernes"], horizontal=True)
  df_r = pd.read_sql_query(
      "SELECT p.id AS Nro, c.nombre AS Cliente, c.direccion AS Direccion,"
      " c.telefono AS WhatsApp, p.tipo_factura AS Fac, p.total AS Total FROM"
      " pedidos p JOIN clientes c ON p.cliente_id = c.id WHERE p.dia_entrega ="
      f" '{dia_f}'",
      conn,
  )
  st.dataframe(df_r, use_container_width=True)

elif opcion.startswith("3"):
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
  st.dataframe(
      pd.read_sql_query("SELECT * FROM productos", conn),
      use_container_width=True,
  )

elif opcion.startswith("4"):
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
      cur.execute(
          "INSERT INTO clientes (nombre, cuit, condicion_iva, telefono,"
          " direccion, dia_reparto) VALUES (%s,%s,%s,%s,%s,%s)",
          (nom, cuit, iva, tel, dire, dia),
      )
      st.success(f"Cliente {nom} guardado.")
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
        f" WHERE cliente_id = {sel_c}",
        conn,
    )
    if not df_m.empty:
      df_m["Saldo"] = df_m["monto"].cumsum()
      st.dataframe(df_m, use_container_width=True)
      st.metric("Saldo Actual", f"${df_m['monto'].sum():,.2f}")

elif opcion.startswith("5"):
  st.title("Transferencias Banco BBVA")
  df_cl = pd.read_sql_query("SELECT id, nombre FROM clientes", conn)
  if not df_cl.empty:
    c1, c2, c3 = st.columns(3)
    cli_p = c1.selectbox(
        "Cliente",
        df_cl["id"],
        format_func=lambda x: df_cl[df_cl["id"] == x]["nombre"].values[0],
    )
    monto_p = c2.number_input("Monto Transferido", min_value=0.0)
    ref_p = c3.text_input("Nro Operación BBVA")
    if st.button("Acreditar Pago", type="primary"):
      fecha = datetime.now().strftime("%Y-%m-%d")
      cur = conn.cursor()
      cur.execute(
          "INSERT INTO cuenta_corriente (cliente_id, fecha, concepto,"
          " referencia_banco, monto) VALUES (%s,%s,%s,%s,%s)",
          (int(cli_p), fecha, "Transferencia BBVA", ref_p, -abs(monto_p)),
      )
      st.success("Pago acreditado.")

elif opcion.startswith("6"):
  st.title("Control de Gastos")
  c1, c2, c3 = st.columns(3)
  cat = c1.selectbox(
      "Categoría",
      ["Combustible / Flete", "Impuestos", "Energía", "Sueldos", "Otros"],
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
  st.dataframe(
      pd.read_sql_query("SELECT * FROM gastos ORDER BY id DESC", conn),
      use_container_width=True,
  )
