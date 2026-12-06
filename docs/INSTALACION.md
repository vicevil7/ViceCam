# 45C: instalación de revisión aislada

No ejecutar sobre la instalación doméstica ni en una máquina que utilice los puertos de ViceCam. Probar en VM Ubuntu 24.04 y cuenta Windows de laboratorio (o VM Windows). Edición experimental, destinada a pruebas aisladas. No incluye CloudEdge. La instalación no es todavía reproducible de forma bit a bit: falta fijar el digest de la imagen base y las versiones de dependencias, y probar el flujo completo.

## Requisitos previos, manuales
- Ubuntu 24.04 con Python 3, FFmpeg con codificador `libx264` y muxer HLS (comprobar con `ffmpeg -encoders` y `ffmpeg -muxers`), OpenSSH server, Docker Engine rootless y Compose v2 en cuenta dedicada `vicecam-public` con home `/home/vicecam-public`. Preparar cuenta y Docker siguiendo documentación oficial (no modificar daemon global). Sesión systemd de usuario y cgroup v2 con controladores de memoria y PID delegados. Para arranque tras cerrar sesión, administrador debe valorar `loginctl enable-linger vicecam-public` en esa cuenta. SSH servidor debe admitir `restrict` y clave Ed25519; no habilitar acceso público ni contraseñas de SSH para el cliente. No usar una cuenta administrativa como cliente. No reutilizar claves privadas.
- Windows PowerShell 5.1, compilador .NET Framework 4.x, OpenSSH client, FFmpeg de confianza en PATH. Cuenta normal, no administrador. La ruta de revisión es `%LOCALAPPDATA%/ViceCam-Public-Review`. Los puertos locales 18764–18769 deben estar libres. No abrir el cliente de producción y el de revisión simultáneamente.
- Tailscale instalado y autorizado, MagicDNS y HTTPS habilitados. Usar un nodo de laboratorio sin Serve/Funnel existentes. Limitar acceso en la política tailnet. HTTPS privado, no Funnel. No exponer puertos del NVR a Internet. Para verificar identidad SSH, obtener la clave pública Ed25519 del host y el fingerprint mediante consola de confianza (`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub -E sha256`); copiar solo `.pub` al cliente y comparar el fingerprint por canal independiente.

## Preparación Ubuntu
Copiar `config/site.server.example.json` a una ruta local fuera del repositorio y editar todos los campos (IP privadas reales, usuarios mínimos, nombre DNS completo de Tailscale). Desde la raíz del candidato, con la cuenta dedicada:

```sh
python3 install/prepare-ubuntu.py /ruta/privada/site.json
```

Solicita contraseña exclusiva del móvil; crea hash scrypt, clave de control aleatoria, ficheros privados y unidad de usuario. No arranca servicios. Si falla deja el staging para revisión, no lo sobreescribe. El contenedor rootless usa UID 0 interno, mapeado al usuario del daemon, para leer la clave de modo 0600; conserva rootfs de solo lectura y cap_drop ALL. No usar Compose contra Docker rootful.

## Preparación Windows
Copiar `config/site.windows.example.json` fuera del repositorio y editar los campos, `ssh_user=vicecam-public`. En PowerShell de laboratorio, desde la raíz:

```powershell
.\install\prepare-windows.ps1 -SiteJson C:\ruta\site.json -HostPublicKey C:\ruta\ssh_host_ed25519_key.pub -HostFingerprint 'SHA256:HUELLA_REAL_VERIFICADA'
```

El script genera una identidad dedicada Ed25519 sin frase (necesaria para BatchMode; mantener ACL restringida y revocar si se pierde el dispositivo), fija el host conocido y cifra las claves de cámara con DPAPI CurrentUser. Compila y ejecuta el autotest de historial; no conecta al servidor. Enviar al servidor únicamente `id_ed25519.pub`, nunca la clave privada. Desde la cuenta de laboratorio de Ubuntu, ejecutar:

```sh
python3 install/authorize-ssh.py /ruta/id_ed25519.pub
bash install/start-ubuntu.sh --start-new
```

La autorización agrega `restrict,command=...` para el gateway fijo. Revisar `sshd` efectivo: no usar shell ni reenvíos con esa clave. El script de inicio solo utiliza el socket rootless del usuario; aborta si ya existe el proyecto Compose. Si falla, inspeccionar el proyecto dedicado, no reiniciar otros servicios. Para detener exclusivamente el candidato: `systemctl --user stop vicecam-public-mobile.service` y desde `~/vicecam-server/0.1.0`, con `DOCKER_HOST=unix:///run/user/$(id -u)/docker.sock` y sin `DOCKER_CONTEXT`, `docker compose -p vicecam-public-review down`. No borra claves. Tras validación, se puede habilitar la unidad con `systemctl --user enable vicecam-public-mobile.service`.

## HTTPS, validación y Wazuh
En nodo de laboratorio exclusivamente, comprobar `tailscale serve status` y `tailscale funnel status`; con autorización del administrador, `tailscale serve --bg http://127.0.0.1:18772`. Revisar que el DNS coincide con site.json, que no hay Funnel, que solo usuarios autorizados pueden acceder. No cambiar Serve de un host existente automáticamente. Antes de probar cámaras, verificar el estado central en loopback (`/health`), el servicio móvil y los límites efectivos systemd; en Windows ejecutar `ViceCam.exe --verify` y revisar el informe local. Después probar cámaras autorizadas, historial compatible, descarga y renovación. Integración Wazuh opcional: reglas/decoder incluidos pero instalación manual, previa comprobación de colisiones, logtest y copia de respaldo; recoger journald y FIM de las rutas reales de laboratorio, no copiar configuración privada.

## Límites
Sin prueba de despliegue completo ni compatibilidad universal del firmware NVR. La compilación offline Windows del código del candidato fue satisfactoria, pero no se ejecutó el instalador Windows completo. Se mantiene la validación del hash del JavaScript del firmware probado. La memoria temporal puede tener riesgos residuales; el límite de swap del servicio móvil no equivale a montaje tmpfs noswap. Código propio bajo MIT; consultar `../THIRD_PARTY_NOTICES.md` y `../LICENSE`. No incluir configuración real, claves, logs, grabaciones ni datos personales al publicar.

Referencias: https://docs.docker.com/engine/security/rootless/ ; https://man.openbsd.org/sshd ; https://tailscale.com/docs/reference/tailscale-cli/serve
