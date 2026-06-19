# servidor.py
from flask import Flask, request, render_template, redirect
import sqlite3
import smtplib
from datetime import datetime
import pytz
from email.mime.text import MIMEText
import ssl
from datetime import datetime, timedelta
import threading
import socket
import time

# Throttles separados para no mezclar el spam de "sin agua" con el de "umbrales"
ultimo_envio_alerta = datetime.min
ultimo_envio_agua = datetime.min
activar_bomba_flag = False
app = Flask(__name__)

# Umbral fijo de hardware (resolución del sensor analógico), no se edita desde config
RESOLUCION_SENSOR_SUELO = 1023

# Valor mínimo del sensor de nivel que indica que el depósito está vacío.
# Fijo en código (no editable desde /config) porque depende del hardware, no de preferencia del usuario.
NIVEL_MINIMO_AGUA = 200


def humedad_suelo_a_porcentaje(valor_crudo):
    """Convierte la lectura cruda del sensor (0=muy húmedo, 1023=muy seco) a % de humedad."""
    porcentaje = ((RESOLUCION_SENSOR_SUELO - valor_crudo) / RESOLUCION_SENSOR_SUELO) * 100
    return round(max(0, min(100, porcentaje)), 1)


def guardar_dato(temp, hum, suelo_pct, nivel):
    conn = sqlite3.connect('sensores.db')
    c = conn.cursor()

    zona = pytz.timezone('America/Hermosillo')
    fecha_local = datetime.now(zona).strftime('%Y-%m-%d %H:%M:%S')

    c.execute('INSERT INTO datos (fecha, temperatura, humedad, suelo, nivel) VALUES (?, ?, ?, ?, ?)',
              (fecha_local, temp, hum, suelo_pct, nivel))
    conn.commit()
    conn.close()


def obtener_config(clave):
    conn = sqlite3.connect('sensores.db')
    c = conn.cursor()
    c.execute('SELECT valor FROM config WHERE clave = ?', (clave,))
    resultado = c.fetchone()
    conn.close()
    return resultado[0] if resultado else None


def obtener_config_todo():
    conn = sqlite3.connect('sensores.db')
    c = conn.cursor()
    c.execute('SELECT clave, valor FROM config')
    configuraciones = dict(c.fetchall())
    conn.close()
    return configuraciones


def calcular_indice_sequedad(temp, hum, suelo_pct, config):
    """
    Índice 0-100 que combina temperatura, humedad ambiental y humedad del suelo (%),
    usando los umbrales configurables desde /config en vez de números fijos en código.
    """
    indice = 0

    temp_max = float(config.get('temp_umbral_max', 35))
    if temp > temp_max:
        indice += 30
    elif temp > temp_max - 5:
        indice += 20
    elif temp > temp_max - 10:
        indice += 10

    hum_min = float(config.get('hum_umbral_min', 30))
    if hum < hum_min:
        indice += 30
    elif hum < hum_min + 20:
        indice += 15

    # suelo_umbral ahora se interpreta como % mínimo de humedad deseado en el suelo
    suelo_umbral = float(config.get('suelo_umbral', 30))
    if suelo_pct < suelo_umbral:
        indice += 50
    elif suelo_pct < suelo_umbral + 10:
        indice += 35
    elif suelo_pct < suelo_umbral + 20:
        indice += 20

    return min(indice, 100)


def evaluar_riego(temp, hum, suelo_pct, config):
    indice = calcular_indice_sequedad(temp, hum, suelo_pct, config)

    if indice >= 60:
        estado = "REGAR"
    elif indice >= 40:
        estado = "VIGILAR"
    else:
        estado = "OK"

    return {"indice": indice, "estado": estado}


def enviar_correo(asunto, cuerpo, destinatario):
    remitente = 'a220203714@unison.mx'

    mensaje = MIMEText(cuerpo)
    mensaje['Subject'] = asunto
    mensaje['From'] = remitente
    mensaje['To'] = destinatario

    try:
        context = ssl.create_default_context()
        servidor = smtplib.SMTP('smtp.office365.com', 587)
        servidor.ehlo()
        servidor.starttls(context=context)
        servidor.ehlo()
        servidor.login(remitente, 'Uv1s7A3ykG')
        servidor.send_message(mensaje)
        servidor.quit()
        print("Correo enviado")
    except Exception as e:
        print("Error al enviar correo:", e)


def construir_correo_umbral(temp, hum, suelo_pct, nivel, indice, estado_riego):
    zona = pytz.timezone('America/Hermosillo')
    fecha_local = datetime.now(zona).strftime('%Y-%m-%d %H:%M:%S')

    cuerpo = (
        f"Fecha: {fecha_local}\n"
        f"Temperatura: {temp}°C\n"
        f"Humedad ambiental: {hum}%\n"
        f"Humedad del suelo: {suelo_pct}%\n"
        f"Nivel de agua: {nivel}\n"
        f"Índice de sequedad: {indice}% ({estado_riego})"
    )
    return "Alerta de umbral - Sensor de riego", cuerpo


