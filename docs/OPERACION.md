# Operación y diagnóstico

## Uso

Windows: iniciar el ejecutable de revisión en su cuenta normal. La opción `--verify-history-ui` prueba componentes internos sin cámaras; `--verify` verifica configuración, DPAPI, SSH y API central (requiere servidor preparado). Abrir directos, seleccionar SD habitualmente, usar HD solo si se admite. Para historial, indicar contraseña móvil cuando se solicite; elegir fecha/hora del calendario del NVR y seleccionar tramo. Descargar de forma voluntaria y escoger destino. El archivo FLV requiere un reproductor compatible, instalado por separado.

Móvil: abrir el DNS HTTPS privado autorizado. Iniciar sesión, introducir las claves de cámara cuando se pidan; guardadas temporalmente durante la sesión. Abrir hasta dos directos o combinar según límite; usar Detener todo para cerrar. Historial: filtrar fecha, canal y hora, elegir tramo de 60 s. Descargar un fragmento dentro de los límites, verificar SHA-256 y guardar mediante el navegador. No se guarda automáticamente una copia de las grabaciones en Ubuntu.

## Diagnóstico acotado

| Síntoma | Revisar sin eliminar datos |
|---|---|
| Cliente no abre | `--verify-history-ui`, reporte local y versión .NET |
| SSH rechazado | clave pública autorizada, host key por canal independiente, permisos y `restrict`; no desactivar StrictHostKeyChecking |
| FFmpeg no localizado | ruta absoluta de instalación fiable, PATH; en Ubuntu comprobar `ffmpeg -encoders` incluye libx264 y `ffmpeg -muxers` incluye hls |
| Móvil no abre | `systemctl --user status vicecam-public-mobile.service`; `tailscale serve status`; acceso al tailnet |
| Central no disponible | `docker compose -p vicecam-public-review ps` con socket rootless del usuario; `/health` local |
| Historial no compatible | firmware/protocolo y hash del parser; no retirar verificaciones |
| Corte RTMP | comprobar red y registro acotado; la renovación no garantiza continuidad absoluta |
| Wazuh no alerta | origen journald, identificador syslog, logtest y estado agente/manager |

No compartir salida completa que contenga rutas, IP, datos de cámara, claves o cookies. Mantener copia privada de configuración y versión anterior antes de cambios. El procedimiento de parada está en la guía de instalación; no utilizar `docker system prune`, `swapoff` ni eliminaciones globales para resolver incidencias de ViceCam. No borrar la cuenta o sus ficheros hasta haber revisado qué datos conserva.
