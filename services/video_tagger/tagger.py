# API_KEY = "XXXXXXXXXXXXXXX" # Se inyecta dinámicamente
#BASE_DIR = "/media/hdd2/Camara/Recordings"
import os
import time
import json
from datetime import datetime, timedelta
from google import genai
from google.genai import types

# --- CONFIGURACIÓN ---
# ¡IMPORTANTE! Pon aquí tu clave que empieza con AQ.
API_KEY = "XXXXXXXXXXXXXXX" 
BASE_DIR = "/media/hdd2/Camara/Recordings"
MIN_DATE = datetime(2026, 9, 10).date()
CHECK_INTERVAL_SECONDS = 300  # 5 minutos de espera entre revisiones de carpetas

# Sin timeout, una respuesta que nunca llega deja el proceso bloqueado en la
# lectura del socket para siempre: el servicio sigue "active" pero no etiqueta
# nada y no loguea un solo error. Paso el 2026-09-28, colgado 1h43m contra
# 172.217.112.4:443 con la conexion ESTABLECIDA.
HTTP_TIMEOUT_MS = 120_000          # corte por request
MAX_ESPERA_PROCESO = 300           # tope para que Google procese el archivo subido

# Inicializar el cliente de Gemini (Nuevo SDK)
client = genai.Client(
    api_key=API_KEY,
    http_options=types.HttpOptions(
        timeout=HTTP_TIMEOUT_MS,
        # Los 503 "high demand" son frecuentes e intermitentes (hubo 94 en un
        # solo dia). Con backoff se absorben solos en vez de dejar huecos.
        retry_options=types.HttpRetryOptions(
            attempts=4,
            initial_delay=2,
            max_delay=60,
            exp_base=2,
            http_status_codes=[429, 500, 502, 503, 504],
        ),
    ),
)

