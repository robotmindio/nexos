{ self, nixpkgs, system }:
let
  pkgs = nixpkgs.legacyPackages.${system};
  editions = [ "server" "desktop" "server-nes" "desktop-nes" ];
  test = edition: pkgs.testers.runNixOSTest {
    name = "nexos-first-shell-${edition}";
    # Allow the guest to evaluate the production Plasma overlays.
    node.pkgsReadOnly = false;
    nodes.machine = { config, pkgs, ... }: {
      imports = [ self.nixosModules.${edition} ];
      # The test driver and NexOS both provide default hostnames. Use the VM node name explicitly.
      networking.hostName = "machine";
      assertions = [{
        assertion = config.programs.zsh.package.outPath == pkgs.zsh.outPath;
        message = "Use the cacheable upstream Zsh package";
      }];
      users.users.fresh = {
        isNormalUser = true;
        uid = 1000;
      };
      users.users.existing = {
        isNormalUser = true;
        uid = 1001;
      };
      environment.systemPackages = [ pkgs.util-linux ];
      virtualisation.memorySize = 2048;
    };
    testScript = ''
      machine.start()
      machine.wait_for_unit("multi-user.target")
      # Use a real interactive login shell with a PTY, not zsh -c or a
      # manual source of the bundled files.
      machine.succeed("test ! -e /home/fresh/.zshrc")
      machine.succeed("runuser -l fresh -c 'print NONINTERACTIVE_READY'")
      machine.succeed("test ! -e /home/fresh/.zshrc")
      machine.succeed("install -o existing -g users -m 0600 /dev/null /home/existing/.zshrc; echo 'alias personal_marker=echo' >> /home/existing/.zshrc")
      machine.succeed("mkdir -p /home/existing/.config/git; chown -R existing:users /home/existing/.config; echo personal-ignore > /home/existing/.config/git/ignore; chown existing:users /home/existing/.config/git/ignore")
      machine.succeed("cp /home/existing/.zshrc /tmp/expected-zshrc")
      for user in ("fresh", "existing"):
          machine.succeed(f"loginctl enable-linger {user}")
          machine.wait_for_unit("user@" + ("1000" if user == "fresh" else "1001") + ".service")
          commands = ["print -r -- NEXOS_$'SHELL_READY'"]
          if user == "existing":
              commands.append("alias personal_marker >/dev/null && print -r -- PERSONAL_$'CONFIG_READY'")
          if "${edition}".endswith("-nes"):
              commands.append("alias gs >/dev/null && test -n \"$STARSHIP_CONFIG\" && print -r -- NES_$'DEFAULTS_READY'")
          commands.append("exit")
          import shlex
          command = "printf '%s\\n' " + " ".join(map(shlex.quote, commands)) + " | timeout 30 script -qec " + shlex.quote("runuser -l " + user) + " /dev/null"
          output = machine.succeed(command)
          assert "NEXOS_SHELL_READY" in output, output
          assert "This is the Z Shell configuration function" not in output, output
          if user == "existing":
              assert "PERSONAL_CONFIG_READY" in output, output
          if "${edition}".endswith("-nes"):
              assert "NES_DEFAULTS_READY" in output, output
              machine.wait_until_succeeds(f"test -L /home/{user}/.config/nes-dotfiles")
              machine.succeed(f"test $(readlink -f /home/{user}/.config/nes-dotfiles) = $(readlink -f /etc/nexos/dotfiles)")
              machine.succeed(f"runuser -l {user} -c 'git config --get init.defaultBranch' | grep -Fx main")
              machine.succeed(f"runuser -l {user} -c 'emacs --batch --eval \"(unless column-number-mode (kill-emacs 1))\"'")
      machine.succeed("grep -Fx '# NexOS: global Zsh defaults are already configured.' /home/fresh/.zshrc; test $(stat -c %a /home/fresh/.zshrc) = 600")
      machine.succeed("cmp /tmp/expected-zshrc /home/existing/.zshrc")
      machine.succeed("grep -Fx personal-ignore /home/existing/.config/git/ignore")
      if "${edition}".endswith("-nes"):
          machine.wait_until_succeeds("test -L /home/fresh/.config/git/ignore")
          machine.succeed("test $(readlink -f /home/fresh/.config/git/ignore) = $(readlink -f /etc/nexos/dotfiles/git/ignore)")
    '';
  };
in
builtins.listToAttrs (map (edition: { name = "first-shell-${edition}"; value = test edition; }) editions)