def construir_correo_sin_agua(temp, hum, suelo_pct, nivel):
    zona = pytz.timezone('America/Hermosillo')
    fecha_local = datetime.now(zona).strftime('%Y-%m-%d %H:%M:%S')

    cuerpo = (
        f"Fecha: {fecha_local}\n"
        f"Nivel de agua critico: {nivel}\n"
        f"Temperatura: {temp}°C\n"
        f"Humedad ambiental: {hum}%\n"
        f"Humedad del suelo: {suelo_pct}%\n\n"
        f"El contenedor de agua esta bajo. El riego automatico ha sido suspendido."
    )
    return "Alerta critica - Sin agua en el deposito", cuerpo


@app.route('/datos', methods=['POST'])
def recibir():
    global ultimo_envio_alerta
    global ultimo_envio_agua
    global activar_bomba_flag

    dato = request.form.get('dato')
    if not dato:
        return "ERROR", 400

    print(f" Dato crudo recibido del ESP8266: '{dato}'")
    try:
        # Esperamos algo como: T:24.5,H:60.1,Suelo:400,Nivel:150
        partes = dato.split(',')
        temp = float(partes[0].split(':')[1])
        hum = float(partes[1].split(':')[1])
        suelo_crudo = int(partes[2].split(':')[1])
        nivel = int(partes[3].split(':')[1])

        suelo_pct = humedad_suelo_a_porcentaje(suelo_crudo)

        guardar_dato(temp, hum, suelo_pct, nivel)
        print(f"Guardado: T={temp} H={hum} Suelo={suelo_pct}% N={nivel}")

        config = obtener_config_todo()
        nivel_minimo_agua = NIVEL_MINIMO_AGUA

        temp_umbral_max = float(config.get('temp_umbral_max', 35))
        hum_umbral_max = float(config.get('hum_umbral_max', 80))
        temp_umbral_min = float(config.get('temp_umbral_min', 10))
        hum_umbral_min = float(config.get('hum_umbral_min', 30))

        ahora = datetime.now()
        hay_agua = nivel >= nivel_minimo_agua

        resultado_riego = evaluar_riego(temp, hum, suelo_pct, config)
        indice = resultado_riego["indice"]
        estado_riego = resultado_riego["estado"]

        respuesta = "OK"

        # 1. Sin agua en el deposito: alerta cada hora, riego automatico suspendido
        if not hay_agua:
            tiempo_desde_agua = (ahora - ultimo_envio_agua).total_seconds()
            if tiempo_desde_agua >= 3600:
                correo = config.get('correo_destino')
                if correo:
                    asunto, cuerpo = construir_correo_sin_agua(temp, hum, suelo_pct, nivel)
                    enviar_correo(asunto, cuerpo, correo)
                    ultimo_envio_agua = ahora

        # 2. Umbrales fuera de rango: alerta maximo 1 vez cada 10 minutos
        fuera_de_umbral = (
            temp >= temp_umbral_max or temp <= temp_umbral_min or
            hum >= hum_umbral_max or hum <= hum_umbral_min
        )
        if fuera_de_umbral:
            tiempo_desde_alerta = (ahora - ultimo_envio_alerta).total_seconds()
            if tiempo_desde_alerta >= 600:
                correo = config.get('correo_destino')
                if correo:
                    asunto, cuerpo = construir_correo_umbral(temp, hum, suelo_pct, nivel, indice, estado_riego)
                    enviar_correo(asunto, cuerpo, correo)
                    ultimo_envio_alerta = ahora

        # 3. Riego automatico solo si hay agua disponible y el indice indica REGAR
        if hay_agua and estado_riego == "REGAR":
            respuesta = "ENCENDER_RIEGO"

        # 4. Riego manual por boton del dashboard (tiene prioridad, pero respeta nivel de agua)
        if activar_bomba_flag:
            if hay_agua:
                respuesta = "ENCENDER_RIEGO"
            activar_bomba_flag = False

        return respuesta, 200

    except Exception as e:
        print("Error procesando dato:", e)
        return "ERROR", 400


