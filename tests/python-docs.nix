# Real installed compositions, not just an independently imported package set.
{ nixpkgs, system, installedSystem }:
let
  upstream = nixpkgs.legacyPackages.${system};
  baseline = upstream.python314;
  platforms = [ "server" "desktop" "server-nes" "desktop-nes" ];
  profiles = map (edition:
    let
      installed = installedSystem edition false;
      withPython = installed.extendModules {
        modules = [ ({ pkgs, ... }: {
          # A user may add Python to systemPackages. NixOS then picks up its
          # doc output automatically, exactly the failure seen during update.
          documentation.doc.enable = true;
          environment.systemPackages = [ pkgs.python314 pkgs.python3Minimal pkgs.python314FreeThreading ];
        }) ];
      };
      patched = withPython.pkgs.python314;
      doc = patched.doc;
      mustPatch = baseline.version == "3.14.11" && (baseline.doc.preBuildSphinx or null) == null;
    in
      assert patched.outPath == baseline.outPath;
      assert withPython.pkgs.python3Minimal.outPath == upstream.python3Minimal.outPath;
      assert withPython.pkgs.python314FreeThreading.outPath == upstream.python314FreeThreading.outPath;
      assert withPython.pkgs.python3Minimal.doc.drvPath == doc.drvPath;
      assert withPython.pkgs.python314FreeThreading.doc.drvPath == doc.drvPath;
      assert withPython.pkgs.python314.pkgs.python.doc.drvPath == doc.drvPath;
      assert if mustPatch then doc.drvPath != baseline.doc.drvPath else doc.drvPath == baseline.doc.drvPath;
      {
        inherit edition mustPatch;
        actualSystemPath = installed.config.system.path.drvPath;
        withPythonSystemPath = withPython.config.system.path.drvPath;
        originalDoc = baseline.doc.drvPath;
        fixedDoc = doc.drvPath;
        fixedOut = doc.outPath;
        runtime = patched.outPath;
      }) platforms;
  actual = (installedSystem "desktop-nes" false).pkgs.python314;
  report = builtins.unsafeDiscardStringContext (builtins.toJSON profiles);
in upstream.runCommand "nexos-python-docs-qualification" { } ''
  # Force the real documentation output to build, and check the search index
  # and rendered HTML exist, not merely the presence of an empty output.
  test -s ${actual.doc}/share/doc/python3.14-${actual.version}/html/index.html
  test -s ${actual.doc}/share/doc/python3.14-${actual.version}/html/searchindex.js
  printf '%s\n' '${report}' > "$out"
''
