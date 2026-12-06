# Arquitectura y fronteras de confianza

```text
Windows ── SSH con clave dedicada ── gateway (comando forzado)
  │                                  │
  │                                  └─ 127.0.0.1:18764–18769
  │                                           │
  │                                 Central Docker rootless
  │                                           ├─ NVR :80 (RTMP/HTTP)
  │                                           └─ Tapo :554 (RTSP/TCP)
  │
  └─ HTTPS privado ── Tailscale Serve ── Mobile :18772 (loopback)
                                             ├─ Central (directos)
                                             ├─ NVR (catálogo y FLV histórico)
                                             └─ FFmpeg → HLS temporal (tmpfs)
                                             └─ journald → agente → Wazuh (opcional)
```

| Componente | Ruta fuente | Función |
|---|---|---|
| Central | `server/server.py` | Control, tickets de sesión, directos, colas compartidas SD |
| NVR | `server/nvr.py` | RTMP/AMF/AVC, cuatro canales, SD/HD |
| Tapo | `server/tapo.py` | RTSP Digest, recepción H.264 |
| Móvil | `mobile/mobile.py` | HTTP, scrypt, sesiones, HLS, catálogo, descarga FLV, auditoría |
| Windows | `windows/ViceCam.cs` | WinForms, puente local SSH, FFmpeg, DPAPI, historial HTTPS |
| Gateway | `ssh/gateway.py` | Comandos fijos, entrega de clave de control, destinos locales cerrados |
| SIEM | `wazuh/` | Reglas XML y decodificador para auditoría JSON |

## Puertos y datos

18764 control; 18765–18768 NVR1–NVR4; 18769 Tapo; 18772 móvil. El central escucha dentro del contenedor y Compose publica solo loopback. Windows crea relés locales en 18764–18769; no confundirlos con las escuchas del servidor. El móvil escucha loopback y HTTPS privado se termina en Serve. El tráfico entre servidor y cámaras usa protocolos locales sin TLS en esta edición: separar esa red de equipos no confiables.

El NVR mantiene las grabaciones. El móvil solicita catálogo, obtiene tramos FLV y transforma el vídeo a HLS mediante FFmpeg. Los segmentos temporales se guardan en tmpfs verificado. Las descargas envían datos al cliente sin copia permanente intencional en el servidor. Windows valida el SHA-256 recibido; el navegador móvil también valida antes de ofrecer el archivo. Esto verifica consistencia de transferencia, no firma del dispositivo ni autenticidad independiente del NVR.

Límites: móvil dos sesiones, historial un reproductor y tramos de hasta 60 s; descarga una simultánea, máximo 1800 s y 256 MiB en servidor, 300 s y 16 MiB en interfaz móvil. Sesión móvil hasta una hora; NVR SD 600 s y Tapo 120 s por tramo, renovación acotada. Los límites de RAM son 256 MiB para central y móvil. No ampliar sin medir.
