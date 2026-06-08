#include <dht_nonblocking.h>
//#include "dht_nonblocking.h"
//#include <DHT/dht_nonblocking.h>
#include <LiquidCrystal.h>

#define DHT_SENSOR_TYPE DHT_TYPE_11

static const int DHT_SENSOR_PIN = 2;
DHT_nonblocking dht_sensor( DHT_SENSOR_PIN, DHT_SENSOR_TYPE );
int pinHumedadSuelo = A0;
int pinNivelAgua = A1;
int valorSuelo = 0;
int valorNivel = 0;

int pinBomba = 3;     // Pin para el relay de la bomba
int pinValvula = 4;   // Pin para el relay de la electrovalvula

LiquidCrystal lcd(7,8,9,10,11,12);

void setup( )
{
  Serial.begin( 9600);

  pinMode(pinBomba, OUTPUT);
  digitalWrite(pinBomba, LOW);

  pinMode(pinValvula, OUTPUT);
  digitalWrite(pinValvula, LOW);

  lcd.begin(16,2);
  //lcd.setCursor(0,0);
  lcd.print("Iniciando...");
}


static bool measure_environment( float *temperature, float *humidity )
{
  static unsigned long measurement_timestamp = millis( );

  if( millis( ) - measurement_timestamp > 3000ul )
  {
    if( dht_sensor.measure( temperature, humidity ) == true )
    {
      measurement_timestamp = millis( );
      return( true );
    }
  }

  return( false );
}


void loop( )
{
  float temperature;
  float humidity;
  valorSuelo = analogRead(pinHumedadSuelo);
  valorNivel = analogRead(pinNivelAgua);
  
  if( measure_environment( &temperature, &humidity ) == true )
  {
    Serial.print( "T:" );//en grados C
    Serial.print( temperature, 1 );
    Serial.print( ", H:" );//%
    Serial.print( humidity, 1 );
    Serial.print( ", Suelo:" );
    Serial.print(valorSuelo);
    Serial.print( ", Nivel:" );
    Serial.println(valorNivel);

    lcd.clear();
    lcd.setCursor(0, 0);
    lcd.print("T:");
    lcd.print(temperature, 1);
    lcd.print("C H:");
    lcd.print(humidity, 1);
    lcd.print("%");

    lcd.setCursor(0, 1);
    lcd.print("Su:"); lcd.print(valorSuelo);
    lcd.print(" Nv:"); lcd.print(valorNivel);
    
  }
  if (Serial.available()) {
    String linea = Serial.readStringUntil('\n');  // Recibe línea de Arduino
    linea.trim(); // Elimina espacios en blanco al inicio y al final
    // Evaluar la instrucción del servidor
    if (linea == "ENCENDER_RIEGO") { 
      lcd.clear();
      lcd.setCursor(0, 0);
      lcd.print("Regando...");
      
      digitalWrite(pinValvula, HIGH); // 1. Abre la valvula
      delay(500);                     // Espera medio segundo
      digitalWrite(pinBomba, HIGH);   // 2. Enciende la bomba
      
      delay(3000);                    // Tiempo de riego (ej. 3 segundos)
      
      digitalWrite(pinBomba, LOW);    // 3. Apaga la bomba
      delay(500);
      digitalWrite(pinValvula, LOW);  // 4. Cierra la valvula
      
      lcd.clear();
    }
  }
  //valorLluvia=analogRead(pinLluvia);
  //Serial.println(valorLluvia);
  //delay(1000);
}