# ViceCam

ViceCam es una aplicación autoalojada para visualizar cuatro canales de un NVR compatible y una cámara TP-Link Tapo desde Windows y un navegador móvil. El acceso remoto está pensado para una red privada mediante **Tailscale Serve** con cifrado TLS, incluyendo opcional una integración con SIEM - Wazuh.

> **Estado importante:** esta edición publica no ha sido probada desde cero en una instalación completa en Ubuntu, verificándose mediante pruebas automatizadas, compilación Windows offline y pruebas HTTP/s locales, pero no se ha validado extremo a extremo el despliegue con cámaras, SSH, HTTPS y Wazuh. Leer [`docs/ESTADO_VALIDACION.md`](docs/ESTADO_VALIDACION.md).

[English overview](README_EN.md) · [Instalación](docs/INSTALACION.md) · [Seguridad](SECURITY.md) · [Estado de validación](docs/ESTADO_VALIDACION.md) · [Plan de publicación](docs/PLAN_PUBLICACION.md)

## Funciones

- Cliente nativo Windows con cinco vistas: NVR1–NVR4 y Tapo.
- Cliente web móvil con cinco canales, hasta dos sesiones simultáneas y controles de rotación.
- Historial del NVR: búsqueda, reproducción por tramos y descarga voluntaria al dispositivo cliente.
- Las grabaciones permanecen en su servidor origen, usando el servidor buffers temporales, no manteniend una biblioteca persistente de grabaciones.
- Acceso privado previsto mediante SSH restringido y Tailscale Serve con HTTPS, sin exposicion directa a internet.
- Integración opcional con Wazuh mediante reglas y decodificador propios.

## Compatibilidad conocida y límites

- NVR de cuatro canales mediante su protocolo y firmware, asi que, el historial dependerá de una comprobación estricta del "parser/firmware", por lo que, sugiero que no desactives para forzar compatibilidad.
- Cámara Tapo compatible rpobado con el flujo "RTSP Digest".
- No se promete compatibilidad con otros modelos, firmwares o fabricantes.
- La aplicación "FFmpeg" debe instalarse por separado. 
- El flujo móvil requiere un build que incluya `libx264` y el muxer HLS. Se aconseja revisar sus condiciones de licencia en [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

## Arquitectura

Consulta [`docs/ARQUITECTURA.md`](docs/ARQUITECTURA.md) para conocer los componentes, puertos locales, límites y flujos de datos.

```text
Windows ── SSH restringido ── gateway ── servidor central
   │                                      ├── NVR (RTMP/HTTP)
   │                                      └── Tapo (RTSP)
   └── HTTPS privado ── Tailscale Serve ── cliente móvil
                                             └── historial temporal vía FFmpeg/HLS
```

## Instalación y desarrollo

La guía actual describe una **instalación aislada en ordenador personal**, no una actualización de instalaciones existentes ni para servidor en producción, sin pruebas en su entorno para su validación. conteniendo:
1. Lee [`docs/INSTALACION.md`](docs/INSTALACION.md) y [`SECURITY.md`](SECURITY.md).
2. Prepara Ubuntu 24.04 con una cuenta dedicada `ejem: vicecam-public`, "Docker Engine rootless", "Compose v2", "FFmpeg" y OpenSSH (No uses el daemon Docker rootful).
3. Prepara un Windows de laboratorio con PowerShell 5.1, .NET Framework 4.x, OpenSSH y FFmpeg.
4. Copia los JSON de ejemplo fuera del repositorio y sustituye todos los marcadores `REPLACE_WITH_...` y `replace-me...` por valores de tu propia red. 
Los ejemplos no contienen IP privadas operativas y no son válidos hasta completar los campos (No guardes contraseñas en esos JSON).
5. Ejecuta los instaladores en el orden indicado en la guía, verifica la huella SSH por un canal independiente y autorizando solo la clave pública.
6. Ejecuta las pruebas offline:

   ```bash
   python3 -m unittest discover -s tests -v
   python3 -m compileall -q server mobile ssh install tests tools
   bash -n install/start-ubuntu.sh
   python3 tools/verify_manifest.py
   ```

7. No conectes cámaras hasta haber validado primero la instalación, la identidad SSH, los límites del servicio y la exposición HTTPS privada.

8. La integración Wazuh es opcional y manual. Consulta [`docs/WAZUH.md`](docs/WAZUH.md).

## Privacidad y seguridad

No subas archivos `site.json`, `auth.json`, claves SSH, claves de control, credenciales DPAPI, logs sin sanear, grabaciones ni capturas que muestren IP o dominios privados. Los ejemplos incluidos usan valores ficticios. Lee [`SECURITY.md`](SECURITY.md) y [`SUPPORT.md`](SUPPORT.md).

## Licencia

El código propio del proyecto se ofrece bajo [MIT](LICENSE), con titular indicado como **ViceCam Project**. La licencia MIT no se extiende a dependencias, marcas, firmware o material de terceros. Consulta [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md). La procedencia y titularidad de cada contribución deben confirmarse antes de una publicación estable.

## Mantenimiento y soporte

ViceCam se comparte libremente como proyecto de código abierto para uso de la CCAA, en su estado actual, para que cualquier persona pueda utilizarlo y adaptarlo a sus necesidades, no aceptando contribuciones, pull requests, solicitudes de nuevas funcionalidades ni peticiones de soporte técnico.