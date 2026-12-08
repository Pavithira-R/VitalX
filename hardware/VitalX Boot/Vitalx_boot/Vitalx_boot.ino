/*
=====================================================================
                         VITALX
                 ESP32 SMART VITAL MONITOR
=====================================================================

ESP32
SSD1306 128x64 OLED
MAX30102  -> Heart Rate + SpO2
MPU6050   -> Motion / fall indication
AD8232    -> ECG acquisition
             ECG WAVEFORM IS NOT DISPLAYED

I2C
SDA = GPIO 21
SCL = GPIO 22

AD8232
ECG OUTPUT = GPIO 34
LO+        = GPIO 32
LO-        = GPIO 33

WIFI
SSID     = YOUR_WIFI_NAME
PASSWORD = YOUR_WIFI_PASSWORD

HIS
http://YOUR_SERVER_IP:8000/api/v1/iot/vitals

DISPLAY FLOW

VITALX
   ↓
STARTING VITALX
   ↓
LOGO
   ↓
PARTICLE BURST
   ↓
HEARTBEAT
   ↓
NETWORK
   ↓
WIFI RESULT
   ↓
SYSTEM CHECK
   ↓
SYSTEM READY
   ↓
PLACE FINGER
   ↓
ACQUIRING
   ↓
LIVE VITALS

IMPORTANT

The ESP32 NEVER waits for the HIS server before showing
measurements.

=====================================================================
*/

#include <Arduino.h>
#include <Wire.h>
#include <WiFi.h>
#include <HTTPClient.h>

#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>

#include <MAX30105.h>
#include "heartRate.h"

#include <Adafruit_MPU6050.h>
#include <Adafruit_Sensor.h>

#include <math.h>


// =====================================================================
// DISPLAY
// =====================================================================

#define SCREEN_WIDTH 128
#define SCREEN_HEIGHT 64

#define OLED_ADDR 0x3C

#define I2C_SDA 21
#define I2C_SCL 22

Adafruit_SSD1306 display(
  SCREEN_WIDTH,
  SCREEN_HEIGHT,
  &Wire,
  -1
);


// =====================================================================
// MAX30102
// =====================================================================

MAX30105 max30102;

bool max30102OK = false;


// =====================================================================
// MPU6050
// =====================================================================

Adafruit_MPU6050 mpu;

bool mpuOK = false;


// =====================================================================
// AD8232 ECG
// =====================================================================

#define ECG_PIN      34
#define ECG_LO_PLUS  32
#define ECG_LO_MINUS 33

bool ecgLeadOK = false;

int ecgRaw = 0;


// =====================================================================
// WIFI
// =====================================================================

const char* WIFI_SSID = "YOUR_WIFI_NAME";
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";

bool wifiConnected = false;

unsigned long lastWiFiRetry = 0;


// =====================================================================
// HIS SERVER
// =====================================================================

const char* HIS_SERVER = "YOUR_SERVER_IP";

const uint16_t HIS_PORT = 8000;

const char* HIS_ENDPOINT =
  "/api/v1/iot/vitals";

const char* DEVICE_ID =
  "VITALX-ESP32-001";

const char* HOSPITAL_ID =
  "HOSPITAL-DEMO-001";

bool hisConnected = false;

unsigned long lastHISUpload = 0;


// =====================================================================
// SCREEN STATE
// =====================================================================

enum ScreenState
{
  SCREEN_BOOT,
  SCREEN_STARTING,
  SCREEN_LOGO,
  SCREEN_BURST,
  SCREEN_HEART,
  SCREEN_WIFI,
  SCREEN_WIFI_RESULT,
  SCREEN_SENSOR_CHECK,
  SCREEN_READY,
  SCREEN_FINGER,
  SCREEN_ACQUIRE,
  SCREEN_LIVE
};

ScreenState screenState = SCREEN_BOOT;

unsigned long stateStart = 0;


// =====================================================================
// VITAL VALUES
// =====================================================================

float heartRate = 0.0f;

float spo2 = 0.0f;

float rawSpO2 = 0.0f;

bool fingerDetected = false;

bool signalGood = false;

float signalStrength = 0.0f;


// =====================================================================
// MAX30102 RAW
// =====================================================================

uint32_t currentIR = 0;

uint32_t currentRED = 0;


// =====================================================================
// HEART RATE
// =====================================================================

unsigned long lastBeatTime = 0;

float currentBPM = 0.0f;

float bpmAverage = 0.0f;

#define BPM_HISTORY_SIZE 8

float bpmHistory[BPM_HISTORY_SIZE];

uint8_t bpmHistoryIndex = 0;


// =====================================================================
// SPO2 BUFFER
// =====================================================================

#define SPO2_BUFFER_SIZE 100

uint32_t irBuffer[SPO2_BUFFER_SIZE];

uint32_t redBuffer[SPO2_BUFFER_SIZE];

uint16_t bufferIndex = 0;

bool spo2BufferReady = false;

unsigned long lastSpO2Calculation = 0;


// =====================================================================
// MOTION
// =====================================================================

float accelerationG = 1.0f;

bool fallAlert = false;

unsigned long fallTime = 0;


// =====================================================================
// ECG
// =====================================================================

unsigned long lastECGRead = 0;


// =====================================================================
// ANIMATION
// =====================================================================

unsigned long lastFrame = 0;


// =====================================================================
// SET SCREEN
// =====================================================================

void setScreen(ScreenState newState)
{
  screenState = newState;

  stateStart = millis();

  display.clearDisplay();

  display.display();
}


// =====================================================================
// CENTER TEXT
// =====================================================================

