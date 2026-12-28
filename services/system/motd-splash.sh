#!/bin/sh
# Pantalla de bienvenida al entrar por SSH: propósito del equipo y specs en vivo.
# La ejecuta pam_motd (vía /etc/update-motd.d) en cada login, como root, así que
# tiene que ser rápida: nada de recorrer el HDD entero, solo la carpeta de hoy.

R=$(printf '\033[0m');  B=$(printf '\033[1m');  D=$(printf '\033[2m')
C=$(printf '\033[36m'); Y=$(printf '\033[33m'); G=$(printf '\033[32m'); X=$(printf '\033[31m')

REC_ROOT=/media/hdd2/Camara/Recordings

# --- Datos del sistema ---
modelo="Mini PC x86"
. /etc/os-release
cpu="$(nproc) núcleos, $(sed -n "s/^model name.*: //p" /proc/cpuinfo | head -n1)"
temp=$(for z in /sys/class/thermal/thermal_zone*; do [ "$(cat $z/type)" = x86_pkg_temp ] && awk "{printf \"%.1f °C\", \$1/1000}" $z/temp; done)
carga=$(cut -d' ' -f1-3 /proc/loadavg)
ram=$(free -m | awk '/^Mem:/ {printf "%.1f GB usados de %.1f GB", ($2-$7)/1024, $2/1024}')
ip=$(hostname -I | awk '{print $1}')

encendido=$(awk '{s=int($1); d=int(s/86400); h=int(s%86400/3600); m=int(s%3600/60);
  if (d>0) printf "%d d ", d; printf "%d h %d min", h, m}' /proc/uptime)

disco() {  # $1 = punto de montaje
  if mountpoint -q "$1"; then
    df -h "$1" | awk 'NR==2 {printf "%s libres de %s (%s usado)", $4, $2, $5}'
  else
    echo "${X}NO MONTADO${R}"
  fi
}

# --- Grabaciones de hoy ---
hoy="$REC_ROOT/$(date +%F)"
videos=0; etiquetados=0; ultimo="sin eventos hoy"
if [ -d "$hoy" ]; then
  videos=$(find "$hoy" -maxdepth 1 -name '*.mp4' | wc -l)
  etiquetados=$(find "$hoy" -maxdepth 1 -name '*.json' | wc -l)
  # Ordenar por el timestamp tras el guion, no por nombre: motion reinicia el
  # contador de eventos (01-...) en cada arranque. Solo el basename, porque la
  # carpeta YYYY-MM-DD también tiene guiones y correría los campos.
  u=$(ls "$hoy" | grep '\.mp4$' | sort -t- -k2 | tail -n1)
  [ -n "$u" ] && ultimo=$(basename "$u" .mp4 | sed -E 's/.*-[0-9]{8}([0-9]{2})([0-9]{2})([0-9]{2})$/\1:\2:\3/')
fi

# --- Servicios ---
servicio() {  # $1 = unidad, $2 = descripción
  if systemctl is-active -q "$1"; then e="${G}● activo  ${R}"; else e="${X}● CAÍDO   ${R}"; fi
  printf "   %s %-22s ${D}%s${R}\n" "$e" "$1" "$2"
}
contenedor() {  # $1 = contenedor de docker, $2 = descripción
  if [ "$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" = true ]; then e="${G}● activo  ${R}"; else e="${X}● CAÍDO   ${R}"; fi
  printf "   %s %-22s ${D}%s${R}\n" "$e" "$1" "$2"
}

cat <<EOF

${C}     .----------------------------.
     |  .------.                  |____
     | ( ( ${X}()${C} ) )   ${X}${B}● REC${R}${C}           ____>
     |  '------'                  |
     '----------------------------'
               ||
            ___||___${R}

   ${B}${Y}SERVIDOR DE VIDEOVIGILANCIA${R}   ${D}$(hostname) · ${ip}${R}
   ${D}Grabación de cámaras de seguridad y análisis de los videos con IA${R}

 ${B}${C}Propósito${R}
   · Graba las cámaras de seguridad al detectar movimiento
   · Analiza cada video con IA (Gemini): personas, animales, vegetación
   · Marca como ${X}🚨 sospechoso${R} a toda persona detectada de noche
   · Web con la línea de tiempo en ${B}http://${ip}:5000${R}
   · Asistente de voz "Berto" para Alexa (DeepSeek + clima + búsqueda web)
     en ${B}https://XXXXXXXXXXXXXXX.ngrok-free.dev/webhook${R} ${D}(docker :5008 + ngrok)${R}

 ${B}${C}Equipo${R}
   Modelo        ${modelo}
   Sistema       ${PRETTY_NAME}, kernel $(uname -r)
   CPU           ${cpu} · ${temp}
   Carga         ${carga}
   Memoria       ${ram}
   Encendido     hace ${encendido}
   Disco interno $(disco /)
   Disco HDD     $(disco /media/hdd2)
   Ramdisk       $(disco /media/ramdisk)

 ${B}${C}Grabaciones de hoy${R}
   Ruta          ${REC_ROOT}/$(date +%F)/
   Videos        ${videos} (${etiquetados} analizados por IA)
   Último        ${ultimo}

 ${B}${C}Servicios${R}
EOF

servicio motion             "captura y detección de movimiento"
servicio video_tagger       "análisis de videos con IA"
servicio motion-ui          "web de la línea de tiempo"
servicio minidlna           "videos para la TV"
servicio net-watchdog.timer "recuperación de red"
contenedor alexa_gemini_webhook "Berto: webhook de Alexa (docker :5008)"
servicio ngrok              "túnel público para Alexa"
echo