def procesar_video(video_path, json_path):
    print(f"Procesando nuevo video: {video_path}")
    uploaded_file = None
    try:
        # Subir el video a la API
        uploaded_file = client.files.upload(file=video_path)
        
        # Esperar a que los servidores de Google procesen el video.
        # Con tope: si el archivo se queda en PROCESSING, este bucle no tenia
        # salida y bloqueaba el servicio entero de forma indefinida.
        esperado = 0
        while "PROCESSING" in str(uploaded_file.state):
            if esperado >= MAX_ESPERA_PROCESO:
                print(f"\nGoogle no termino de procesar {video_path} en {MAX_ESPERA_PROCESO}s, lo dejo para el proximo ciclo.")
                return
            print(".", end="", flush=True)
            time.sleep(10)
            esperado += 10
            uploaded_file = client.files.get(name=uploaded_file.name)

        if "FAILED" in str(uploaded_file.state):
            print("\nError al procesar el archivo en los servidores de Google.")
            return

        print("\nAnalizando contenido...")
        prompt = """
        Analiza este video de seguridad. Devuelve estrictamente un JSON válido con esta estructura:
        {
          "evento_principal": "palabra_clave",
          "descripcion": "breve resumen de lo que sucede",
          "hay_personas": true,
          "hay_animales": true,
          "hay_bebes": true,
          "movimiento_vegetacion": true,
          "vision_nocturna": true
        }
        REGLAS PARA EL EVENTO PRINCIPAL:
        - Debe ser una sola palabra (ej. Persona, Animal, Auto, Vegetacion, Vacio).
        - Si el único movimiento en el video es de plantas, árboles, hojas o césped moviéndose por el viento, el 'evento_principal' DEBE ser 'Vegetacion'.
        - Si hay una persona o animal, prioriza etiquetar a la Persona o Animal como evento principal, incluso si también hay viento.
        REGLA PARA BEBES:
        - 'hay_bebes' debe ser true solo si aparece un bebe o un nino muy pequeno
          (aproximadamente menor de 3 anos): en brazos, en cochecito o carrito, gateando,
          o dando sus primeros pasos.
        - Debe ser false para ninos que ya caminan y corren con soltura, adolescentes o
          adultos. Ante la duda, false.
        - Un bebe cuenta ademas como persona, asi que 'hay_personas' tambien debe ser true.
        REGLA PARA VISION NOCTURNA:
        - 'vision_nocturna' debe ser true si la camara esta en modo infrarrojo/nocturno,
          es decir si la imagen se ve en blanco y negro o escala de grises, o si la escena
          es claramente de noche (oscuridad, iluminacion artificial puntual).
        - Debe ser false si la imagen tiene colores naturales de luz diurna.
        """
        # Usamos el modelo Flash-Lite (Límite de 500 diarios en nivel gratuito)
        response = client.models.generate_content(
            model='gemini-3.5-flash-lite',
            contents=[uploaded_file, prompt],
            config=types.GenerateContentConfig(
                response_mime_type="application/json"
            )
        )
        
        metadata = json.loads(response.text)

        # A veces el modelo devuelve [{...}] en vez de {...}. Sin normalizar, el JSON
        # queda como lista y la UI no encuentra ninguna clave: el evento aparece como
        # "Otros" y nunca puede marcarse sospechoso. Habia 6 casos asi al 2026-09-17.
        if isinstance(metadata, list):
            metadata = metadata[0] if metadata and isinstance(metadata[0], dict) else {}
        if not isinstance(metadata, dict):
            print(f"Respuesta inesperada para {video_path}, se descarta: {type(metadata).__name__}")
            return

        # Guardar el JSON junto al video
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(metadata, f, ensure_ascii=False, indent=4)
            
        print(f"Etiquetado exitoso: {metadata.get('evento_principal', 'Desconocido')}")

    except Exception as e:
        error_msg = str(e)
        print(f"Error procesando {video_path}: {error_msg}")
        
        # Manejo de error 429: Cuota diaria excedida
        if "429" in error_msg and "quota" in error_msg.lower():
            ahora = datetime.now()
            
            # Google resetea la cuota a la medianoche del Pacífico (04:00 AM en Argentina)
            # Calculamos para despertar a las 04:05 AM por seguridad
            if ahora.hour >= 4:
                proximo_reinicio = (ahora + timedelta(days=1)).replace(hour=4, minute=5, second=0, microsecond=0)
            else:
                proximo_reinicio = ahora.replace(hour=4, minute=5, second=0, microsecond=0)
                
            segundos_espera = (proximo_reinicio - ahora).total_seconds()
            horas_espera = segundos_espera / 3600
            
            print(f"\n[!] Límite diario de 500 videos alcanzado.")
            print(f"[!] Durmiendo {horas_espera:.2f} horas hasta las 04:05 AM...")
            time.sleep(segundos_espera)

    finally:
        # Limpieza: borrar el archivo de los servidores de Google
        if uploaded_file:
            try:
                client.files.delete(name=uploaded_file.name)
            except:
                pass
        
        # Pausa obligatoria de 30 segundos para evitar límite de peticiones por minuto (RPM)
        print("Pausa de 30s para respetar los límites de velocidad de la API...")
        time.sleep(30)

def es_fecha_valida(folder_name):
    try:
        folder_date = datetime.strptime(folder_name, "%Y-%m-%d").date()
        return folder_date >= MIN_DATE
    except ValueError:
        return False

def buscar_y_procesar():
    if not os.path.exists(BASE_DIR):
        print(f"La ruta {BASE_DIR} no existe. Esperando...")
        return

    for folder in sorted(os.listdir(BASE_DIR)): # Usamos sorted para ir en orden de fechas
        folder_path = os.path.join(BASE_DIR, folder)
        if os.path.isdir(folder_path) and es_fecha_valida(folder):
            for file in sorted(os.listdir(folder_path)):
                if file.endswith(('.mp4', '.mkv', '.avi')):
                    video_path = os.path.join(folder_path, file)
                    json_filename = os.path.splitext(file)[0] + '.json'
                    json_path = os.path.join(folder_path, json_filename)
                    
                    if not os.path.exists(json_path):
                        procesar_video(video_path, json_path)

if __name__ == "__main__":
    print("Iniciando servicio de etiquetado de videos (Gemini 3.5 Flash-Lite)...")
    while True:
        buscar_y_procesar()
        print(f"Escaneo finalizado. Durmiendo por {CHECK_INTERVAL_SECONDS / 60} minutos...")
        time.sleep(CHECK_INTERVAL_SECONDS)