void centerText(
  const String &text,
  int16_t y,
  uint8_t size
)
{
  display.setTextSize(size);
  display.setTextColor(SSD1306_WHITE);

  int16_t x1;
  int16_t y1;

  uint16_t w;
  uint16_t h;

  display.getTextBounds(
    text,
    0,
    y,
    &x1,
    &y1,
    &w,
    &h
  );

  int16_t x =
    (SCREEN_WIDTH - w) / 2;

  display.setCursor(x, y);

  display.print(text);
}


// =====================================================================
// HEART
// =====================================================================

void drawHeart(
  int x,
  int y,
  int size,
  bool filled
)
{
  if (size < 1)
    size = 1;

  if (filled)
  {
    display.fillCircle(
      x - 4 * size,
      y - 2 * size,
      4 * size,
      SSD1306_WHITE
    );

    display.fillCircle(
      x + 4 * size,
      y - 2 * size,
      4 * size,
      SSD1306_WHITE
    );

    display.fillTriangle(
      x - 8 * size,
      y,
      x + 8 * size,
      y,
      x,
      y + 10 * size,
      SSD1306_WHITE
    );
  }
  else
  {
    display.drawCircle(
      x - 4 * size,
      y - 2 * size,
      4 * size,
      SSD1306_WHITE
    );

    display.drawCircle(
      x + 4 * size,
      y - 2 * size,
      4 * size,
      SSD1306_WHITE
    );

    display.drawLine(
      x - 8 * size,
      y,
      x,
      y + 10 * size,
      SSD1306_WHITE
    );

    display.drawLine(
      x + 8 * size,
      y,
      x,
      y + 10 * size,
      SSD1306_WHITE
    );
  }
}


// =====================================================================
// CUSTOM ARC
//
// Adafruit_SSD1306 does not have drawArc().
// This implementation draws an arc using small line segments.
//
// IMPORTANT:
// We deliberately do NOT create a variable called DEG_TO_RAD
// because Arduino-ESP32 already defines DEG_TO_RAD as a macro.
// =====================================================================

void drawArcSSD1306(
  int16_t cx,
  int16_t cy,
  int16_t radius,
  int16_t startDeg,
  int16_t endDeg,
  uint16_t color
)
{
  if (radius <= 0)
    return;

  const float RAD_PER_DEG =
    0.017453292519943295f;

  const int step = 5;

  int16_t previousX =
    cx + (int16_t)roundf(
      cosf(startDeg * RAD_PER_DEG) * radius
    );

  int16_t previousY =
    cy + (int16_t)roundf(
      sinf(startDeg * RAD_PER_DEG) * radius
    );

  for (
    int deg = startDeg + step;
    deg <= endDeg;
    deg += step
  )
  {
    float angle =
      deg * RAD_PER_DEG;

    int16_t x =
      cx + (int16_t)roundf(
        cosf(angle) * radius
      );

    int16_t y =
      cy + (int16_t)roundf(
        sinf(angle) * radius
      );

    display.drawLine(
      previousX,
      previousY,
      x,
      y,
      color
    );

    previousX = x;
    previousY = y;
  }
}


// =====================================================================
// WIFI ICON
// =====================================================================

void drawWiFiIcon(
  int cx,
  int cy,
  uint8_t phase
)
{
  display.fillCircle(
    cx,
    cy,
    2,
    SSD1306_WHITE
  );

  if (phase >= 1)
  {
    drawArcSSD1306(
      cx,
      cy,
      11,
      225,
      315,
      SSD1306_WHITE
    );
  }

  if (phase >= 2)
  {
    drawArcSSD1306(
      cx,
      cy,
      19,
      225,
      315,
      SSD1306_WHITE
    );
  }

  if (phase >= 3)
  {
    drawArcSSD1306(
      cx,
      cy,
      27,
      225,
      315,
      SSD1306_WHITE
    );
  }
}


// =====================================================================
// CHECK MARK
// =====================================================================

void drawCheck(
  int x,
  int y
)
{
  display.drawLine(
    x - 7,
    y,
    x - 2,
    y + 5,
    SSD1306_WHITE
  );

  display.drawLine(
    x - 2,
    y + 5,
    x + 8,
    y - 7,
    SSD1306_WHITE
  );
}


// =====================================================================
// BOOT
// =====================================================================

void screenBoot()
{
  unsigned long t =
    millis() - stateStart;

  display.clearDisplay();

  // outer pulse
  int radius =
    10 + ((t / 80) % 14);

  display.drawCircle(
    64,
    26,
    radius,
    SSD1306_WHITE
  );

  int heartSize =
    ((t / 180) % 4 == 1)
      ? 2
      : 1;

  drawHeart(
    64,
    24,
    heartSize,
    true
  );

  centerText(
    "VITALX",
    43,
    2
  );

  display.display();

  if (t > 1800)
  {
    setScreen(SCREEN_STARTING);
  }
}


// =====================================================================
// STARTING VITALX
// =====================================================================

void screenStarting()
{
  unsigned long t =
    millis() - stateStart;

  display.clearDisplay();

  centerText(
    "STARTING",
    3,
    1
  );

  centerText(
    "VITALX",
    17,
    2
  );

  // Animated dots
  uint8_t dots =
    (t / 220) % 4;

  String loading = "";

  for (
    uint8_t i = 0;
    i < dots;
    i++
  )
  {
    loading += ".";
  }

  centerText(
    loading,
    43,
    2
  );

  // Progress
  int progress =
    constrain(
      (int)(t / 18),
      0,
      116
    );

  display.drawRoundRect(
    5,
    57,
    118,
    6,
    2,
    SSD1306_WHITE
  );

  if (progress > 0)
  {
    display.fillRoundRect(
      6,
      58,
      progress,
      4,
      1,
      SSD1306_WHITE
    );
  }

  display.display();

  if (t > 2400)
  {
    setScreen(SCREEN_LOGO);
  }
}


