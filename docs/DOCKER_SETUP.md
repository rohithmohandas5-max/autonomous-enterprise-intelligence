# Docker Desktop setup (Windows, WSL 2 backend)

**Status:** the installer is downloaded and verified. **Installation needs the owner** because Windows asks
for administrator consent (UAC), which must not be bypassed.

## Verified installer

| Item | Value |
|---|---|
| Version | Docker Desktop **4.99.0**, build 245822 (latest in Docker's release feed on 2026-12-15) |
| Source | `https://desktop.docker.com/win/main/amd64/245822/Docker Desktop Installer.exe` (official) |
| Saved to | `%USERPROFILE%\Downloads\aeip-docker-4.99.0-verified\Docker Desktop Installer.exe`, in its own new folder |
| Size | 623,969,712 bytes |
| SHA-256 | `a5e299131c9c53d60f3f752b162078945eb5faf6eedcf0be20a214c6e6cea444`, **identical** to Docker's published `checksums.txt` for build 245822 |
| Authenticode | **Valid**. Signer `CN=Docker Inc, O=Docker Inc, L=Palo Alto, S=California, C=US`. Issuer `DigiCert Trusted G4 Code Signing RSA4096 SHA384 2021 CA1`. Timestamped |

An earlier, unrelated download that reported **NotSigned** and a checksum mismatch must **not** be run.
Delete it, and use only the verified file above.

Check the file again yourself before running it (PowerShell):

```powershell
$f = "$env:USERPROFILE\Downloads\aeip-docker-4.99.0-verified\Docker Desktop Installer.exe"
(Get-FileHash $f -Algorithm SHA256).Hash   # A5E29913...6CEA444
Get-AuthenticodeSignature $f | Format-List Status, SignerCertificate
```

## Install

Prerequisites, already present: Windows 11, and WSL 2 with Ubuntu as the default distribution
(`wsl --status`: default version 2).

1. Open PowerShell **as administrator**, then run:
   ```powershell
   & "$env:USERPROFILE\Downloads\aeip-docker-4.99.0-verified\Docker Desktop Installer.exe" install --accept-license --backend=wsl-2
   ```
   Or double-click the file and keep **"Use WSL 2 instead of Hyper-V"** selected.
2. Accept the UAC prompt. Windows should show the verified publisher **Docker Inc**. If it shows
   "Unknown publisher", stop.
3. Sign out and back in (or restart) if the installer asks.
4. Start Docker Desktop once. In **Settings → Resources → WSL integration**, integration with Ubuntu is
   optional.
5. Docker Desktop is free for personal use, education and small businesses. Check the licence terms
   shown at first start.

## Verify

```powershell
docker version            # client and server (engine) versions
docker info --format "{{.OperatingSystem}} / {{.ServerVersion}}"   # Docker Desktop / WSL 2
docker run --rm hello-world
```

## Use with AEIP

```bash
cp .env.example .env                      # set the passwords (never commit .env)
docker compose up -d --build --wait       # PostgreSQL 5433, API 8000, web app 8080
docker compose exec backend python scripts/manage_users.py create --email you@example.com --role admin
docker build -f docker/production.Dockerfile -t aeip:cloudrun .   # the Cloud Run image
```

The Compose stack uses its **own** PostgreSQL volume, on port 5433. It never touches the local
PostgreSQL 16 cluster on port 5432 or its data directory.
