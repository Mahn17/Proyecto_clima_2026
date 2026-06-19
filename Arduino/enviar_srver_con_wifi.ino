#include <ESP8266WiFi.h>
#include <ESP8266HTTPClient.h>
#include <WiFiManager.h> // Librería de WiFiManager
#include <EEPROM.h>
#include <WiFiUdp.h>

#define EEPROM_SIZE 100
String servidor;
WiFiUDP udp;
unsigned int puertoUDP = 4210;

// VARIABLE NUEVA: Contador de fallos
int fallos_conexion = 0; 

bool buscarServidor(String& ip_destino){
  udp.begin(puertoUDP);
  Serial.println("Esperando mensaje del servidor...");

  unsigned long start = millis();
  while(millis() - start < 10000){
    int packetSize = udp.parsePacket();
    if(packetSize){
      char buffer[100];
      // Leemos dejando 1 espacio libre para el tapón de cierre
      int len = udp.read(buffer, sizeof(buffer) - 1); 
      if (len > 0) {
        buffer[len] = '\0'; // Agregamos el fin de cadena para cortar la basura de la RAM
      }
      String mensaje = String(buffer);

      Serial.println("Mensaje recibido: " + mensaje);

      if(mensaje.startsWith("SERVIDOR:")){
        ip_destino = mensaje.substring(9);
        ip_destino.trim(); // Limpia cualquier salto de línea o espacio invisible
        // MODIFICACION: Enviar confirmacion de recibido al servidor por UDP
        udp.beginPacket(udp.remoteIP(), udp.remotePort());
        udp.write("IP_RECIBIDA_POR_ESP");
        udp.endPacket();
        
        udp.stop();
        return true;
      }
    }
    delay(100);
  }
  udp.stop();
  return false;
}

// Función para guardar la IP del servidor en EEPROM
void guardarServidor(String ip) {
  EEPROM.begin(EEPROM_SIZE);
  for (int i = 0; i < ip.length(); ++i) {
    EEPROM.write(i, ip[i]);
  }
  EEPROM.write(ip.length(), '\0');  // Fin de cadena
  EEPROM.commit();
}

// Función para leer la IP del servidor desde EEPROM
String leerServidor() {
  EEPROM.begin(EEPROM_SIZE);
  char ip[100];
  for (int i = 0; i < EEPROM_SIZE; ++i) {
    ip[i] = EEPROM.read(i);
    if (ip[i] == '\0') break;
  }
  return String(ip);
}

void setup() {
  Serial.begin(9600);
  EEPROM.begin(EEPROM_SIZE);

  pinMode(LED_BUILTIN, OUTPUT);
  digitalWrite(LED_BUILTIN, HIGH); // Apagar LED (inverso en ESP)

  WiFiManager wifiManager;

  if(!wifiManager.autoConnect("ESP_Config")){
    Serial.println("Fallo al conectar. Reiniciando...");
    delay(3000);
    ESP.restart();
  }
  
  Serial.println("Conectado a: " + WiFi.SSID()+" esperando mensaje de ip...");
  // Guarda y muestra el valor del servidor
  //servidor = String(custom_server.getValue());
  String ip_servidor;
  if(!buscarServidor(ip_servidor)){
    //Campo personalizado para la IP del servidor
    WiFiManagerParameter custom_server("server", "URL del servidor", leerServidor().c_str(), 100);
    wifiManager.addParameter(&custom_server);

    // Inicia el portal de configuración si no hay red guardada
    wifiManager.startConfigPortal("ESP_Config");
    ip_servidor = String(custom_server.getValue());
  Serial.println("Servidor: " + ip_servidor);
  }
  //guardarServidor(servidor);
  Serial.println("Servidor: " + ip_servidor);
  servidor = ip_servidor;
}

void loop() {
  if (Serial.available()) {
    String linea = Serial.readStringUntil('\n');  // Recibe línea de Arduino
    linea.trim();
    
    if (WiFi.status() == WL_CONNECTED) {
      HTTPClient http;
      WiFiClient client;

      http.begin(client, servidor);
      http.addHeader("Content-Type", "application/x-www-form-urlencoded");

      if(linea.startsWith("T:")){
        String datos = "dato=" + linea;
        
        int httpCode = http.POST(datos);
        
        // MODIFICACION: Validacion de fallos
        if (httpCode > 0) {
          fallos_conexion = 0; // Se reinicia el contador al recibir respuesta
          
          String payload = http.getString(); 
          
          // Enviamos la respuesta al Arduino por Serial
          if(payload.length() > 0) {
            Serial.println(payload);
          }
  
          digitalWrite(LED_BUILTIN, LOW);  
          delay(300);
          digitalWrite(LED_BUILTIN, HIGH); 
        } else {
          fallos_conexion++;
          Serial.println("Error enviando al servidor. Fallo #" + String(fallos_conexion));
          
          if(fallos_conexion >= 5) {
             Serial.println("Limite de fallos superado. Borrando red y levantando Access Point...");
             delay(1000);
             WiFiManager wifiManager;
             wifiManager.resetSettings(); // Borra la red WiFi actual
             ESP.restart(); // Reinicia el chip para que abra la red "ESP_Config" nuevamente
          }
        }
      }
      http.end();
    }
  }
}