@app.route('/dashboard')
def dashboard():
    conn = sqlite3.connect('sensores.db')
    c = conn.cursor()

    # Obtener los últimos 100 registros
    c.execute('SELECT fecha, temperatura, humedad, suelo, nivel FROM datos ORDER BY fecha DESC LIMIT 100')
    datos = c.fetchall()

    # Obtener la última fecha registrada
    c.execute('SELECT MAX(fecha) FROM datos')
    ultima_actualizacion = c.fetchone()[0]

    conn.close()

    fechas = [fila[0] for fila in datos][::-1]
    temperaturas = [fila[1] for fila in datos][::-1]
    humedades = [fila[2] for fila in datos][::-1]
    suelos = [fila[3] for fila in datos][::-1]
    niveles = [fila[4] for fila in datos][::-1]
    tabla = list(zip(fechas, temperaturas, humedades, suelos, niveles))

    return render_template('dashboard.html',
                           fechas=fechas,
                           temperaturas=temperaturas,
                           humedades=humedades,
                           suelos=suelos,
                           niveles=niveles,
                           tabla=tabla,
                           ultima_actualizacion=ultima_actualizacion)


@app.route('/api/activar_bomba', methods=['POST'])
def api_activar_bomba():
    global activar_bomba_flag
    activar_bomba_flag = True
    return {"mensaje": "Instruccion recibida. La bomba se encendera en el proximo reporte del sensor."}


@app.route('/correo-prueba')
def correo_prueba():
    try:
        temp = 35.0
        hum = 75.0
        suelo_pct = 20.0
        nivel = 50
        config = obtener_config_todo()
        resultado = evaluar_riego(temp, hum, suelo_pct, config)
        correo = config.get('correo_destino')
        asunto, cuerpo = construir_correo_umbral(temp, hum, suelo_pct, nivel, resultado["indice"], resultado["estado"])
        enviar_correo(asunto, cuerpo, correo)
        return "Correo de prueba enviado con éxito", 200
    except Exception as e:
        return f"Error al enviar correo: {e}", 500


@app.route('/')
def inicio():
    return redirect('/dashboard')


@app.route('/config', methods=['GET', 'POST'])
def config():
    conn = sqlite3.connect('sensores.db')
    c = conn.cursor()
    if request.method == 'POST':
        claves = [
            'temp_umbral_max', 'hum_umbral_max',
            'temp_umbral_min', 'hum_umbral_min',
            'suelo_umbral',
            'correo_destino'
        ]
        for clave in claves:
            nuevo_valor = request.form.get(clave)
            if nuevo_valor is not None:
                c.execute('UPDATE config SET valor = ? WHERE clave = ?', (nuevo_valor, clave))
        conn.commit()
    c.execute('SELECT clave, valor FROM config')
    configuraciones = dict(c.fetchall())
    conn.close()
    return render_template('config.html', config=configuraciones)


@app.route('/api/datos')
def api_datos():
    pagina = int(request.args.get('pagina', 1))
    por_pagina = 25
    offset = (pagina - 1) * por_pagina

    conn = sqlite3.connect('sensores.db')
    c = conn.cursor()

    # Obtener total de registros
    c.execute('SELECT COUNT(*) FROM datos')
    total = c.fetchone()[0]

    # Obtener la página de datos
    c.execute('SELECT fecha, temperatura, humedad, suelo, nivel FROM datos ORDER BY fecha DESC LIMIT ? OFFSET ?', (por_pagina, offset))
    datos = c.fetchall()
    conn.close()

    fechas = [d[0] for d in datos]
    temperaturas = [d[1] for d in datos]
    humedades = [d[2] for d in datos]
    suelos = [d[3] for d in datos]
    niveles = [d[4] for d in datos]

    return {
        "fechas": fechas,
        "temperaturas": temperaturas,
        "humedades": humedades,
        "suelos": suelos,
        "niveles": niveles,
        "total": total,
        "pagina": pagina
    }


def obtener_ip_local():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # No hace falta que exista
        ip = s.getsockname()[0]
    except Exception:
        ip = "127.0.0.1"
    finally:
        s.close()
    return ip


def enviar_broadcast():
    puerto = 4210  # Puerto en el que escuchará el ESP
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)

    # Configuramos un tiempo de espera muy corto para escuchar
    sock.settimeout(1.0)

    while True:
        ip = obtener_ip_local()
        mensaje = f'SERVIDOR:http://{ip}:5000/datos'.encode()
        sock.sendto(mensaje, ('<broadcast>', puerto))
        print("Broadcast enviado...")

        # El servidor espera hasta 5 segundos escuchando si algun ESP le responde
        tiempo_inicio = time.time()
        while time.time() - tiempo_inicio < 5.0:
            try:
                # Intenta recibir la confirmacion del ESP
                data, addr = sock.recvfrom(1024)
                print(f"Confirmacion recibida de {addr[0]}: {data.decode()}")
            except socket.timeout:
                # Pasa al siguiente ciclo del while interno si no llego nada en 1 segundo
                pass
            except Exception as e:
                print(f"Error escuchando UDP: {e}")


if __name__ == '__main__':
    threading.Thread(target=enviar_broadcast, daemon=True).start()
    app.run(host='0.0.0.0', port=5000)