# Plan de aceptación de distribución (pendiente)

No ejecutar sobre sistemas de producción, usar un servidor propio o VM con Ubuntu 24.04 y Windows de laboratorio con instantánea, cuenta dedicada y acceso a cámaras autorizadas. Sin cámaras se puede validar instalación y parte de la seguridad, pero no cerrar pruebas funcionales de vídeo.

| ID | Prueba | Criterio de aceptación | Estado al cierre de preparación |
|---|---|---|---|
| E01 | Integridad ZIP | manifiesto completo, ninguna entrada no esperada | OK — ZIP 45D verificado en Windows; nuevo manifiesto 46 comprobado localmente |
| E02 | Dependencias | versiones registradas, libx264/HLS disponibles, digest base fijado, revisión CVE/licencias | Pendiente |
| E03 | Ubuntu limpio | staging sin sobrescritura, permisos 0600/0700, Compose rootless, health OK | No ejecutado (omitido por decisión del titular) |
| E04 | Windows limpio | compilación, autotest, DPAPI, ACL, clave Ed25519 y host pin correctos | Parcial: compilación, autotest y DPAPI sintético OK; instalador completo pendiente |
| E05 | SSH | `--verify` correcto; clave cliente rechaza shell y comandos/puertos no previstos | Pendiente |
| E06 | Red | loopback local; Serve HTTPS privado; Funnel ausente y ACL efectiva | Pendiente |
| E07 | Directos | cinco canales autorizados; cierre y renovación; SD compartida y HD dentro de límites | Pendiente |
| E08 | Historial | firmware compatible, búsqueda, reproducción, descarga y hash; no copia persistente | Pendiente |
| E09 | Móvil | login, rechazo sin sesión, rotación, límite dos sesiones, olvido de claves | Pendiente |
| E10 | Seguridad HTTP | cookies, JSON/cabeceras malformadas, concurrencia, rate limit, sin datos sensibles en auditoría | Pendiente |
| E11 | Wazuh opcional | reglas sin colisiones, logtest y regresión, alerta real y FIM sincronizado | Pendiente |
| E12 | Operación | parada del candidato, recuperación documentada, recursos y ausencia de efectos ajenos | Pendiente |
| E13 | Publicación | revisión de secretos/metadata, procedencia, licencia aprobada, documentación coherente, aprobación explícita | MIT aprobada, revisión final de titularidad y autorización de publicación pendientes |

