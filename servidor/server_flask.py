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

ultimo_envio = datetime.min  
activar_bomba_flag = False
app = Flask(__name__)

def guardar_dato(temp, hum, suelo, nivel):
    conn = sqlite3.connect('sensores.db')
    c = conn.cursor()

    zona = pytz.timezone('America/Hermosillo')
    fecha_local = datetime.now(zona).strftime('%Y-%m-%d %H:%M:%S')

    c.execute('INSERT INTO datos (fecha, temperatura, humedad, suelo, nivel) VALUES (?, ?, ?, ?, ?)',
              (fecha_local, temp, hum, suelo, nivel))
    conn.commit()
    conn.close()


def enviar_correo(temp, hum, suelo, nivel, destinatario):
    remitente = 'a220203714@unison.mx'
    asunto = 'Datos del sensor recibidos'

    if suelo > 600:
        estado_suelo = "Sin lluvia"
    elif suelo > 300:
        estado_suelo = "Lluvia ligera"
    else:
        estado_suelo = "Lluvia intensa"

    zona = pytz.timezone('America/Hermosillo')
    fecha_local = datetime.now(zona).strftime('%Y-%m-%d %H:%M:%S')
    
    cuerpo = f'Fecha: {fecha_local}\nTemperatura: {temp}°C\nHumedad: {hum}%\nHumedad del Suelo: {estado_suelo}\nNivel de agua: {nivel}'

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
        
def obtener_config(clave):
    conn = sqlite3.connect('sensores.db')
    c = conn.cursor()
    c.execute('SELECT valor FROM config WHERE clave = ?', (clave,))
    resultado = c.fetchone()
    conn.close()
    return resultado[0] if resultado else None


@app.route('/datos', methods=['POST'])
def recibir():
    global ultimo_envio
    global activar_bomba_flag

    dato = request.form.get('dato')
    if dato:
        print(f" Dato crudo recibido del ESP8266: '{dato}'")
        try:
            # Esperamos algo como: T:24.5,H:60.1,Suelo:400,Nivel:150
            partes = dato.split(',')
            temp = float(partes[0].split(':')[1])
            hum = float(partes[1].split(':')[1])
            suelo = int(partes[2].split(':')[1])
            nivel = int(partes[3].split(':')[1])

            guardar_dato(temp, hum, suelo, nivel) # Actualiza tu funcion guardar_dato
            print(f"Guardado: T={temp} H={hum} S={suelo} N={nivel}")

            # Definir tus umbrales (puedes traerlos de tu config)
            temp_umbral_max = float(obtener_config('temp_umbral_max'))
            hum_umbral_max = float(obtener_config('hum_umbral_max'))
            temp_umbral_min = float(obtener_config('temp_umbral_min'))
            hum_umbral_min = float(obtener_config('hum_umbral_min'))
            nivel_minimo_agua = 200 # Ejemplo: Si baja de 200, no hay agua
            humedad_suelo_minima = 300 # Ejemplo: Si el suelo esta seco, regar

            ahora = datetime.now()
            tiempo_transcurrido = (ahora - ultimo_envio).total_seconds()
            
            respuesta = "OK"

            # 1. Verificar si NO hay agua en el tanque/recipiente
            if nivel < nivel_minimo_agua:
                # Enviar correo de alerta (limitado a 1 cada hora para no hacer spam, 3600 segundos)
                if tiempo_transcurrido >= 3600:
                    correo = obtener_config('correo_destino')
                    # Modifica enviar_correo para enviar un mensaje de "Nivel de agua critico"
                    enviar_correo(temp, hum, suelo, nivel, correo)
                    ultimo_envio = ahora
            
            if temp >= temp_umbral_max or hum >= hum_umbral_max or temp <= temp_umbral_min or hum <= hum_umbral_min or suelo < humedad_suelo_minima and tiempo_transcurrido >= 10:
                correo = obtener_config('correo_destino')
                enviar_correo(temp, hum, suelo, nivel, correo)
                ultimo_envio = ahora

            

            # 2. Verificar si necesita riego automatico (y solo si hay agua disponible)
            elif suelo < humedad_suelo_minima:
                respuesta = "ENCENDER_RIEGO"

            # 3. Riego manual por boton del dashboard
            if activar_bomba_flag:
                respuesta = "ENCENDER_RIEGO"
                activar_bomba_flag = False
                
            return respuesta, 200
            
        except Exception as e:
            print("Error procesando dato:", e)
            return "ERROR", 400
    else:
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
        # Datos de prueba
        temp = 35.0
        hum = 75.0
        suelo = 800
        nivel = 50

        enviar_correo(temp, hum, suelo, nivel)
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
        for clave in ['temp_umbral_max', 'hum_umbral_max', 'temp_umbral_max', 'hum_umbral_max', 'lluvia_umbral', 'correo_destino']:
            nuevo_valor = request.form.get(clave)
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