// =====================================================================
// LOGO
// =====================================================================

void screenLogo()
{
  unsigned long t =
    millis() - stateStart;

  display.clearDisplay();

  // Expanding logo ring
  int radius =
    constrain(
      (int)(t / 25),
      0,
      29
    );

  display.drawCircle(
    64,
    28,
    radius,
    SSD1306_WHITE
  );

  // second ring
  if (t > 500)
  {
    display.drawCircle(
      64,
      28,
      min(radius + 5, 32),
      SSD1306_WHITE
    );
  }

  int pulse =
    ((t / 160) % 4 == 1)
      ? 2
      : 1;

  drawHeart(
    64,
    26,
    pulse,
    true
  );

  centerText(
    "VITALX",
    48,
    1
  );

  display.display();

  if (t > 1800)
  {
    setScreen(SCREEN_BURST);
  }
}


// =====================================================================
// PARTICLE BURST
// =====================================================================

void screenBurst()
{
  unsigned long t =
    millis() - stateStart;

  display.clearDisplay();

  int radius =
    min(
      45,
      (int)(t / 10)
    );

  // central flash
  if (t < 400)
  {
    int flashRadius =
      4 + (t / 40);

    display.fillCircle(
      64,
      29,
      flashRadius,
      SSD1306_WHITE
    );
  }
  else
  {
    drawHeart(
      64,
      29,
      1,
      true
    );
  }

  // particle burst
  for (
    int i = 0;
    i < 40;
    i++
  )
  {
    float angle =
      TWO_PI *
      i /
      40.0f;

    int distance =
      radius +
      ((i * 11) % 12);

    int x =
      64 +
      (int)(cosf(angle) * distance);

    int y =
      29 +
      (int)(sinf(angle) * distance);

    if (
      x >= 0 &&
      x < SCREEN_WIDTH &&
      y >= 0 &&
      y < SCREEN_HEIGHT
    )
    {
      int particleSize =
        ((i + t / 100) % 5 == 0)
          ? 2
          : 1;

      display.fillCircle(
        x,
        y,
        particleSize,
        SSD1306_WHITE
      );
    }
  }

  display.display();

  if (t > 1600)
  {
    setScreen(SCREEN_HEART);
  }
}


// =====================================================================
// HEARTBEAT BOOT
// =====================================================================

void screenHeart()
{
  unsigned long t =
    millis() - stateStart;

  display.clearDisplay();

  uint8_t phase =
    (t / 120) % 6;

  int size = 1;

  if (
    phase == 1 ||
    phase == 2
  )
  {
    size = 2;
  }

  drawHeart(
    64,
    27,
    size,
    true
  );

  // pulse rings
  if (phase >= 2)
  {
    display.drawCircle(
      64,
      27,
      16 + phase * 2,
      SSD1306_WHITE
    );
  }

  centerText(
    "VITALX",
    48,
    1
  );

  display.display();

  if (t > 2200)
  {
    setScreen(SCREEN_WIFI);
  }
}


// =====================================================================
// START WIFI
// =====================================================================

void startWiFi()
{
  WiFi.mode(WIFI_STA);

  WiFi.setAutoReconnect(true);

  WiFi.persistent(false);

  WiFi.begin(
    WIFI_SSID,
    WIFI_PASSWORD
  );

  lastWiFiRetry =
    millis();
}


// =====================================================================
// WIFI SCREEN
// =====================================================================

void screenWiFi()
{
  unsigned long t =
    millis() - stateStart;

  display.clearDisplay();

  centerText(
    "NETWORK",
    1,
    1
  );

  centerText(
    "CONNECTING",
    13,
    1
  );

  uint8_t phase =
    (t / 260) % 4;

  drawWiFiIcon(
    64,
    45,
    phase
  );

  // animated scanning dots
  for (
    int i = 0;
    i < 8;
    i++
  )
  {
    int x =
      18 + i * 13;

    int y =
      60;

    if (
      ((t / 100) + i) % 8 == 0
    )
    {
      display.fillCircle(
        x,
        y,
        2,
        SSD1306_WHITE
      );
    }
    else
    {
      display.drawPixel(
        x,
        y,
        SSD1306_WHITE
      );
    }
  }

  display.display();

  // connected
  if (
    WiFi.status() ==
    WL_CONNECTED
  )
  {
    wifiConnected = true;

    setScreen(
      SCREEN_WIFI_RESULT
    );

    return;
  }

  // Never remain stuck here
  if (t > 7000)
  {
    wifiConnected = false;

    setScreen(
      SCREEN_WIFI_RESULT
    );
  }
}


// =====================================================================
// WIFI RESULT
// =====================================================================

void screenWiFiResult()
{
  unsigned long t =
    millis() - stateStart;

  display.clearDisplay();

  if (wifiConnected)
  {
    centerText(
      "WIFI",
      2,
      1
    );

    centerText(
      "CONNECTED",
      15,
      2
    );

    drawCheck(
      64,
      48
    );

    display.setTextSize(1);

    String ip =
      WiFi.localIP().toString();

    centerText(
      ip,
      56,
      1
    );
  }
  else
  {
    centerText(
      "WIFI",
      7,
      1
    );

    centerText(
      "OFFLINE MODE",
      23,
      1
    );

    centerText(
      "CONTINUING",
      39,
      1
    );

    // X
    display.drawLine(
      59,
      53,
      69,
      43,
      SSD1306_WHITE
    );

    display.drawLine(
      69,
      53,
      59,
      43,
      SSD1306_WHITE
    );
  }

  display.display();

  if (t > 1400)
  {
    setScreen(
      SCREEN_SENSOR_CHECK
    );
  }
}


