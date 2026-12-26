# Desktop settings audit — 2026-12-26

Scope: NexOS stable `cb9127b83b72a9816ed2bb0f45275909a52c2496`, Nixpkgs
`cdaea047fcab9e534ffff5011e32872ec500665d`. Source inspection, except the
reported timezone failure on an installed machine. This is not a physical
acceptance report. The goal is to distinguish system policy from editable user
preferences, and preserve both across updates and recovery. Do not make `/etc`
or the Nix store broadly writable.

| Priority | Finding / confidence | Required action and acceptance |
|---|---|---|
| High | Timezone — reproduced by owner: even root `timedatectl set-timezone` reports read-only filesystem. Calamares writes `time.timeZone`; NixOS redirects timedated to `/etc/static/localtime` when non-null. Pinned Plasma's rule condition is inverted. Portable recovery also generated a fixed zone. | Seed a mutable zone at installation/recovery, permit local active desktop user via the narrow timezone rule, preserve explicitly fixed administration policy. Verify fresh, existing and restored desktop, change via Settings, update and reboot. |
| High | Global locale and console keymap — code-confirmed. NixOS `i18n.imperativeLocale` defaults false; localed redirects to `/etc/static/locale.conf` and `/etc/static/vconsole.conf`. | Evaluate imperative global locale for desktops, not a wholesale override on servers; preserve selected initial values and verify `localectl` from an authorized session across restart/update. |
| High | Locale availability — code-confirmed, default closure contains C, en_US and configured locale categories only. A subsequent locale selection may not be available. | Provide supported locale set (`i18n.extraLocales = "all"` or deliberately specified supported set) and verify changes in Language & Region without system rebuild. Measure added store/disk cost. |
| Medium | Personal regional preferences — KDE stores user locale settings in `~/.config/plasma-localerc`, which NexOS personal backup allowlist omits. Portable global metadata stores only declarative defaultLocale/keyMap, not effective or all LC categories. | Include typed, allowlisted personal locale settings and effective global locale/keymap; verify a change and restoration across both desktops. |
| Medium | NTP — code-confirmed: upstream Plasma explicitly states that NixOS does not support overriding NTP through timedated D-Bus. | Either clearly mark system-managed automatic time or provide an administrator-authenticated, narrow configuration transaction. Test disabling/re-enabling and persistence; never silently alter server time policy. |
| Medium | Hostname and machine-info — code-confirmed: hostnamed uses static paths; installer defines machine identity. | Define supported administrative rename behavior; validate host identity, SSH/network resolution and persistence. Preserve intentional server identities; do not unpin globally. |
| Medium | Account full name and shell — code-confirmed: declarative installer account description and shell are reapplied on activation. Password is mutable by default; password failures not established. | Verify UI changes to name, default shell and password separately across activation; implement an explicit administrative flow if needed. Do not relax account security or assume a password issue. |
| Medium | Autologin — installer writes an explicit display-manager setting. A later GUI toggle may conflict with it, not yet reproduced. | Test turning auto-login on/off and persistence across reboot/update, then provide narrow authenticated control if not supported. |
| Medium | NES keyboard defaults — installer emits XKB layout/variant; these legitimately override profile defaults. Untouched installer default may inadvertently override Dvorak/Caps Control. Not yet reproduced. | Test an untouched NES install and an explicit non-Dvorak selection; respect explicit user choices and preserve user XKB preferences. |

No corresponding immutable-system block established for normal NetworkManager
Wi-Fi/DNS profiles, personal Plasma keyboard settings, pointer acceleration,
natural scrolling, themes or wallpaper. NetworkManager connection profiles
live in its mutable settings directory; no NexOS declarative `ensureProfiles`
found. Personal Plasma defaults under `/etc/xdg` do not lock the user values.
Verify regular Wi-Fi and personal settings after updates rather than treating
these as proven issues. `/etc/hosts` and service configuration remain
intentionally declarative.

## Source evidence

- [NixOS locale/timezone option and `/etc/localtime`](https://github.com/NixOS/nixpkgs/blob/cdaea047fcab9e534ffff5011e32872ec500665d/nixos/modules/config/locale.nix)
- [NixOS systemd timedated/localed/hostnamed static paths](https://github.com/NixOS/nixpkgs/blob/cdaea047fcab9e534ffff5011e32872ec500665d/nixos/modules/system/boot/systemd.nix)
- [Plasma policy and NTP note](https://github.com/NixOS/nixpkgs/blob/cdaea047fcab9e534ffff5011e32872ec500665d/nixos/modules/services/desktop-managers/plasma6.nix)
- [NixOS imperative locale](https://github.com/NixOS/nixpkgs/blob/cdaea047fcab9e534ffff5011e32872ec500665d/nixos/modules/config/i18n.nix), [console](https://github.com/NixOS/nixpkgs/blob/cdaea047fcab9e534ffff5011e32872ec500665d/nixos/modules/config/console.nix)
- [Calamares generated configuration](https://github.com/NixOS/nixpkgs/blob/cdaea047fcab9e534ffff5011e32872ec500665d/pkgs/by-name/ca/calamares-nixos-extensions/src/modules/nixos/main.py)
- [KDE regional user config](https://github.com/KDE/plasma-workspace/blob/e21203c67b8be08f662c3e7a4d9d4b8d34726562/kcms/region_language/regionandlangsettingsbase.kcfg)
- NexOS `profiles/plasma.nix`, `profiles/live-plasma.nix`, `profiles/updates.nix`,
  `profiles/desktop-nes.nix`, `scripts/nexos-personal-backup.py` and
  `scripts/restore-nexos.sh` at the audited revision.

## Qualification checklist for each change

Test fresh Desktop and Desktop NES, restored settings, and previous enrolled
installation. Change as actual intended user, then verify result from the
system or application, reapply the configuration, reboot and verify again.
Test intentionally fixed policy and server behavior separately. Record UI
errors explicitly; distinguish source findings from reproduced defects. Do not
mark an issue Done based solely on a package build or merge.
