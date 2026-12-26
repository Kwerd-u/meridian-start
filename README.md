# Meridian Start

Windows utility for updating the Meridian modpack and opening a locally installed Minecraft launcher. The game/account remain with that launcher. No GitHub login is needed by players.

- Pack repository: https://github.com/Kwerd-u/meridian-modpack
- Download: Releases. Close the game and old utility before installing a newer EXE.
- Windows TLS uses native system trust through truststore, with certificate and hostname verification enabled. Old saved defaults are migrated to the current pack repository.
- Diagnostics without modifying a game: `MeridianStart.exe network-check`.
- Build on Windows with Python 3.12 and `pip install pyinstaller==6.22.3 truststore==0.10.5`, then `python distribution.py bootstrap --out build`.

The first v1.0.1 workflow tests strict native TLS and the actual public manifest before packaging and publishing. This does not constitute a real in-game launch test.

## 1.0.2: initial installation
Three exact pinned JARs now use original author releases or Modrinth; the FTB import ZIP only has four CurseForge references. Import it into CurseForge App, then select that profile or copy the four exact FTB JARs to the existing profile. No FTB binary is distributed here. The modpack release stays v1.0.0.
The new utility can also read a version-pinned extra archive for expressly licensed copies, when the pack publisher supplies one in a future release.
