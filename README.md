# Meridian Start

Windows utility for updating the Meridian modpack and opening a locally installed Minecraft launcher. The game/account remain with that launcher. No GitHub login is needed by players.

- Pack repository: https://github.com/Kwerd-u/meridian-modpack
- Download: Releases. Close the game and old utility before installing a newer EXE.
- Windows TLS uses native system trust through truststore, with certificate and hostname verification enabled. Old saved defaults are migrated to the current pack repository.
- Diagnostics without modifying a game: `MeridianStart.exe network-check`.
- Build on Windows with Python 3.12 and `pip install pyinstaller==6.22.3 truststore==0.10.5`, then `python distribution.py bootstrap --out build`.

The first v1.0.1 workflow tests strict native TLS and the actual public manifest before packaging and publishing. This does not constitute a real in-game launch test.
