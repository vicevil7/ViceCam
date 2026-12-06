# Política de seguridad

## Uso previsto

- ViceCam está pensado para cámaras y redes propias o expresamente autorizadas. 
- No expongas NVR, RTSP, endpoints de control ni segmentos HLS a Internet. 
- Utiliza una tailnet de confianza con política de mínimo acceso. 
- ViceCam no sustituye la seguridad de la red, del sistema operativo ni del firmware de las cámaras.

## Mantenimiento de seguridad

ViceCam se distribuye en su estado actual para uso libre de la CCAA, bajo licencia MIT, sin compromiso de mantenimiento, actualizaciones de seguridad o corrección de vulnerabilidades, no existiendo un canal gestionado para la recepción de vulnerabilidades.
Cada usuario debe evaluar los riesgos, revisar las dependencias y validar la seguridad de su propia instalación antes de utilizar el software.

## Controles documentados

- Cuenta de cámara limitada a lectura y reproducción (no reutilizar la cuenta admin del usuario)
- Clave SSH dedicada, `restrict` y comando forzado, host key fijada y comprobada por canal independiente, sin shell, PTY ni reenvíos SSH para esa identidad.
- DPAPI CurrentUser y ACL privadas para la instalación Windows. 
- La clave SSH dedicada no tiene frase de paso para permitir "BatchMode"; revócala ante pérdida del dispositivo.
- Contraseña móvil exclusiva con hash scrypt, cookies de sesión HttpOnly y SameSite, Secure sobre HTTPS; límites de intentos y sesiones.
- Configuración y clave de control montadas solo lectura en Docker rootless; rootfs solo lectura, `cap_drop ALL`, `no-new-privileges` y límites de memoria/PID.
- Auditoría estructurada con campos permitidos, sin volcado intencional de contraseñas o tokens.

## Riesgos y límites conocidos

- El tramo local NVR/RTSP no cifra el tráfico en esta edición; aísla la red de cámaras.
- Un usuario del host, root o malware con permisos del usuario puede acceder a datos en memoria, por lo que, "DPAPI" no protege frente a todo código ejecutado como el mismo usuario.
- "Tmpfs" puede usar swap, reduciendo el riesgo el uso de `MemorySwapMax=0` del servicio móvil, pero no certifica ausencia de restos en disco.
- No se ha comprobado una exposición externa real ni la política de cada tailnet.
- El parser RTMP puede encontrar transmisiones incompatibles o intermitentes.
- No hay firma de publicaciones ni auditoría externa.
- Esta edición publica no ha sido probada desde cero en una instalación completa en Ubuntu, verificándose mediante pruebas automatizadas, compilación Windows offline y pruebas HTTP/s locales, pero no se ha validado `end-to-end` el despliegue con cámaras, SSH, HTTPS y Wazuh.

## Respuesta a incidentes

Si falla la verificación de identidad SSH o un hash inesperado, detén la operación y verifica el equipo por un canal independiente, por lo que, se recomienda no desactivar la validación. 
Revoca la clave pública cliente si se pierde o sospecha comprometida, rota claves de control y contraseñas mediante un procedimiento coordinado.
