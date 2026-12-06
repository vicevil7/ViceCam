# Dependencias y revisión de licencias

Revisión documental: 2026-12-06. No constituye dictamen jurídico ni verifica las licencias exactas de cada paquete instalado. El ZIP contiene código y documentación de ViceCam, no ejecutables de terceros, firmware de cámaras, librerías P2P ni imágenes Docker. Las dependencias se instalan de sus proveedores por separado. Verificar la licencia de la versión realmente instalada, sus componentes y condiciones de uso; no redistribuir artefactos binarios sin completar esa revisión.

| Dependencia | Uso | Licencia/condiciones de referencia |
|---|---|---|
| Python 3.12 y biblioteca estándar | Central, móvil, gateway | PSF License v2 y avisos adicionales: https://docs.python.org/3.12/license.html |
| FFmpeg | Procesos externos, descodificación y HLS | LGPL-2.1-or-later en base; con componentes GPL como libx264 el build cambia de condiciones. https://ffmpeg.org/legal.html |
| libx264 | Codificador H.264 exigido por móvil | Componente GPL citado por FFmpeg; revisar licencia exacta del build y posibles patentes/códecs. No incluido. https://ffmpeg.org/legal.html |
| Docker Engine/Moby y Compose | Contenedor rootless | Apache-2.0 para proyectos upstream; componentes adicionales y términos del proveedor aparte. https://github.com/moby/moby/blob/master/LICENSE ; https://github.com/docker/compose/blob/main/LICENSE |
| Imagen python:3.12-slim | Base obtenida al construir | Etiqueta mutable; no equivale a una sola licencia. Packaging oficial y paquetes de la distribución base: https://github.com/docker-library/python ; https://github.com/docker-library/docs/blob/master/python/README.md |
| Tailscale | Red privada y Serve HTTPS | Cliente upstream BSD-3-Clause; servicio y condiciones de cuenta son distintos. https://github.com/tailscale/tailscale/blob/main/LICENSE |
| OpenSSH | Cliente y servidor SSH | BSD-style, avisos por componente. https://www.openssh.org/ |
| systemd | Servicio de usuario y límites | LGPL-2.1-or-later salvo excepciones. https://github.com/systemd/systemd/blob/main/LICENSES/README.md |
| Windows/.NET Framework/PowerShell 5.1 | Compilación y ejecución WinForms, DPAPI | Componentes del entorno Microsoft, sujetos a sus términos; no redistribuidos. https://learn.microsoft.com/dotnet/framework/install/guide-for-developers |
| Wazuh | SIEM opcional | Revisar licencias por componente y versión. Documentación oficial y licencia upstream: https://documentation.wazuh.com/current/installation-guide/index.html ; https://github.com/wazuh/wazuh/blob/main/LICENSE |
| Node.js | Solo prueba de sintaxis JS | Dependencia de desarrollo, no de ejecución del producto. https://nodejs.org/en/about |

## Procedencia del código propio

Los fuentes provienen de la exportación del desarrollo y han sido adaptados para configuración genérica. Se observaron importaciones Python de biblioteca estándar y módulos propios, C# con bibliotecas .NET, HTML/CSS/JS interno y XML de reglas. Esto no demuestra por sí solo la titularidad o ausencia de fragmentos derivados de terceros. Confirmar origen de código, pruebas y documentación antes de conceder licencia. No se incluye firmware ni JavaScript del fabricante; se conserva un hash de compatibilidad y se consulta el firmware del NVR autorizado en ejecución.

CloudEdge y motor P2P excluidos: condiciones de distribución no verificadas. No descargar ni copiar automáticamente sus binarios. Ramas de compatibilidad no alcanzables en C# no constituyen soporte disponible.

## Licencia de ViceCam

MIT, aprobada para el código propio del proyecto el 2026-12-06. Véase `LICENSE` y el texto de referencia https://opensource.org/license/mit . Esta elección no extiende derechos sobre dependencias, marcas o material ajeno. Sigue siendo necesario confirmar la procedencia y titularidad de todo el material antes de distribuirlo públicamente; la revisión textual no acredita derechos de terceros.

## Versiones pendientes

Registrar en laboratorio versiones efectivas de Python, FFmpeg (`-version` y `-buildconf`), OpenSSH, Docker, Compose, systemd, Tailscale, .NET y Wazuh si se usa. Fijar digest verificado de la imagen base por arquitectura y documentar procedencia de paquetes. No inventar versiones ni declarar compilaciones reproducibles bit a bit. Revisar CVE aplicables a versiones reales antes del lanzamiento.


## Artefactos distribuidos

Este repositorio contiene fuentes y documentación del proyecto; no distribuye ejecutables de FFmpeg, libx264, Docker, Tailscale, OpenSSH, Wazuh, firmware de cámaras ni imágenes de contenedor preconstruidas. El usuario instala las dependencias desde sus proveedores y debe comprobar los términos de la versión y compilación concreta.
