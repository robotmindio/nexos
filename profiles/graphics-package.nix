{
  writeShellApplication,
  nix,
  coreutils,
  gnused,
  jq,
  python3,
}:

writeShellApplication {
  name = "nexos-prepare-graphics";
  runtimeInputs = [ nix coreutils gnused jq python3 ];
  text = ''
    detect_graphics() {
      python3 ${../scripts/nexos-graphics.py} --catalog ${../scripts/nexos-nvidia-gpus.json} "$@"
    }
  '' + builtins.readFile ../scripts/prepare-nexos-graphics.sh;
}
