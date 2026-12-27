{ pkgs, emacs }:
pkgs.runCommand "nexos-emacs-clipboard" {
  nativeBuildInputs = [ emacs pkgs.xclip pkgs.wl-clipboard pkgs.xorg.xorgserver pkgs.sway-unwrapped pkgs.util-linux ];
} ''
  export HOME="$TMPDIR/home" XDG_RUNTIME_DIR="$TMPDIR/xdg" TERM=xterm-256color LC_ALL=C.UTF-8
  mkdir -p "$HOME" "$XDG_RUNTIME_DIR"
  chmod 700 "$XDG_RUNTIME_DIR"
  unset SSH_CLIENT SSH_CONNECTION SSH_TTY DISPLAY WAYLAND_DISPLAY
  trap 'jobs -pr | xargs -r kill || true' EXIT

  cat > "$TMPDIR/check.el" <<'ELISP'
  (condition-case err
      (let ((method (getenv "NEXOS_CLIPBOARD_METHOD")))
        (unless column-number-mode (error "Shared Nes defaults missing"))
        (if (equal method "none")
            (progn
              (when (bound-and-true-p xclip-mode) (error "Clipboard unexpectedly enabled"))
              (kill-new "local ring")
              (with-temp-buffer (yank) (unless (equal (buffer-string) "local ring") (error "Kill ring failed"))))
          (unless (and (bound-and-true-p xclip-mode) (eq xclip-method (intern method)))
            (error "Wrong backend: %S" (and (boundp 'xclip-method) xclip-method)))
          (with-temp-buffer
            (yank)
            (unless (equal (buffer-string) "从外部 ñ\nsecond line")
              (error "Clipboard paste mismatch: %S" (buffer-string))))
          (with-temp-buffer
            (insert "salida café\nline two")
            (kill-ring-save (point-min) (point-max)))
          (sleep-for 1))
        (kill-emacs 0))
    (error (with-temp-file (getenv "NEXOS_CLIPBOARD_ERROR") (prin1 err (current-buffer))) (kill-emacs 1)))
  ELISP

  run_emacs() {
    export NEXOS_CLIPBOARD_METHOD="$1" NEXOS_CLIPBOARD_ERROR="$TMPDIR/emacs-error"
    rm -f "$NEXOS_CLIPBOARD_ERROR"
    # Run the real installed terminal wrapper on a pseudo-TTY; batch mode is
    # intentionally not allowed to activate the desktop clipboard.
    if ! timeout 30 script -qec "${emacs}/bin/emacs -nw --load $TMPDIR/check.el" /dev/null < /dev/null > "$TMPDIR/emacs.log" 2>&1; then
      cat "$TMPDIR/emacs.log"; test ! -f "$NEXOS_CLIPBOARD_ERROR" || cat "$NEXOS_CLIPBOARD_ERROR"; return 1
    fi
  }

  run_emacs none
  ${emacs}/bin/emacs --batch --eval '(when (bound-and-true-p xclip-mode) (kill-emacs 1))'
  echo 'Headless and batch kill ring: PASS'

  export DISPLAY=:88
  Xvfb "$DISPLAY" -screen 0 1024x768x24 -nolisten tcp > "$TMPDIR/xvfb.log" 2>&1 &
  for i in $(seq 1 100); do test -S /tmp/.X11-unix/X88 && break; sleep .1; done
  test -S /tmp/.X11-unix/X88 || { cat "$TMPDIR/xvfb.log"; exit 1; }
  printf '从外部 ñ\nsecond line' | xclip -selection clipboard -i
  run_emacs xclip
  test "$(timeout 5 xclip -selection clipboard -o)" = "$(printf 'salida café\nline two')"
  SSH_CONNECTION=fixture run_emacs none
  echo 'Real X11 copy/paste and SSH isolation: PASS'

  # Start a separate real headless Wayland compositor. DISPLAY remains set
  # to prove that in a mixed Wayland/Xwayland environment Wayland wins.
  printf 'xwayland disable\n' > "$TMPDIR/sway.conf"
  WLR_BACKENDS=headless WLR_HEADLESS_OUTPUTS=1 WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1 \
    sway --unsupported-gpu -c "$TMPDIR/sway.conf" > "$TMPDIR/sway.log" 2>&1 &
  for i in $(seq 1 100); do
    socket=$(find "$XDG_RUNTIME_DIR" -maxdepth 1 -type s -name 'wayland-*' -print -quit)
    test -n "$socket" && break
    sleep .1
  done
  test -n "$socket" || { cat "$TMPDIR/sway.log"; exit 1; }
  export WAYLAND_DISPLAY="$(basename "$socket")"
  printf '从外部 ñ\nsecond line' | timeout 5 wl-copy --type 'text/plain;charset=utf-8'
  run_emacs wl-copy
  test "$(timeout 5 wl-paste -n)" = "$(printf 'salida café\nline two')"
  # SSH never touches the system clipboard even when both displays exist.
  SSH_CONNECTION=fixture run_emacs none
  test "$(timeout 5 wl-paste -n)" = "$(printf 'salida café\nline two')"
  echo 'Real Wayland copy/paste (preferred over X11) and SSH isolation: PASS'
  touch "$out"
''
