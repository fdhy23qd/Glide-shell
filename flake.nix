{
  description = "Glide Shell — desktop shell for niri on Quickshell (QML)";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      lib = nixpkgs.lib;
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = f:
        lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});

      mkPackage = pkgs:
        let
          # Runtime tools the shell calls. Appended to PATH with --suffix,
          # so anything already in the system PATH wins.
          runtimeDeps = with pkgs; [
            python3
            wl-clipboard
            libnotify
            networkmanager
            bluez
            grim
            slurp
            (tesseract.override { enableLanguages = [ "eng" "rus" ]; })
            ffmpeg
            poppler-utils
            util-linux # setpriv
            systemd # systemd-run, loginctl
            playerctl
            brightnessctl
            wireplumber
          ];
        in
        pkgs.stdenvNoCC.mkDerivation {
          pname = "glide-shell";
          version = "2.15";
          src = self;

          nativeBuildInputs = [ pkgs.makeWrapper ];
          dontBuild = true;

          installPhase = ''
            runHook preInstall

            mkdir -p $out/share/glide-shell $out/bin
            cp -r *.qml i18n plugins tools wallpaper-player examples greeter \
              $out/share/glide-shell/

            makeWrapper ${pkgs.quickshell}/bin/quickshell $out/bin/glide-shell-run \
              --add-flags "-p $out/share/glide-shell" \
              --suffix PATH : ${lib.makeBinPath runtimeDeps} \
              --set-default QS_ICON_THEME breeze-dark

            runHook postInstall
          '';

          meta = {
            description = "Desktop shell for niri on Quickshell: morphing island bar, plugin panel, dock, notifications, lock screen, wallpapers, widgets";
            homepage = "https://github.com/fdhy23qd/Glide-shell";
            license = lib.licenses.gpl3Plus;
            mainProgram = "glide-shell-run";
            platforms = lib.platforms.linux;
          };
        };
    in
    {
      packages = forAllSystems (pkgs: rec {
        glide-shell = mkPackage pkgs;
        default = glide-shell;
      });

      apps = forAllSystems (pkgs: rec {
        glide-shell = {
          type = "app";
          program = "${self.packages.${pkgs.system}.glide-shell}/bin/glide-shell-run";
        };
        default = glide-shell;
      });

      overlays.default = final: _prev: {
        glide-shell = mkPackage final;
      };

      # Home Manager module:
      #   imports = [ inputs.glide-shell.homeManagerModules.default ];
      #   programs.glide-shell.enable = true;
      homeManagerModules.default = { config, lib, pkgs, ... }:
        let
          cfg = config.programs.glide-shell;
        in
        {
          options.programs.glide-shell = {
            enable = lib.mkEnableOption "Glide Shell";
            package = lib.mkOption {
              type = lib.types.package;
              default = self.packages.${pkgs.system}.glide-shell;
              description = "Glide Shell package to use.";
            };
          };

          config = lib.mkIf cfg.enable {
            home.packages = [
              cfg.package
              pkgs.quickshell
              pkgs.inter
              pkgs.nerd-fonts.jetbrains-mono
              pkgs.kdePackages.breeze-icons
            ];
            fonts.fontconfig.enable = true;

            # Lets `qs -c glide-shell ipc call panel ...` work from key bindings.
            xdg.configFile."quickshell/glide-shell".source =
              "${cfg.package}/share/glide-shell";

            systemd.user.services.glide-shell = {
              Unit = {
                Description = "Glide Shell";
                PartOf = [ "graphical-session.target" ];
                After = [ "graphical-session.target" ];
              };
              Service = {
                ExecStart = "${cfg.package}/bin/glide-shell-run";
                Restart = "on-failure";
                RestartSec = 2;
              };
              Install.WantedBy = [ "graphical-session.target" ];
            };
          };
        };

      devShells = forAllSystems (pkgs: {
        default = pkgs.mkShell {
          packages = [ pkgs.quickshell pkgs.python3 pkgs.niri ];
        };
      });
    };
}
