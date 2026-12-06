# Integración Wazuh (opcional)

Las reglas y decodificador se proporcionan como XML independientes. No se incluye la configuración de un agente/manager existente ni un instalador automático. La integración probada en la instalación original no certifica este candidato. Usar un SIEM de laboratorio o autorizar explícitamente la modificación de un SIEM propio.

## Procedimiento

1. Confirmar agente conectado y recogida de journald efectiva. Evitar duplicar bloques `localfile`. Si se decide filtrar, verificar los campos reales del servicio de revisión con `journalctl --user -u vicecam-public-mobile.service -o json`; no publicar registros crudos. Revisar configuración local y centralizada.
2. En manager, comprobar que el rango 110420–110436 y nombre `vicecam_mobile_json` no colisionan. Revisar respuestas activas existentes (niveles y grupos). Hacer respaldo de configuración, reglas y decodificadores; conservar propietario y permisos conforme a la instalación local. Si hay colisión, adaptar IDs y referencias `if_sid` de forma coherente en una copia de laboratorio.
3. Instalar solo XML de `wazuh/` en los directorios locales de reglas y decodificadores del manager. No sobrescribir archivos existentes. Validar sintaxis (`/var/ossec/bin/wazuh-analysisd -t`) y ejecutar `/var/ossec/bin/wazuh-logtest` con mensajes reales saneados y casos negativos. Probar tanto JSON directo como syslog con el identificador real. El decoder admite python/python3, vicecam-mobile y mobile.py; el nombre del servicio de revisión puede producir otro identificador según journald. Si ocurre, adaptar de forma acotada y repetir regresión. No activar si falla alguna prueba.
4. Reiniciar solo manager tras superar comprobaciones y con autorización. Verificar activo y recepción de una petición sin sesión a una ruta protegida (HTTP 401). No usar contraseñas reales en logtest. Confirmar evento `access_denied`, regla 110425 nivel 7, agente correcto y ventana temporal. No activar respuestas automáticas por defecto.
5. FIM periódico: añadir rutas reales de `server.py`, `nvr.py`, `tapo.py`, `mobile.py`, `gateway.py` según inventario y política existente, sin `report_changes`; evitar rutas de secretos. Validar `wazuh-syscheckd -t`, reiniciar exclusivamente el agente si se modificó su configuración. Comprobar inventario manager después de sincronización, no alterar archivos críticos para provocar una alerta. Restaurar respaldo ante fallo.

Ejemplo sintético para logtest (no es un log real):

```json
{"app":"vicecam","schema":1,"component":"mobile","event":"access_denied","operation":"forget"}
```

| Reglas | Nivel | Eventos |
|---|---:|---|
| 110420/110436 | 0 | clasificación JSON |
| 110421/110422/110426–110431 | 3 | inicio, login correcto, logout, olvido, directos, historial y transferencia |
| 110423/110432/110434/110435 | 5 | login fallido y errores |
| 110425 | 7 | acceso rechazado |
| 110424/110433 | 10 | limitación de intentos, grabación inválida |

`download_sent` indica transferencia desde el servidor, no guardado definitivo en el cliente. El límite de auditoría reduce repeticiones; no es un registro de cada petición. Referencias: https://documentation.wazuh.com/current/user-manual/ruleset/testing.html ; https://documentation.wazuh.com/current/user-manual/capabilities/file-integrity/index.html