// =====================================================================
// SENSOR INITIALIZATION
// =====================================================================

void initializeSensors()
{
  // ---------------------------------------------------------------
  // MAX30102
  // ---------------------------------------------------------------

  max30102OK =
    max30102.begin(
      Wire,
      I2C_SPEED_FAST
    );

  if (max30102OK)
  {
    /*
      brightness
      sampleAverage
      ledMode
      sampleRate
      pulseWidth
      adcRange
    */

    max30102.setup(
      60,
      4,
      2,
      100,
      411,
      4096
    );

    max30102.setPulseAmplitudeRed(
      0x24
    );

    max30102.setPulseAmplitudeIR(
      0x24
    );

    max30102.setPulseAmplitudeGreen(
      0
    );
  }


  // ---------------------------------------------------------------
  // MPU6050
  // ---------------------------------------------------------------

  mpuOK =
    mpu.begin(
      0x68,
      &Wire
    );

  if (mpuOK)
  {
    mpu.setAccelerometerRange(
      MPU6050_RANGE_4_G
    );

    mpu.setGyroRange(
      MPU6050_RANGE_500_DEG
    );

    mpu.setFilterBandwidth(
      MPU6050_BAND_21_HZ
    );
  }
}


// =====================================================================
// SENSOR CHECK SCREEN
// =====================================================================

void screenSensorCheck()
{
  unsigned long t =
    millis() - stateStart;

  display.clearDisplay();

  centerText(
    "SYSTEM CHECK",
    1,
    1
  );

  // MAX30102
  display.setCursor(5, 17);

  display.print("MAX30102");

  display.setCursor(95, 17);

  display.print(
    max30102OK
      ? "OK"
      : "ERR"
  );

  // MPU
  display.setCursor(5, 29);

  display.print("MPU6050");

  display.setCursor(95, 29);

  display.print(
    mpuOK
      ? "OK"
      : "ERR"
  );

  // ECG
  display.setCursor(5, 41);

  display.print("ECG");

  display.setCursor(95, 41);

  display.print(
    "READY"
  );

  // animated scan
  int x =
    5 +
    ((t / 7) % 118);

  display.drawLine(
    x,
    52,
    x,
    63,
    SSD1306_WHITE
  );

  display.display();

  if (t > 2600)
  {
    setScreen(
      SCREEN_READY
    );
  }
}


// =====================================================================
// READY
// =====================================================================

void screenReady()
{
  unsigned long t =
    millis() - stateStart;

  display.clearDisplay();

  uint8_t phase =
    (t / 180) % 5;

  int size =
    (phase == 1 || phase == 2)
      ? 2
      : 1;

  drawHeart(
    64,
    24,
    size,
    true
  );

  centerText(
    "SYSTEM READY",
    40,
    1
  );

  centerText(
    "STARTING VITALS",
    52,
    1
  );

  display.display();

  if (t > 2200)
  {
    setScreen(
      SCREEN_FINGER
    );
  }
}


// =====================================================================
// SIGNAL QUALITY
// =====================================================================

void calculateSignalQuality()
{
  /*
    Threshold can vary between MAX30102 modules.

    This is deliberately a prototype threshold.
  */

  if (currentIR < 25000)
  {
    signalStrength = 0;

    signalGood = false;

    return;
  }

  if (currentIR >= 180000)
  {
    signalStrength = 100;
  }
  else
  {
    signalStrength =
      10.0f +
      (
        (float)(currentIR - 25000) /
        (180000.0f - 25000.0f)
      ) *
      90.0f;
  }

  signalStrength =
    constrain(
      signalStrength,
      0.0f,
      100.0f
    );

  signalGood =
    signalStrength >= 35.0f;
}


// =====================================================================
// RESET MEASUREMENT
// =====================================================================

void resetMeasurement()
{
  heartRate = 0;

  spo2 = 0;

  rawSpO2 = 0;

  currentBPM = 0;

  bpmAverage = 0;

  lastBeatTime = 0;

  bufferIndex = 0;

  spo2BufferReady = false;

  lastSpO2Calculation = 0;

  for (
    int i = 0;
    i < BPM_HISTORY_SIZE;
    i++
  )
  {
    bpmHistory[i] = 0;
  }

  for (
    int i = 0;
    i < SPO2_BUFFER_SIZE;
    i++
  )
  {
    irBuffer[i] = 0;

    redBuffer[i] = 0;
  }
}


// =====================================================================
// FINGER SCREEN
// =====================================================================

void screenFinger()
{
  unsigned long t =
    millis() - stateStart;

  display.clearDisplay();

  centerText(
    "PLACE FINGER",
    1,
    1
  );

  centerText(
    "ON SENSOR",
    12,
    1
  );

  // expanding target
  int radius =
    10 +
    ((t / 100) % 12);

  display.drawCircle(
    64,
    37,
    radius,
    SSD1306_WHITE
  );

  display.drawCircle(
    64,
    37,
    5,
    SSD1306_WHITE
  );

  // finger symbol
  display.drawRoundRect(
    59,
    28,
    10,
    18,
    5,
    SSD1306_WHITE
  );

  // animated arrows
  int offset =
    (t / 100) % 7;

  display.drawLine(
    36,
    31 + offset,
    25,
    36 + offset,
    SSD1306_WHITE
  );

  display.drawLine(
    92,
    31 + offset,
    103,
    36 + offset,
    SSD1306_WHITE
  );

  display.setCursor(
    40,
    56
  );

  display.print(
    "SCANNING"
  );

  display.display();

  if (t > 1800)
  {
    resetMeasurement();

    setScreen(
      SCREEN_ACQUIRE
    );
  }
}


