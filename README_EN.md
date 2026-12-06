# ViceCam

ViceCam is a self-hosted application designed to view four channels from a compatible NVR and one TP-Link Tapo camera through a native Windows client and a mobile web browser. Remote access is designed for private networks using **Tailscale Serve** with TLS encryption, including optional integration with the Wazuh SIEM.

> **Important status:** This public edition has not been tested from scratch in a complete Ubuntu installation. It has been verified through automated tests, offline Windows compilation, and local HTTP/S tests. However, an end-to-end deployment involving cameras, SSH, HTTPS, and Wazuh has not yet been validated. Read [`docs/ESTADO_VALIDACION.md`](docs/ESTADO_VALIDACION.md).

[Spanish overview](README.md) · [Installation](docs/INSTALACION.md) · [Security](SECURITY.md) · [Validation status](docs/ESTADO_VALIDACION.md) · [Release plan](docs/PLAN_PUBLICACION.md)

## Features

- Native Windows client with five camera views: NVR1–NVR4 and Tapo.
- Mobile web client with five channels, up to two simultaneous sessions, and rotation controls.
- NVR recording history: search, segmented playback, and on-demand downloads to the client device.
- Recordings remain on their original server. ViceCam uses temporary buffers without maintaining a persistent recording library.
- Private access designed around restricted SSH and Tailscale Serve with HTTPS, without direct Internet exposure.
- Optional Wazuh integration through dedicated rules and a custom decoder.

## Known Compatibility and Limitations

- Four-channel NVR support through its specific protocol and firmware. Recording history depends on strict parser and firmware verification. I recommend keeping this verification enabled rather than disabling it to force compatibility.
- Compatible Tapo camera tested using RTSP Digest authentication.
- Compatibility with other models, firmware versions, or manufacturers is not guaranteed.
- FFmpeg must be installed separately.
- Mobile streaming requires an FFmpeg build that includes `libx264` and the HLS muxer. Reviewing the applicable licensing terms in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) is recommended.

## Architecture

See [`docs/ARQUITECTURA.md`](docs/ARQUITECTURA.md) for information about components, local ports, resource limits, and data flows.

```text
Windows ── Restricted SSH ── Gateway ── Central server
   │                                      ├── NVR (RTMP/HTTP)
   │                                      └── Tapo (RTSP)
   └── Private HTTPS ── Tailscale Serve ── Mobile client
                                             └── Temporary playback via FFmpeg/HLS
```

## Installation and Development

The current guide describes an **isolated installation on a personal computer**. It is not intended for upgrading existing installations or deploying directly to production servers without prior testing and validation in your own environment.

1. Read [`docs/INSTALACION.md`](docs/INSTALACION.md) and [`SECURITY.md`](SECURITY.md).

2. Prepare Ubuntu 24.04 with a dedicated user account, such as `vicecam-public`, Docker Engine in rootless mode, Compose v2, FFmpeg, and OpenSSH. Do not use the rootful Docker daemon.

3. Prepare a Windows laboratory environment with PowerShell 5.1, .NET Framework 4.x, OpenSSH, and FFmpeg.

4. Copy the example JSON files outside the repository and replace all `REPLACE_WITH_...` and `replace-me...` placeholders with values from your own network.

   The examples do not contain operational private IP addresses and are not valid until all required fields have been completed. Do not store passwords in these JSON files.

5. Run the installers in the order specified in the installation guide, verify the SSH fingerprint through an independent channel, and authorize only the public key.

6. Run the offline tests:

   ```bash
   python3 -m unittest discover -s tests -v
   python3 -m compileall -q server mobile ssh install tests tools
   bash -n install/start-ubuntu.sh
   python3 tools/verify_manifest.py
   ```

7. Do not connect any cameras until the installation, SSH identity, service resource limits, and private HTTPS exposure have been validated.

8. Wazuh integration is optional and requires manual configuration. See [`docs/WAZUH.md`](docs/WAZUH.md).

## Privacy and Security

Do not upload `site.json`, `auth.json`, SSH keys, control keys, DPAPI-protected credentials, unsanitized logs, recordings, or screenshots revealing private IP addresses or domain names.

The included examples use fictitious values.

Read [`SECURITY.md`](SECURITY.md) and [`SUPPORT.md`](SUPPORT.md).

## License

The project's own source code is released under the [MIT License](LICENSE), with **ViceCam Project** identified as the copyright holder.

The MIT License does not extend to third-party dependencies, trademarks, firmware, or other third-party materials.

