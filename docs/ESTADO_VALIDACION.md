# Estado de validación — 0.1.0-alpha.1

Fecha de preparación: 2026-12-06. Alcance: edición comunitaria experimental. Restricciones: no valida para producción, sin las pruebas de validación necesarias, realizadas en el entorno de instalación.

| Control | Resultado | Alcance |
|---|---|---|
| Pruebas automatizadas | 17/17 OK | Ejecutadas offline, sin cámaras ni servicios remotos. |
| Compilación Python | OK | `compileall` sobre módulos de servidor, móvil, gateway, instaladores y pruebas. |
| Windows | OK offline | Se informó compilación C#, autotest de historial y prueba DPAPI sintética; no se ejecutó el instalador completo. |
| HTTP Linux | 11/11 según registro de preparación | Pruebas locales con datos ficticios, no equivalentes para despliegue Docker/systemd. |
| Ubuntu limpio | NO EJECUTADO | Se omitió para no interferir con la instalación doméstica funcional. |
| SSH y HTTPS | NO PROBADO extremo a extremo con esta edición pública  | El funcionamiento optimo del despliegue  original si esta validado y funcionando en entorno local. |
| Cámaras y vídeo | NO PROBADO en este candidato | Compatibilidad del protocolo limitada al hardware/firmware documentado. |
| Wazuh | NO PROBADO en instalación limpia | Reglas y decoder incluidos con instalación manual y validación pendientes. |
| Dependencias | PARCIAL | Falta registrar versiones exactas, digest de imagen, CVE y configuración del build FFmpeg. |
| Licencia | MIT aprobada para código propio | No cubre dependencias ni material ajeno; procedencia/titularidad de cada contribución debe confirmarse. |

## Pruebas ejecutadas en el paquete

El conjunto offline contiene 17 pruebas de configuración, validación de direcciones privadas, validación de nombres y cuentas, gateway SSH, metadatos de clave, sintaxis Python/XML/JavaScript, contrato central-móvil, rechazo de configuración malformada y protecciones del instalador. Estas pruebas no simulan una cámara real ni un NVR.

El cliente Windows del candidato se compiló en un laboratorio aislado y superó el autotest de interfaz de historial y una prueba DPAPI con datos sintéticos, según el resultado de la fase de preparación. No se instaló sobre el cliente doméstico.

Las pruebas HTTP locales con datos ficticios se registraron como 11/11. No se ejecutó el despliegue completo de Docker, systemd, SSH y Tailscale Serve.

## Condiciones antes de una versión estable

1. Ejecutar instalación limpia Ubuntu y Windows en laboratorios aislados.
2. Registrar versiones y hashes/digests de dependencias y revisar CVE aplicables.
3. Probar identidad SSH, restricción de comandos, HTTPS privado y ausencia de Funnel.
4. Probar cinco canales, cierre de sesiones, límites, historial, descargas y ausencia de copias persistentes.
5. Validar integración Wazuh en un manager de laboratorio.
6. Revisar procedencia, titularidad, avisos de terceros y licencia de cada artefacto.


No afirmar compatibilidad universal, seguridad certificada, instalación limpia verificada ni reproducibilidad bit a bit.