// =====================================================================
// SPO2 CALCULATION
// =====================================================================

float calculateRollingSpO2()
{
  if (!spo2BufferReady)
  {
    return 0;
  }

  double irDC = 0;

  double redDC = 0;

  for (
    int i = 0;
    i < SPO2_BUFFER_SIZE;
    i++
  )
  {
    irDC += irBuffer[i];

    redDC += redBuffer[i];
  }

  irDC /=
    SPO2_BUFFER_SIZE;

  redDC /=
    SPO2_BUFFER_SIZE;

  if (
    irDC <= 0 ||
    redDC <= 0
  )
  {
    return 0;
  }

  double irAC2 = 0;

  double redAC2 = 0;

  for (
    int i = 0;
    i < SPO2_BUFFER_SIZE;
    i++
  )
  {
    double ir =
      irBuffer[i] - irDC;

    double red =
      redBuffer[i] - redDC;

    irAC2 +=
      ir * ir;

    redAC2 +=
      red * red;
  }

  double irAC =
    sqrt(
      irAC2 /
      SPO2_BUFFER_SIZE
    );

  double redAC =
    sqrt(
      redAC2 /
      SPO2_BUFFER_SIZE
    );

  if (
    irAC <= 0 ||
    redAC <= 0
  )
  {
    return 0;
  }

  double ratio =
    (redAC / redDC) /
    (irAC / irDC);

  /*
    Common empirical approximation.

    This is NOT a clinical calibration.
  */

  float calculated =
    -45.060f *
    ratio *
    ratio
    +
    30.354f *
    ratio
    +
    94.845f;

  calculated =
    constrain(
      calculated,
      70.0f,
      100.0f
    );

  return calculated;
}


// =====================================================================
// MAX30102 READING
// =====================================================================

void readMAX30102()
{
  if (!max30102OK)
  {
    return;
  }

  max30102.check();

  while (
    max30102.available()
  )
  {
    currentRED =
      max30102.getRed();

    currentIR =
      max30102.getIR();

    max30102.nextSample();


    // ---------------------------------------------------------------
    // FINGER DETECTION
    // ---------------------------------------------------------------

    if (currentIR < 25000)
    {
      fingerDetected = false;

      signalGood = false;

      signalStrength = 0;

      heartRate = 0;

      spo2 = 0;

      rawSpO2 = 0;

      currentBPM = 0;

      bpmAverage = 0;

      bufferIndex = 0;

      spo2BufferReady = false;

      lastBeatTime = 0;

      continue;
    }


    fingerDetected = true;

    calculateSignalQuality();


    // ---------------------------------------------------------------
    // SPO2 BUFFER
    // ---------------------------------------------------------------

    if (signalGood)
    {
      irBuffer[bufferIndex] =
        currentIR;

      redBuffer[bufferIndex] =
        currentRED;

      bufferIndex++;

      if (
        bufferIndex >=
        SPO2_BUFFER_SIZE
      )
      {
        bufferIndex = 0;

        spo2BufferReady = true;
      }
    }


    // ---------------------------------------------------------------
    // HEART RATE
    // ---------------------------------------------------------------

    if (
      checkForBeat(
        currentIR
      )
    )
    {
      unsigned long now =
        millis();

      if (lastBeatTime > 0)
      {
        unsigned long delta =
          now -
          lastBeatTime;

        if (
          delta > 280 &&
          delta < 1500
        )
        {
          float bpm =
            60000.0f /
            delta;

          if (
            bpm >= 40 &&
            bpm <= 200
          )
          {
            bpmHistory[
              bpmHistoryIndex
            ] = bpm;

            bpmHistoryIndex++;

            if (
              bpmHistoryIndex >=
              BPM_HISTORY_SIZE
            )
            {
              bpmHistoryIndex = 0;
            }


            float total = 0;

            int count = 0;

            for (
              int i = 0;
              i < BPM_HISTORY_SIZE;
              i++
            )
            {
              if (
                bpmHistory[i] > 0
              )
              {
                total +=
                  bpmHistory[i];

                count++;
              }
            }

            if (count > 0)
            {
              bpmAverage =
                total /
                count;
            }

            currentBPM =
              bpm;

            if (heartRate <= 0)
            {
              heartRate =
                bpmAverage;
            }
            else
            {
              heartRate =
                heartRate * 0.75f +
                bpmAverage * 0.25f;
            }
          }
        }
      }

      lastBeatTime =
        now;
    }


    // ---------------------------------------------------------------
    // LIVE SPO2
    // ---------------------------------------------------------------

    if (
      spo2BufferReady &&
      signalGood &&
      millis() -
      lastSpO2Calculation >
      400
    )
    {
      lastSpO2Calculation =
        millis();

      rawSpO2 =
        calculateRollingSpO2();

      if (
        rawSpO2 >= 70 &&
        rawSpO2 <= 100
      )
      {
        if (spo2 <= 0)
        {
          spo2 =
            rawSpO2;
        }
        else
        {
          /*
            Faster smoothing than the previous version.

            55% previous value
            45% new value
          */

          spo2 =
            spo2 * 0.55f +
            rawSpO2 * 0.45f;
        }
      }
    }
  }
}