See [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

The origin and ownership of each contribution must be confirmed before a stable release.

## Contributing

Read [`CONTRIBUTING.md`](CONTRIBUTING.md).

Contributions must include tests and must not contain private network, camera, or user information.# ViceCam

ViceCam is a self-hosted application designed to view four channels from a compatible NVR and one TP-Link Tapo camera through a native Windows client and a mobile web browser. Remote access is designed for private networks using **Tailscale Serve** with TLS encryption, including optional integration with the Wazuh SIEM.

> **Important status:** This public edition has not been tested from scratch in a complete Ubuntu installation. It has been verified through automated tests, offline Windows compilation, and local HTTP/S tests. However, an end-to-end deployment involving cameras, SSH, HTTPS, and Wazuh has not yet been validated. Read [`docs/ESTADO_VALIDACION.md`](docs/ESTADO_VALIDACION.md).

[Spanish overview](README.md) · [Installation](docs/INSTALACION.md) · [Security](SECURITY.md) · [Validation status](docs/ESTADO_VALIDACION.md) · [Release plan](docs/PLAN_PUBLICACION.md)

## Features

- Native Windows client with five camera views: NVR1–NVR4 and Tapo.
- Mobile web client with five channels, up to two simultaneous sessions, and rotation controls.
- NVR recording history: search, segmented playback, and on-demand downloads to the client device.
- Recordings remain on their original server. ViceCam uses temporary buffers without maintaining a persistent recording library.
- Private access designed around restricted SSH and Tailscale Serve with HTTPS, without direct Internet exposure.
- Optional Wazuh integration through dedicated rules and a custom decoder.

## Known Compatibility and Limitations

- Four-channel NVR support through its specific protocol and firmware. Recording history depends on strict parser and firmware verification. I recommend keeping this verification enabled rather than disabling it to force compatibility.
- Compatible Tapo camera tested using RTSP Digest authentication.
- Compatibility with other models, firmware versions, or manufacturers is not guaranteed.
- FFmpeg must be installed separately.
- Mobile streaming requires an FFmpeg build that includes `libx264` and the HLS muxer. Reviewing the applicable licensing terms in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) is recommended.

## Architecture

See [`docs/ARQUITECTURA.md`](docs/ARQUITECTURA.md) for information about components, local ports, resource limits, and data flows.

```text
Windows ── Restricted SSH ── Gateway ── Central server
   │                                      ├── NVR (RTMP/HTTP)
   │                                      └── Tapo (RTSP)
   └── Private HTTPS ── Tailscale Serve ── Mobile client
                                             └── Temporary playback via FFmpeg/HLS
```

## Installation and Development

The current guide describes an **isolated installation on a personal computer**. It is not intended for upgrading existing installations or deploying directly to production servers without prior testing and validation in your own environment.

1. Read [`docs/INSTALACION.md`](docs/INSTALACION.md) and [`SECURITY.md`](SECURITY.md).

2. Prepare Ubuntu 24.04 with a dedicated user account, such as `vicecam-public`, Docker Engine in rootless mode, Compose v2, FFmpeg, and OpenSSH. Do not use the rootful Docker daemon.

3. Prepare a Windows laboratory environment with PowerShell 5.1, .NET Framework 4.x, OpenSSH, and FFmpeg.

4. Copy the example JSON files outside the repository and replace all `REPLACE_WITH_...` and `replace-me...` placeholders with values from your own network.

   The examples do not contain operational private IP addresses and are not valid until all required fields have been completed. Do not store passwords in these JSON files.

5. Run the installers in the order specified in the installation guide, verify the SSH fingerprint through an independent channel, and authorize only the public key.

6. Run the offline tests:

   ```bash
   python3 -m unittest discover -s tests -v
   python3 -m compileall -q server mobile ssh install tests tools
   bash -n install/start-ubuntu.sh
   python3 tools/verify_manifest.py
   ```

7. Do not connect any cameras until the installation, SSH identity, service resource limits, and private HTTPS exposure have been validated.

8. Wazuh integration is optional and requires manual configuration. See [`docs/WAZUH.md`](docs/WAZUH.md).

## Privacy and Security

Do not upload `site.json`, `auth.json`, SSH keys, control keys, DPAPI-protected credentials, unsanitized logs, recordings, or screenshots revealing private IP addresses or domain names.

The included examples use fictitious values.

Read [`SECURITY.md`](SECURITY.md) and [`SUPPORT.md`](SUPPORT.md).

## License

The project's own source code is released under the [MIT License](LICENSE), with **ViceCam Project** identified as the copyright holder.

The MIT License does not extend to third-party dependencies, trademarks, firmware, or other third-party materials.

See [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

The origin and ownership of each contribution must be confirmed before a stable release.

## Maintenance and Support

ViceCam is freely shared as an open-source project for use by the community, in its current state, allowing anyone to use and adapt it to their needs. Contributions, pull requests, feature requests, and technical support requests are not accepted.