// =====================================================================
// ACQUISITION SCREEN
// =====================================================================

void screenAcquire()
{
  unsigned long t =
    millis() - stateStart;

  display.clearDisplay();

  // ---------------------------------------------------------------
  // HEADER
  // ---------------------------------------------------------------

  display.setTextSize(1);

  display.setCursor(
    3,
    1
  );

  display.print(
    "VITALX"
  );

  display.setCursor(
    78,
    1
  );

  display.print(
    "ACQUIRING"
  );

  display.drawLine(
    0,
    10,
    127,
    10,
    SSD1306_WHITE
  );


  // ---------------------------------------------------------------
  // LARGE HEART
  // ---------------------------------------------------------------

  int heartSize = 1;

  if (
    millis() -
    lastBeatTime <
    180
  )
  {
    heartSize = 2;
  }

  drawHeart(
    64,
    25,
    heartSize,
    true
  );


  // ---------------------------------------------------------------
  // RADAR RINGS
  // ---------------------------------------------------------------

  int ring =
    9 +
    ((millis() / 70) % 22);

  display.drawCircle(
    64,
    25,
    ring,
    SSD1306_WHITE
  );


  // ---------------------------------------------------------------
  // ACQUISITION TEXT
  // ---------------------------------------------------------------

  if (!fingerDetected)
  {
    centerText(
      "PLACE FINGER",
      43,
      1
    );
  }
  else if (!signalGood)
  {
    centerText(
      "ADJUST FINGER",
      43,
      1
    );
  }
  else if (!spo2BufferReady)
  {
    centerText(
      "READING SpO2",
      43,
      1
    );
  }
  else
  {
    centerText(
      "CALCULATING",
      43,
      1
    );
  }


  // ---------------------------------------------------------------
  // PROGRESS
  // ---------------------------------------------------------------

  int progress =
    map(
      constrain(
        (int)t,
        0,
        7000
      ),
      0,
      7000,
      0,
      114
    );

  display.drawRoundRect(
    7,
    57,
    114,
    5,
    2,
    SSD1306_WHITE
  );

  if (progress > 0)
  {
    display.fillRoundRect(
      8,
      58,
      progress,
      3,
      1,
      SSD1306_WHITE
    );
  }

  display.display();

  /*
    Do NOT force the user to wait for a fixed six seconds
    if a valid signal has already been obtained.

    However, allow the buffer enough time to fill.
  */

  if (
    spo2BufferReady &&
    heartRate >= 40 &&
    spo2 >= 70
  )
  {
    if (t > 2500)
    {
      setScreen(
        SCREEN_LIVE
      );
    }
  }

  // fallback
  if (t > 9000)
  {
    setScreen(
      SCREEN_LIVE
    );
  }
}


// =====================================================================
// LIVE VITALS
// =====================================================================

void screenLive()
{
  display.clearDisplay();

  // ---------------------------------------------------------------
  // TOP BAR
  // ---------------------------------------------------------------

  display.setTextSize(1);

  display.setCursor(
    3,
    1
  );

  display.print(
    "VITALX"
  );

  display.setCursor(
    91,
    1
  );

  display.print(
    wifiConnected
      ? "ONLINE"
      : "LOCAL"
  );

  display.drawLine(
    0,
    10,
    127,
    10,
    SSD1306_WHITE
  );


  // ---------------------------------------------------------------
  // HEART RATE
  // ---------------------------------------------------------------

  display.setCursor(
    3,
    14
  );

  display.print(
    "HEART RATE"
  );

  display.setTextSize(2);

  display.setCursor(
    3,
    25
  );

  if (
    fingerDetected &&
    signalGood &&
    heartRate >= 40 &&
    heartRate <= 200
  )
  {
    display.print(
      (int)roundf(
        heartRate
      )
    );
  }
  else
  {
    display.print(
      "--"
    );
  }

  display.setTextSize(1);

  display.print(
    " BPM"
  );


  // ---------------------------------------------------------------
  // SPO2
  // ---------------------------------------------------------------

  display.setCursor(
    72,
    14
  );

  display.print(
    "SpO2"
  );

  display.setTextSize(2);

  display.setCursor(
    72,
    25
  );

  if (
    fingerDetected &&
    signalGood &&
    spo2 >= 70 &&
    spo2 <= 100
  )
  {
    display.print(
      (int)roundf(
        spo2
      )
    );

    display.setTextSize(1);

    display.print(
      "%"
    );
  }
  else
  {
    display.print(
      "--"
    );
  }


  // ---------------------------------------------------------------
  // HEARTBEAT INDICATOR
  // ---------------------------------------------------------------

  if (
    millis() -
    lastBeatTime <
    180
  )
  {
    drawHeart(
      62,
      47,
      1,
      true
    );
  }
  else
  {
    drawHeart(
      62,
      47,
      1,
      false
    );
  }


  // ---------------------------------------------------------------
  // SIGNAL BARS
  // ---------------------------------------------------------------

  int bars =
    map(
      constrain(
        (int)signalStrength,
        0,
        100
      ),
      0,
      100,
      0,
      5
    );

  display.setCursor(
    78,
    43
  );

  if (!fingerDetected)
  {
    display.print(
      "FINGER"
    );
  }
  else if (!signalGood)
  {
    display.print(
      "ADJUST"
    );
  }
  else
  {
    display.print(
      "LIVE"
    );
  }

  for (
    int i = 0;
    i < 5;
    i++
  )
  {
    int h =
      3 +
      i * 2;

    if (i < bars)
    {
      display.fillRect(
        4 + i * 5,
        61 - h,
        3,
        h,
        SSD1306_WHITE
      );
    }
    else
    {
      display.drawRect(
        4 + i * 5,
        61 - h,
        3,
        h,
        SSD1306_WHITE
      );
    }
  }


  // ---------------------------------------------------------------
  // FALL ALERT
  // ---------------------------------------------------------------

  if (fallAlert)
  {
    display.fillRect(
      0,
      55,
      128,
      9,
      SSD1306_WHITE
    );

    display.setTextColor(
      SSD1306_BLACK
    );

    display.setCursor(
      38,
      56
    );

    display.print(
      "FALL ALERT"
    );

    display.setTextColor(
      SSD1306_WHITE
    );
  }

  display.display();
}


// =====================================================================
// ECG READING
//
// ECG waveform is deliberately NOT drawn on OLED.
// This prevents interference with HR and SpO2.
// =====================================================================

void readECG()
{
  if (
    millis() -
    lastECGRead <
    10
  )
  {
    return;
  }

  lastECGRead =
    millis();

  bool loPlus =
    digitalRead(
      ECG_LO_PLUS
    );

  bool loMinus =
    digitalRead(
      ECG_LO_MINUS
    );

  ecgLeadOK =
    !(loPlus || loMinus);

  ecgRaw =
    analogRead(
      ECG_PIN
    );
}


// =====================================================================
// MPU6050
// =====================================================================

void readMotion()
{
  if (!mpuOK)
  {
    return;
  }

  static unsigned long lastMotion =
    0;

  if (
    millis() -
    lastMotion <
    200
  )
  {
    return;
  }

  lastMotion =
    millis();

  sensors_event_t accel;
  sensors_event_t gyro;
  sensors_event_t temp;

  mpu.getEvent(
    &accel,
    &gyro,
    &temp
  );

  accelerationG =
    sqrtf(
      accel.acceleration.x *
      accel.acceleration.x
      +
      accel.acceleration.y *
      accel.acceleration.y
      +
      accel.acceleration.z *
      accel.acceleration.z
    ) / 9.81f;


  if (
    accelerationG > 2.5f
  )
  {
    if (
      millis() -
      fallTime >
      5000
    )
    {
      fallAlert = true;

      fallTime =
        millis();
    }
  }


  if (
    fallAlert &&
    millis() -
    fallTime >
    10000
  )
  {
    fallAlert = false;
  }
}


// =====================================================================
// WIFI MAINTENANCE
// =====================================================================

void maintainWiFi()
{
  if (
    WiFi.status() ==
    WL_CONNECTED
  )
  {
    wifiConnected = true;

    return;
  }

  wifiConnected = false;

  /*
    Retry every 15 seconds.

    This does not stop measurement.
  */

  if (
    millis() -
    lastWiFiRetry >
    15000
  )
  {
    lastWiFiRetry =
      millis();

    WiFi.disconnect(false);

    WiFi.begin(
      WIFI_SSID,
      WIFI_PASSWORD
    );
  }
}


// =====================================================================
// HIS UPLOAD
// =====================================================================

void uploadToHIS()
{
  if (!wifiConnected)
  {
    hisConnected = false;

    return;
  }

  /*
    Upload every 8 seconds.

    Measurement never depends on this.
  */

  if (
    millis() -
    lastHISUpload <
    8000
  )
  {
    return;
  }

  lastHISUpload =
    millis();


  String url =
    "http://" +
    String(HIS_SERVER) +
    ":" +
    String(HIS_PORT) +
    String(HIS_ENDPOINT);


  HTTPClient http;

  /*
    Very short timeout.

    If the HIS server is unavailable,
    the ESP32 continues measuring.
  */

  http.setConnectTimeout(
    250
  );

  http.setTimeout(
    500
  );


  if (
    !http.begin(url)
  )
  {
    hisConnected = false;

    return;
  }


  http.addHeader(
    "Content-Type",
    "application/json"
  );


  String payload = "{";

  payload +=
    "\"device_id\":\"" +
    String(DEVICE_ID) +
    "\",";

  payload +=
    "\"hospital_id\":\"" +
    String(HOSPITAL_ID) +
    "\",";

  payload +=
    "\"heart_rate\":" +
    String(
      heartRate,
      1
    ) +
    ",";

  payload +=
    "\"spo2\":" +
    String(
      spo2,
      1
    ) +
    ",";

  payload +=
    "\"signal_strength\":" +
    String(
      signalStrength,
      1
    ) +
    ",";

  payload +=
    "\"finger_detected\":" +
    String(
      fingerDetected
        ? "true"
        : "false"
    ) +
    ",";

  payload +=
    "\"ecg\":" +
    String(
      ecgRaw
    ) +
    ",";

  payload +=
    "\"ecg_lead_ok\":" +
    String(
      ecgLeadOK
        ? "true"
        : "false"
    ) +
    ",";

  payload +=
    "\"fall_alert\":" +
    String(
      fallAlert
        ? "true"
        : "false"
    );

  payload += "}";


  int response =
    http.POST(
      payload
    );


  hisConnected =
    (
      response >= 200 &&
      response < 300
    );


  http.end();
}


// =====================================================================
// SERIAL DIAGNOSTICS
// =====================================================================

void serialDiagnostics()
{
  static unsigned long lastPrint =
    0;

  if (
    millis() -
    lastPrint <
    2000
  )
  {
    return;
  }

  lastPrint =
    millis();

  Serial.println();
  Serial.println(
    "================ VITALX ================"
  );

  Serial.print(
    "MAX30102: "
  );

  Serial.println(
    max30102OK
      ? "OK"
      : "ERROR"
  );

  Serial.print(
    "MPU6050: "
  );

  Serial.println(
    mpuOK
      ? "OK"
      : "ERROR"
  );

  Serial.print(
    "IR: "
  );

  Serial.println(
    currentIR
  );

  Serial.print(
    "RED: "
  );

  Serial.println(
    currentRED
  );

  Serial.print(
    "Finger: "
  );

  Serial.println(
    fingerDetected
      ? "YES"
      : "NO"
  );

  Serial.print(
    "Signal: "
  );

  Serial.print(
    signalStrength,
    1
  );

  Serial.println(
    "%"
  );

  Serial.print(
    "Heart Rate: "
  );

  Serial.print(
    heartRate,
    1
  );

  Serial.println(
    " BPM"
  );

  Serial.print(
    "Raw SpO2: "
  );

  Serial.println(
    rawSpO2,
    1
  );

  Serial.print(
    "SpO2: "
  );

  Serial.print(
    spo2,
    1
  );

  Serial.println(
    "%"
  );

  Serial.print(
    "WiFi: "
  );

  Serial.println(
    wifiConnected
      ? "CONNECTED"
      : "OFFLINE"
  );

  if (wifiConnected)
  {
    Serial.print(
      "IP: "
    );

    Serial.println(
      WiFi.localIP()
    );
  }

  Serial.print(
    "HIS: "
  );

  Serial.println(
    hisConnected
      ? "OK"
      : "NO RESPONSE"
  );

  Serial.println(
    "========================================="
  );
}


// =====================================================================
// SETUP
// =====================================================================

void setup()
{
  Serial.begin(
    115200
  );

  delay(300);


  // ---------------------------------------------------------------
  // I2C
  // ---------------------------------------------------------------

  Wire.begin(
    I2C_SDA,
    I2C_SCL
  );

  Wire.setClock(
    400000
  );


  // ---------------------------------------------------------------
  // OLED
  // ---------------------------------------------------------------

  if (
    !display.begin(
      SSD1306_SWITCHCAPVCC,
      OLED_ADDR
    )
  )
  {
    Serial.println(
      "SSD1306 FAILED"
    );

    while (true)
    {
      delay(1000);
    }
  }


  display.clearDisplay();

  display.setTextColor(
    SSD1306_WHITE
  );

  display.setTextWrap(false);

  display.display();


  // ---------------------------------------------------------------
  // ECG
  // ---------------------------------------------------------------

  pinMode(
    ECG_LO_PLUS,
    INPUT
  );

  pinMode(
    ECG_LO_MINUS,
    INPUT
  );

  analogReadResolution(
    12
  );


  // ---------------------------------------------------------------
  // SENSORS
  // ---------------------------------------------------------------

  initializeSensors();


  // ---------------------------------------------------------------
  // WIFI
  // ---------------------------------------------------------------

  startWiFi();


  // ---------------------------------------------------------------
  // START SCREEN
  // ---------------------------------------------------------------

  setScreen(
    SCREEN_BOOT
  );


  Serial.println();
  Serial.println(
    "======================================"
  );

  Serial.println(
    "             VITALX"
  );

  Serial.println(
    "        ESP32 VITAL MONITOR"
  );

  Serial.println(
    "======================================"
  );

  Serial.print(
    "MAX30102: "
  );

  Serial.println(
    max30102OK
      ? "OK"
      : "NOT FOUND"
  );

  Serial.print(
    "MPU6050: "
  );

  Serial.println(
    mpuOK
      ? "OK"
      : "NOT FOUND"
  );

  Serial.println(
    "Display: SSD1306 128x64"
  );

  Serial.println(
    "ECG: GPIO34"
  );

  Serial.println(
    "WiFi startup initiated"
  );

  Serial.println(
    "Measurement system ready"
  );
}


// =====================================================================
// LOOP
// =====================================================================

void loop()
{
  /*
    IMPORTANT:

    Sensor acquisition is independent from:
      - WiFi
      - HIS
      - animations
      - display

    Therefore the ESP32 will continue measuring even if
    YOUR_SERVER_IP:8000 is unreachable.
  */

  readMAX30102();

  readECG();

  readMotion();

  maintainWiFi();


  // ---------------------------------------------------------------
  // SCREEN STATE MACHINE
  // ---------------------------------------------------------------

  switch (screenState)
  {
    case SCREEN_BOOT:

      screenBoot();

      break;


    case SCREEN_STARTING:

      screenStarting();

      break;


    case SCREEN_LOGO:

      screenLogo();

      break;


    case SCREEN_BURST:

      screenBurst();

      break;


    case SCREEN_HEART:

      screenHeart();

      break;


    case SCREEN_WIFI:

      screenWiFi();

      break;


    case SCREEN_WIFI_RESULT:

      screenWiFiResult();

      break;


    case SCREEN_SENSOR_CHECK:

      screenSensorCheck();

      break;


    case SCREEN_READY:

      screenReady();

      break;


    case SCREEN_FINGER:

      screenFinger();

      break;


    case SCREEN_ACQUIRE:

      screenAcquire();

      break;


    case SCREEN_LIVE:

      screenLive();

      break;
  }


  // ---------------------------------------------------------------
  // HIS
  // ---------------------------------------------------------------

  if (
    screenState ==
    SCREEN_LIVE
  )
  {
    uploadToHIS();
  }


  // ---------------------------------------------------------------
  // DEBUG
  // ---------------------------------------------------------------

  serialDiagnostics();


  /*
    Tiny cooperative delay.

    Keeps ESP32 WiFi/IP tasks healthy.
  */

  delay(2);
}