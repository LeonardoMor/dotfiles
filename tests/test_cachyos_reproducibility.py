#!/usr/bin/env python3

import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import tomllib
import unittest


ROOT = Path(__file__).resolve().parents[1]
DECLARCH = ROOT / "home/dot_config/declarch"
BOOTSTRAP = ROOT / ".bootstrap/bootstrap.sh"
HOME_SOURCE = ROOT / "home"


def sandbox_command(temp: Path, argv: list[str], env: dict[str, str]) -> list[str]:
    bwrap = shutil.which("bwrap")
    if not bwrap:
        raise unittest.SkipTest("bwrap is required for mutation-safe fixtures")
    command = [
        bwrap,
        "--unshare-net",
        "--unshare-pid",
        "--die-with-parent",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--ro-bind",
        "/usr",
        "/usr",
    ]
    for runtime in ("/bin", "/lib", "/lib64"):
        if Path(runtime).exists():
            command.extend(("--ro-bind", runtime, runtime))
    fixture_etc = temp / "etc"
    if fixture_etc.is_dir():
        command.extend(("--dir", "/etc", "--bind", str(fixture_etc), "/etc"))
    command.extend(
        (
            "--dir",
            "/tmp",
            "--bind",
            str(temp),
            str(temp),
            "--dir",
            "/repo",
            "--ro-bind",
            str(ROOT),
            "/repo",
            "--chdir",
            "/repo",
            "--clearenv",
        )
    )
    for name, value in env.items():
        command.extend(("--setenv", name, value))
    command.extend(argv)
    return command


def write_fixture_utils(home: Path) -> None:
    bin_dir = home / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    (bin_dir / "utils.sh").write_text(
        "emit() {\n"
        "    local level=${1:-} message=${2:-} exit_code=${3:-}\n"
        "    printf '%s: %s\\n' \"$level\" \"$message\" >&2\n"
        "    [[ -z $exit_code ]] || exit \"$exit_code\"\n"
        "}\n"
        "is-installed() { command -v \"$1\" >/dev/null 2>&1; }\n",
        encoding="utf-8",
    )


class PackageMigrationTest(unittest.TestCase):
    @staticmethod
    def module_packages(source: str) -> dict[str, list[str]]:
        packages: dict[str, list[str]] = {}
        backend = None
        for line in source.splitlines():
            match = re.fullmatch(r"    ([A-Za-z0-9_-]+) \{", line)
            if match:
                backend = match.group(1)
                packages.setdefault(backend, [])
            elif backend and line.startswith('        "'):
                packages[backend].append(json.loads(line.strip()))
            elif backend and line == "    }":
                backend = None
        return packages

    def test_declarch_source_layout_exists(self) -> None:
        expected = {
            DECLARCH / "declarch.kdl",
            DECLARCH / "exact_modules/symlink_all.kdl.tmpl",
            DECLARCH / "exact_modules/cachyos.kdl",
            DECLARCH / "exact_backends/paru.kdl",
            DECLARCH / "exact_backends/npm.kdl",
            DECLARCH / "exact_backends/pipx.kdl",
            DECLARCH / "exact_backends/uv.kdl",
            HOME_SOURCE / ".externally_modified/declarch/modules/all.kdl",
        }
        self.assertEqual([], sorted(str(path.relative_to(ROOT)) for path in expected if not path.is_file()))
        self.assertIn('"backends/uv.kdl"', (DECLARCH / "declarch.kdl").read_text())
        self.assertFalse((DECLARCH / "exact_modules/all.kdl").exists())
        self.assertFalse((DECLARCH / "exact_modules/symlink_cachyos.kdl.tmpl").exists())
        self.assertFalse((HOME_SOURCE / ".externally_modified/declarch/modules/cachyos.kdl").exists())
        link = (DECLARCH / "exact_modules/symlink_all.kdl.tmpl").read_text(encoding="utf-8")
        self.assertIn('joinPath .chezmoi.sourceDir ".externally_modified" "declarch" "modules"', link)

    def test_historical_a010f62_package_inventory_is_exact(self) -> None:
        def checkpoint(path: str) -> dict[str, list[str]]:
            source = subprocess.check_output(["git", "show", f"a010f62:{path}"], cwd=ROOT, text=True)
            return self.module_packages(source)

        shared = checkpoint("home/.externally_modified/declarch/modules/all.kdl")
        cachyos = checkpoint("home/dot_config/declarch/exact_modules/cachyos.kdl")
        inventories = {
            "arch": sorted(shared["paru"] + cachyos["paru"]),
            "npm": sorted(shared["npm"]),
            "pipx": sorted(shared["pipx"]),
        }
        expected = {
            "arch": (488, "242b171194a91ba89ce1a774a6081276dba697abb590e926b89a0b1f1f5a84aa"),
            "npm": (6, "e5d73a8bce9ab3b3aab6d5582e1bb4844daf3e9d767e733164ac8065e3c93eaa"),
            "pipx": (1, "980853a12ff2186fbc0a820c721c504b8490cb9003d706e46b71d022a57d4e3f"),
        }
        for name, values in inventories.items():
            digest = hashlib.sha256(("\n".join(values) + "\n").encode()).hexdigest()
            self.assertEqual(expected[name], (len(values), digest))
        self.assertNotIn("alacritty", inventories["arch"])
        for package in ("cpuinfo", "heroic-games-launcher", "lan-mouse", "onnxruntime-cpu"):
            self.assertIn(package, inventories["arch"])
        self.assertNotIn("heroic-games-launcher-bin", inventories["arch"])
        self.assertIn("firecrawl-cli", inventories["npm"])
        self.assertIn("metapac", inventories["arch"])

    def test_current_9c8d85f_package_names_and_providers(self) -> None:
        import tomllib

        modules = {
            "all": HOME_SOURCE / ".externally_modified/declarch/modules/all.kdl",
            "cachyos": DECLARCH / "exact_modules/cachyos.kdl",
        }
        names = []
        for group, path in modules.items():
            blob = subprocess.check_output(
                ["git", "show", f"9c8d85f:home/.externally_modified/metapac/groups/{group}.toml"], cwd=ROOT,
            )
            expected = {
                ("paru" if backend == "arch" else backend): sorted(
                    p if isinstance(p, str) else p["name"] for p in section["packages"]
                ) for backend, section in tomllib.loads(blob.decode()).items()
            }
            if group == "cachyos":
                expected["paru"].remove("alacritty")
            else:
                for retired, successor in (("dsearch-bin", "dux-search-bin"), ("greetd-dms-greeter-git", "dux-greeter-git")):
                    expected["paru"].remove(retired)
                    expected["paru"].append(successor)
                expected["paru"].sort()
            actual = self.module_packages(path.read_text())
            self.assertEqual(expected.keys(), actual.keys(), group)
            for backend, packages in actual.items():
                self.assertListEqual(expected[backend], sorted(packages), f"{group}/{backend}")
                names.extend(packages)
            counts = {backend: len(packages) for backend, packages in actual.items()}
            self.assertEqual({"paru": 251, "npm": 6, "pipx": 1, "uv": 1} if group == "all" else {"paru": 254}, counts)
        self.assertEqual(len(names), len(set(names)), "duplicate name across package groups/providers")

    def test_package_apply_uses_declarch_only(self) -> None:
        install = (HOME_SOURCE / ".chezmoiscripts/run_once_after_01install-packages.sh.tmpl").read_text(
            encoding="utf-8"
        )
        self.assertIn('eq .osid "linux-cachyos"', install)
        self.assertIn("declarch sync --yes ||", install)
        self.assertNotIn("--hooks", install)
        self.assertIn("Missing Declarch module", install)
        self.assertNotIn("config_home=", install)
        self.assertNotRegex(install, r"(?mi)^\s*path\s*=")
        self.assertNotIn("metapac", install.lower())

        backends = (HOME_SOURCE / ".chezmoiscripts/run_once_after_00install-backends.sh.tmpl").read_text(
            encoding="utf-8"
        )
        self.assertIn("is-installed nvm || emit f", backends)
        self.assertNotIn("if ! is-installed nvm", backends)

    def test_prune_policy_removes_only_declarch_tracked_orphans(self) -> None:
        root = (DECLARCH / "declarch.kdl").read_text(encoding="utf-8")
        self.assertIn('orphans "remove"', root)

    def test_rendered_package_phases_execute_with_fixture_commands(self) -> None:
        chezmoi = os.environ.get("CHEZMOI_BIN")
        if not chezmoi:
            self.skipTest("CHEZMOI_BIN is required for rendered fixture validation")

        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            home = fixture / "home"
            bin_dir = fixture / "bin"
            modules = home / ".config/declarch/modules"
            modules.mkdir(parents=True)
            bin_dir.mkdir()
            write_fixture_utils(home)
            for module in ("all", "cachyos"):
                (modules / f"{module}.kdl").write_text("meta {}\n", encoding="utf-8")
            log = fixture / "commands.log"
            (home / ".profile").write_text(
                f"nvm() {{ printf 'nvm %s\\n' \"$*\" >>{log!s}; }}\n",
                encoding="utf-8",
            )
            (bin_dir / "uv").symlink_to("/usr/bin/false")
            (bin_dir / "declarch").write_text(
                "#!/usr/bin/env bash\n"
                f"printf 'declarch %s\\n' \"$*\" >>{log!s}\n"
                "[[ $* == 'info --plan' ]] && printf 'Planned install: 1\\n'\n"
                "exit 0\n",
                encoding="utf-8",
            )
            (bin_dir / "declarch").chmod(0o755)
            config = fixture / "chezmoi.toml"
            config.write_text('[data]\nosid="linux-cachyos"\n', encoding="utf-8")

            rendered = []
            for name in (
                "run_once_after_00install-backends.sh.tmpl",
                "run_once_after_01install-packages.sh.tmpl",
            ):
                result = subprocess.run(
                    [
                        chezmoi,
                        "--config",
                        str(config),
                        "--source",
                        str(HOME_SOURCE),
                        "execute-template",
                        "--file",
                        str(HOME_SOURCE / ".chezmoiscripts" / name),
                    ],
                    text=True,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(0, result.returncode, result.stderr)
                script = fixture / name.removesuffix(".tmpl")
                script.write_text(result.stdout, encoding="utf-8")
                rendered.append(script)

            def run(script):
                env = {"HOME": str(home), "PATH": f"{bin_dir}:/usr/bin", "XDG_CONFIG_HOME": str(home / ".config")}
                return subprocess.run(sandbox_command(fixture, ["/usr/bin/bash", str(script)], env),
                                      text=True, capture_output=True)

            setup = run(rendered[0])
            self.assertEqual(0, setup.returncode, setup.stderr)
            self.assertIn("nvm install --lts=iron", log.read_text())
            log.unlink()
            missing_module = modules / "cachyos.kdl"
            missing_module.unlink()
            missing = run(rendered[1])
            self.assertNotEqual(0, missing.returncode)
            self.assertIn("Missing Declarch module", missing.stderr)
            self.assertFalse(log.exists())
            missing_module.write_text("meta {}\n", encoding="utf-8")
            pending = run(rendered[1])
            self.assertNotEqual(0, pending.returncode)
            self.assertIn("left package installations pending", pending.stderr)
            self.assertEqual(["declarch lint --mode validate", "declarch sync --yes", "declarch info --plan"],
                             log.read_text().splitlines())

    def test_fresh_native_uv_install_and_login_path(self) -> None:
        import zipfile

        binaries = {"chezmoi": os.getenv("CHEZMOI_BIN"), "declarch": os.getenv("DECLARCH_BIN"), "uv": shutil.which("uv")}
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            home = fixture / "home"
            config = home / ".config/declarch"
            bin_dir = fixture / "bin"
            bin_dir.mkdir()
            for name in ("sh", "bash", "cat", "cp", "cut", "grep", "mkdir", "python"):
                (bin_dir / name).symlink_to(f"/usr/bin/{name}")
            for name, binary in binaries.items():
                if not binary:
                    self.skipTest(f"{name} is required for the offline native package fixture")
                shutil.copy2(binary, bin_dir / ("uv-from-paru" if name == "uv" else name))
            (config / "modules").mkdir(parents=True)
            shutil.copytree(DECLARCH / "exact_backends", config / "backends")
            shutil.copy2(DECLARCH / "declarch.kdl", config / "declarch.kdl")
            for group, source in (("all", HOME_SOURCE / ".externally_modified/declarch/modules/all.kdl"),
                                  ("cachyos", DECLARCH / "exact_modules/cachyos.kdl")):
                shutil.copy2(source, config / f"modules/{group}.kdl")
            write_fixture_utils(home)

            # The three boundaries start with the declared names except uv itself.
            all_pkgs = self.module_packages((config / "modules/all.kdl").read_text())
            arch = all_pkgs["paru"] + self.module_packages((config / "modules/cachyos.kdl").read_text())["paru"]
            (home / "arch").write_text("".join(f"{p} 1\n" for p in arch if p != "uv"))
            (home / "npm.json").write_text(json.dumps({"dependencies": {p: {"version": "1"} for p in all_pkgs["npm"]}}))
            for name, body in {
                "paru": 'case "$*" in\n-Q) cat "$HOME/arch";;\n"--sync --needed --noconfirm uv") '
                        'cp "${0%/*}/uv-from-paru" "${0%/*}/uv" && echo "uv 1" >> "$HOME/arch";;\n*) exit 2;;\nesac',
                "pacman": '[ "$*" = -Qq ] && cut -d" " -f1 "$HOME/arch"',
                "npm": 'case "$*" in "list -g --json"*) cat "$HOME/npm.json";; *) exit 2;; esac',
                "pipx": '[ "$*" = "list --short" ] && echo "vdf2json 1"',
                "declarch-commit": "exit 0",
            }.items():
                (bin_dir / name).write_text("#!/bin/sh\n" + body + "\n")
                (bin_dir / name).chmod(0o755)

            # A dependency-free wheel with the provider's published console-script name.
            dist = "libtmux_mcp-1.0.dist-info"
            with zipfile.ZipFile(fixture / "libtmux_mcp-1.0-py3-none-any.whl", "w") as wheel:
                wheel.writestr("libtmux_mcp.py", 'def main(): print("offline fixture")\n')
                wheel.writestr(f"{dist}/METADATA", "Metadata-Version: 2.1\nName: libtmux-mcp\nVersion: 1.0\n")
                wheel.writestr(f"{dist}/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
                wheel.writestr(f"{dist}/entry_points.txt", "[console_scripts]\nlibtmux-mcp = libtmux_mcp:main\n")
                wheel.writestr(f"{dist}/RECORD", "".join(f"{p},,\n" for p in [*wheel.namelist(), f"{dist}/RECORD"]))
            env = {"HOME": str(home), "PATH": str(bin_dir), "UV_OFFLINE": "1", "UV_NO_INDEX": "1",
                   "UV_FIND_LINKS": directory, "UV_PYTHON": "/usr/bin/python3", "UV_PYTHON_DOWNLOADS": "never"}

            def run(*argv):
                return subprocess.run(sandbox_command(fixture, list(argv), env), capture_output=True, text=True)

            self.assertNotEqual(0, run("sh", "-c", "command -v uv").returncode)
            self.assertEqual("declarch 0.8.2", run("declarch", "--version").stdout.strip())
            (fixture / "etc").mkdir()
            (fixture / "etc/os-release").write_text("ID=cachyos\nID_LIKE=arch\n")
            settings = fixture / "chezmoi.toml"
            settings.write_text('[data]\nosid="linux-cachyos"\nworkHost="not-this-fixture"\n' +
                                "".join(f'xdg{k}="{home}/{v}"\n' for k, v in [("ConfigHome", ".config"),
                                        ("DataHome", ".local/share"), ("CacheHome", ".cache"), ("StateHome", ".local/state"),
                                        ("DataDirs", ".local/share"), ("ConfigDirs", ".config")]))
            phase = ".chezmoiscripts/run_once_after_01install-packages.sh.tmpl"
            for source, target in [(phase, "packages.sh"), ("dot_profile.tmpl", ".profile"), ("dot_bash_profile.tmpl", ".bash_profile")]:
                render = run("chezmoi", "--config", str(settings), "--source", "/repo/home", "--destination", str(home),
                             "execute-template", "--file", f"/repo/home/{source}")
                self.assertEqual(0, render.returncode, render.stderr)
                (home / target).write_text(render.stdout)
            result = run("bash", str(home / "packages.sh"))
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            listed = run("uv", "tool", "list", "--color", "never")
            self.assertEqual(0, listed.returncode, listed.stderr)
            self.assertIn("libtmux-mcp v1.0", listed.stdout.splitlines())
            login = run("bash", "-lc", "command -v libtmux-mcp && libtmux-mcp")
            self.assertEqual(0, login.returncode, login.stderr)
            self.assertEqual([str(home / ".local/bin/libtmux-mcp"), "offline fixture"], login.stdout.splitlines())

            # A clean state plan must not hide a wrong native inventory or shadowed executable.
            for manager, body, missing in [
                ("pacman", 'cut -d" " -f1 "$HOME/arch" | grep -vx sunshine', "paru:sunshine"),
                ("npm", "echo '{\"dependencies\":{}}'", "npm:bash-language-server"),
                ("pipx", 'echo "libtmux-mcp 1"', "pipx:vdf2json"),
                ("uv", 'echo "other-tool v1"; echo "- libtmux-mcp"', "uv:libtmux-mcp"),
            ]:
                with self.subTest(manager=manager):
                    original = bin_dir / (manager + "-original")
                    (bin_dir / manager).rename(original)
                    (bin_dir / manager).write_text("#!/bin/sh\n" + body + "\n")
                    (bin_dir / manager).chmod(0o755)
                    try:
                        result = run("bash", str(home / "packages.sh"))
                    finally:
                        original.replace(bin_dir / manager)
                    self.assertNotEqual(0, result.returncode, result.stdout + result.stderr)
                    self.assertIn(missing, result.stdout + result.stderr)
            shadow = home / "bin/libtmux-mcp"
            shadow.symlink_to("/usr/bin/true")
            result = run("bash", str(home / "packages.sh"))
            self.assertNotEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertIn("login PATH", result.stderr)

    def test_pipx_backend_install_and_remove_mappings_use_fixture_binary(self) -> None:
        declarch = os.environ.get("DECLARCH_BIN")
        if not declarch:
            self.skipTest("DECLARCH_BIN is required for backend fixture validation")

        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            config = fixture / "config/declarch"
            backend_dir = config / "backends"
            module_dir = config / "modules"
            bin_dir = fixture / "bin"
            state_home = fixture / "state-home"
            home = fixture / "home"
            for path in (backend_dir, module_dir, bin_dir, state_home, home):
                path.mkdir(parents=True)
            shutil.copy2(declarch, bin_dir / "declarch")
            shutil.copy2(DECLARCH / "exact_backends/pipx.kdl", backend_dir / "pipx.kdl")
            (config / "declarch.kdl").write_text(
                'backends {\n    "backends/pipx.kdl"\n}\nimports {\n    "modules/fixture.kdl"\n}\n'
                'policy {\n    orphans "remove"\n}\n',
                encoding="utf-8",
            )
            module = module_dir / "fixture.kdl"
            module.write_text(
                'meta {\n    title "Fixture"\n}\npkg {\n    pipx {\n        "fixture-tool"\n    }\n}\n',
                encoding="utf-8",
            )
            package_state = fixture / "pipx-state"
            command_log = fixture / "pipx-commands"
            (bin_dir / "pipx").write_text(
                "#!/usr/bin/env bash\n"
                f"printf '%s\\n' \"$*\" >>{command_log!s}\n"
                "case ${1-} in\n"
                f"  list) [[ ! -f {package_state!s} ]] || cat {package_state!s}; exit 0 ;;\n"
                f"  install) shift; [[ $1 == broken-tool ]] && exit 42; printf '%s\\n' \"$@\" >>{package_state!s} ;;\n"
                f"  uninstall) shift; grep -vxF \"$1\" {package_state!s} >{package_state!s}.tmp || true; mv {package_state!s}.tmp {package_state!s} ;;\n"
                "  *) exit 99 ;;\n"
                "esac\n",
                encoding="utf-8",
            )
            (bin_dir / "pipx").chmod(0o755)

            environment = {
                "HOME": str(home),
                "PATH": f"{bin_dir}:/usr/bin",
                "XDG_CONFIG_HOME": str(fixture / "config"),
                "XDG_STATE_HOME": str(state_home),
            }
            install = subprocess.run(
                sandbox_command(
                    fixture,
                    [str(bin_dir / "declarch"), "sync", "--yes"],
                    environment,
                ),
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(0, install.returncode, install.stdout + install.stderr)
            self.assertTrue(package_state.is_file(), install.stdout + install.stderr)
            self.assertEqual("fixture-tool\n", package_state.read_text(encoding="utf-8"))

            module.write_text(
                'meta {\n    title "Fixture"\n}\npkg {\n    pipx {\n        "keeper-tool"\n    }\n}\n',
                encoding="utf-8",
            )
            remove = subprocess.run(
                sandbox_command(
                    fixture,
                    [str(bin_dir / "declarch"), "sync", "prune", "--yes"],
                    environment,
                ),
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(0, remove.returncode, remove.stderr)
            self.assertEqual("keeper-tool\n", package_state.read_text(encoding="utf-8"), remove.stdout + remove.stderr)
            trace = command_log.read_text(encoding="utf-8")
            self.assertIn("install fixture-tool", trace)
            self.assertIn("uninstall fixture-tool", trace)

            module.write_text(
                'meta {\n    title "Fixture"\n}\npkg {\n    pipx {\n        "broken-tool"\n    }\n}\n',
                encoding="utf-8",
            )
            failed_install = subprocess.run(
                sandbox_command(
                    fixture,
                    [str(bin_dir / "declarch"), "sync", "--yes"],
                    environment,
                ),
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(0, failed_install.returncode, failed_install.stdout + failed_install.stderr)
            plan = subprocess.run(
                sandbox_command(
                    fixture,
                    [str(bin_dir / "declarch"), "info", "--plan"],
                    environment,
                ),
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(0, plan.returncode, plan.stdout + plan.stderr)
            self.assertIn("Planned install: 1", plan.stdout)

    def test_metapac_and_its_wrapper_are_retired(self) -> None:
        retired = {
            HOME_SOURCE / ".chezmoitemplates/metapac/config.toml",
            HOME_SOURCE / "dot_config/metapac/config.toml.tmpl",
            HOME_SOURCE / "dot_config/metapac/exact_groups/symlink_all.toml.tmpl",
            HOME_SOURCE / "dot_config/metapac/exact_groups/symlink_cachyos.toml.tmpl",
            HOME_SOURCE / ".externally_modified/metapac/groups/all.toml",
            HOME_SOURCE / ".externally_modified/metapac/groups/cachyos.toml",
            HOME_SOURCE / "exact_bin/executable_chezmoi-mpm.tmpl",
            HOME_SOURCE / "exact_bin/executable_update.tmpl",
        }
        self.assertEqual([], sorted(str(path.relative_to(ROOT)) for path in retired if path.exists()))
        removals = (HOME_SOURCE / ".chezmoiremove").read_text(encoding="utf-8")
        self.assertIn("bin/chezmoi-mpm", removals.splitlines())
        self.assertIn("bin/update", removals.splitlines())

    def test_declarch_sync_uses_native_required_commit_hook(self) -> None:
        config = (DECLARCH / "declarch.kdl").read_text(encoding="utf-8")
        self.assertIn('on-success "declarch-commit" --required', config)
        self.assertIn('"enable-hooks"', config)
        self.assertIn('forbid_hooks "false"', config)
        helper = HOME_SOURCE / "exact_bin/executable_declarch-commit"
        self.assertTrue(helper.is_file())
        helper_source = helper.read_text(encoding="utf-8")
        self.assertIn("chezmoi git -- push", helper_source)
        self.assertIn(".externally_modified/declarch/modules/all.kdl", helper_source)
        self.assertNotIn("cachyos.kdl", helper_source)
        self.assertNotIn("chezmoi add", helper_source)
        self.assertNotIn("execute-template", helper_source)
        self.assertNotIn("config_home=", helper_source)
        self.assertNotIn("| jq", helper_source)

    def test_declarch_commit_hook_checkpoints_only_modules(self) -> None:
        chezmoi = os.environ.get("CHEZMOI_BIN")
        declarch = os.environ.get("DECLARCH_BIN")
        if not chezmoi or not declarch:
            self.skipTest("CHEZMOI_BIN and DECLARCH_BIN are required for hook validation")

        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            home = fixture / "home"
            repository = home / ".local/share/chezmoi"
            source = repository / "home"
            (source / ".chezmoitemplates").mkdir(parents=True)
            shutil.copy2(ROOT / ".chezmoiroot", repository / ".chezmoiroot")
            for metadata in (".chezmoiignore", ".chezmoiremove"):
                shutil.copy2(HOME_SOURCE / metadata, source / metadata)
            chezmoi_config = home / ".config/chezmoi/chezmoi.toml"
            chezmoi_config.parent.mkdir(parents=True)
            custom_state = home / ".local/state/chezmoi/fixture.boltdb"
            template_data = (
                f'persistentState="{custom_state}"\n'
                '[data]\nworkHost="fixture-work"\nosid="linux-cachyos"\n'
            )
            chezmoi_config.write_text(template_data, encoding="utf-8")
            (source / "exact_bin").mkdir()
            (source / "dot_config/declarch/exact_modules").mkdir(parents=True)
            (source / "dot_config/declarch/exact_backends").mkdir()
            (source / ".externally_modified/declarch/modules").mkdir(parents=True)
            shutil.copy2(HOME_SOURCE / ".chezmoitemplates/utils", source / ".chezmoitemplates/utils")
            shutil.copy2(HOME_SOURCE / "exact_bin/utils.sh.tmpl", source / "exact_bin/utils.sh.tmpl")
            shutil.copy2(
                HOME_SOURCE / "exact_bin/executable_declarch-commit",
                source / "exact_bin/executable_declarch-commit",
            )
            shutil.copy2(
                DECLARCH / "exact_backends/paru.kdl", source / "dot_config/declarch/exact_backends/paru.kdl",
            )
            (source / "dot_config/declarch/declarch.kdl").write_text(
                'meta { title "Fixture" }\n'
                'backends { "backends/paru.kdl" }\n'
                'imports { "modules/all.kdl" "modules/cachyos.kdl" }\n'
                'hooks { on-success "declarch-commit" --required }\n'
                'experimental { "enable-hooks" }\n'
                'policy { forbid_hooks "false" }\n',
                encoding="utf-8",
            )
            shutil.copy2(
                DECLARCH / "exact_modules/symlink_all.kdl.tmpl",
                source / "dot_config/declarch/exact_modules/symlink_all.kdl.tmpl",
            )
            (source / ".externally_modified/declarch/modules/all.kdl").write_text(
                'meta { title "all" }\npkg {}\n', encoding="utf-8",
            )
            (source / "dot_config/declarch/exact_modules/cachyos.kdl").write_text(
                'meta { title "cachyos" }\npkg {}\n', encoding="utf-8",
            )

            fixture_bin = fixture / "bin"
            fixture_bin.mkdir()
            shutil.copy2(chezmoi, fixture_bin / "chezmoi")
            shutil.copy2(declarch, fixture_bin / "declarch")
            chezmoi = str(fixture_bin / "chezmoi")
            declarch = str(fixture_bin / "declarch")

            def run_in_fixture(argv, **kwargs):
                return subprocess.run(sandbox_command(fixture, argv, kwargs.pop("env")), **kwargs)

            environment = {
                "GIT_CONFIG_GLOBAL": "/dev/null",
                "GIT_CONFIG_NOSYSTEM": "1",
                "HOME": str(home),
                "PATH": f"{home / 'bin'}:{Path(chezmoi).parent}:/usr/bin",
                "XDG_CONFIG_HOME": str(home / ".config"),
                "XDG_DATA_HOME": str(home / ".local/share"),
                "XDG_STATE_HOME": str(home / ".local/state"),
                "XDG_CACHE_HOME": str(home / ".cache"),
            }
            run_in_fixture(["git", "init", "-q", str(repository)], check=True, env=environment)
            remote = fixture / "remote.git"
            run_in_fixture(["git", "init", "--bare", "-q", str(remote)], check=True, env=environment)
            run_in_fixture(["git", "-C", str(source), "config", "user.name", "Fixture"], check=True, env=environment)
            run_in_fixture(
                ["git", "-C", str(source), "config", "user.email", "fixture@example.invalid"],
                check=True,
                env=environment,
            )
            run_in_fixture(["git", "-C", str(repository), "add", "."], check=True, env=environment)
            run_in_fixture(
                ["git", "-C", str(source), "commit", "-q", "-m", "fixture baseline"],
                check=True,
                env=environment,
            )
            run_in_fixture(["git", "-C", str(repository), "branch", "-M", "fixture"], check=True, env=environment)
            run_in_fixture(
                ["git", "-C", str(repository), "remote", "add", "origin", str(remote)], check=True, env=environment,
            )
            run_in_fixture(
                ["git", "-C", str(repository), "push", "-q", "-u", "origin", "fixture"],
                check=True,
                env=environment,
            )
            run_in_fixture(
                [chezmoi, "--source", str(repository), "--destination", str(home), "apply"],
                check=True,
                env=environment,
            )
            self.assertFalse((home / ".externally_modified").exists())

            chezmoi_config.write_text(
                template_data + '[git]\nautoAdd=true\nautoCommit=true\nautoPush=true\n'
                'commitMessageTemplate="unwanted automatic commit"\n',
                encoding="utf-8",
            )

            original_config = chezmoi_config.read_bytes()
            (repository / "unstaged.txt").write_text("unrelated and untracked\n", encoding="utf-8")
            rendered_all = home / ".config/declarch/modules/all.kdl"
            module_source = source / ".externally_modified/declarch/modules/all.kdl"
            self.assertTrue(rendered_all.is_symlink())
            self.assertEqual(module_source, rendered_all.resolve())
            module_baseline = module_source.read_text(encoding="utf-8")
            install = run_in_fixture(
                [declarch, "--yes", "install", "paru:fixture-package", "--module", "all", "--no-sync"],
                text=True,
                capture_output=True,
                check=False,
                env=environment,
            )
            self.assertEqual(0, install.returncode, install.stdout + install.stderr)
            self.assertTrue(rendered_all.is_symlink())
            self.assertIn("fixture-package", module_source.read_text(encoding="utf-8"))
            self.assertEqual(
                " M home/.externally_modified/declarch/modules/all.kdl",
                run_in_fixture(
                    ["git", "-C", str(repository), "status", "--porcelain=v1", "--", str(module_source)],
                    check=True, text=True, capture_output=True, env=environment,
                ).stdout.rstrip(),
            )
            rendered_all.write_text(module_baseline + "// changed\n", encoding="utf-8")
            unrelated = repository / "unrelated.txt"
            unrelated.write_text("staged but unrelated\n", encoding="utf-8")
            run_in_fixture(["git", "-C", str(repository), "add", "unrelated.txt"], check=True, env=environment)
            baseline = run_in_fixture(
                ["git", "-C", str(source), "rev-parse", "HEAD"],
                check=True,
                text=True,
                capture_output=True,
                env=environment,
            ).stdout.strip()

            for arguments in ([declarch, "sync", "--yes"], [declarch, "--dry-run", "sync", "--hooks"]):
                result = run_in_fixture(arguments, text=True, capture_output=True, check=False, env=environment)
                self.assertEqual(0, result.returncode, result.stdout + result.stderr)
                current = run_in_fixture(
                    ["git", "-C", str(source), "rev-parse", "HEAD"],
                    check=True,
                    text=True,
                    capture_output=True,
                    env=environment,
                ).stdout.strip()
                self.assertEqual(baseline, current)

            result = run_in_fixture(
                [declarch, "sync", "--yes", "--hooks"],
                text=True,
                capture_output=True,
                check=False,
                env=environment,
            )
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            committed = run_in_fixture(
                ["git", "-C", str(repository), "show", "--format=", "--name-only", "HEAD"],
                check=True,
                text=True,
                capture_output=True,
                env=environment,
            ).stdout.splitlines()
            self.assertEqual(["home/.externally_modified/declarch/modules/all.kdl"], committed)
            staged = run_in_fixture(
                ["git", "-C", str(repository), "diff", "--cached", "--name-only"],
                check=True,
                text=True,
                capture_output=True,
                env=environment,
            ).stdout.splitlines()
            self.assertEqual(["unrelated.txt"], staged)
            remote_head = run_in_fixture(
                ["git", "--git-dir", str(remote), "rev-parse", "refs/heads/fixture"],
                check=True,
                text=True,
                capture_output=True,
                env=environment,
            ).stdout.strip()

            head = run_in_fixture(
                ["git", "-C", str(source), "rev-parse", "HEAD"],
                check=True,
                text=True,
                capture_output=True,
                env=environment,
            ).stdout.strip()
            self.assertEqual(head, remote_head)
            result = run_in_fixture(
                [declarch, "sync", "--yes", "--hooks"],
                text=True,
                capture_output=True,
                check=False,
                env=environment,
            )
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertEqual(
                head,
                run_in_fixture(
                    ["git", "-C", str(source), "rev-parse", "HEAD"],
                    check=True,
                    text=True,
                    capture_output=True,
                    env=environment,
                ).stdout.strip(),
            )
            self.assertEqual(original_config, chezmoi_config.read_bytes())
            self.assertEqual(
                "1",
                run_in_fixture(
                    ["git", "-C", str(repository), "rev-list", "--count", f"{baseline}..HEAD"],
                    check=True, text=True, capture_output=True, env=environment,
                ).stdout.strip(),
            )
            self.assertEqual(
                "?? unstaged.txt",
                run_in_fixture(
                    ["git", "-C", str(repository), "status", "--porcelain=v1", "--", "unstaged.txt"],
                    check=True, text=True, capture_output=True, env=environment,
                ).stdout.strip(),
            )

            recorded = module_source.read_bytes()
            rendered_all.write_text(rendered_all.read_text(encoding="utf-8") + "// pending\n", encoding="utf-8")
            pending = recorded + b"// pending\n"
            marker = repository / ".git/MERGE_HEAD"
            marker.write_text(head + "\n", encoding="utf-8")
            result = run_in_fixture(
                [str(home / "bin/declarch-commit")], text=True, capture_output=True, env=environment,
            )
            self.assertNotEqual(0, result.returncode)
            self.assertIn("in-progress Git operation", result.stderr)
            self.assertEqual(pending, module_source.read_bytes())
            marker.unlink()

            native_chezmoi = fixture_bin / "chezmoi-native"
            Path(chezmoi).rename(native_chezmoi)
            for response in ("exit 23", "printf /outside"):
                with self.subTest(source_failure=response):
                    Path(chezmoi).write_text(
                        '#!/usr/bin/env bash\n'
                        f'if [[ $1 == source-path ]]; then {response}; exit; fi\n'
                        f'exec {shlex.quote(str(native_chezmoi))} "$@"\n',
                        encoding="utf-8",
                    )
                    Path(chezmoi).chmod(0o755)
                    result = run_in_fixture(
                        [str(home / "bin/declarch-commit")], text=True, capture_output=True, env=environment,
                    )
                    self.assertNotEqual(0, result.returncode)
                    self.assertIn("FATAL:", result.stderr)
                    self.assertEqual(pending, module_source.read_bytes())
            native_chezmoi.replace(chezmoi)

            for key, value in (("commit.gpgsign", "true"), ("gpg.program", "/usr/bin/false")):
                run_in_fixture(
                    ["git", "-C", str(repository), "config", key, value], check=True, env=environment,
                )
            result = run_in_fixture(
                [str(home / "bin/declarch-commit")], text=True, capture_output=True, env=environment,
            )
            self.assertNotEqual(0, result.returncode)
            self.assertIn("Failed to commit Declarch declaration changes", result.stderr)
            self.assertEqual(
                head,
                run_in_fixture(
                    ["git", "-C", str(repository), "rev-parse", "HEAD"],
                    check=True, text=True, capture_output=True, env=environment,
                ).stdout.strip(),
            )
            self.assertEqual(original_config, chezmoi_config.read_bytes())

            run_in_fixture(
                ["git", "-C", str(repository), "config", "--unset", "commit.gpgsign"], check=True, env=environment,
            )
            run_in_fixture(
                ["git", "-C", str(repository), "config", "--unset", "gpg.program"], check=True, env=environment,
            )
            missing_remote = fixture / "missing.git"
            run_in_fixture(
                ["git", "-C", str(repository), "remote", "set-url", "origin", str(missing_remote)],
                check=True,
                env=environment,
            )
            result = run_in_fixture(
                [str(home / "bin/declarch-commit")], text=True, capture_output=True, env=environment,
            )
            self.assertNotEqual(0, result.returncode)
            self.assertIn("Failed to push Declarch declaration changes", result.stderr)
            local_head = run_in_fixture(
                ["git", "-C", str(repository), "rev-parse", "HEAD"],
                check=True, text=True, capture_output=True, env=environment,
            ).stdout.strip()
            self.assertNotEqual(head, local_head)
            run_in_fixture(
                ["git", "-C", str(repository), "remote", "set-url", "origin", str(remote)],
                check=True,
                env=environment,
            )
            result = run_in_fixture(
                [str(home / "bin/declarch-commit")], text=True, capture_output=True, env=environment,
            )
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertEqual(
                local_head,
                run_in_fixture(
                    ["git", "--git-dir", str(remote), "rev-parse", "refs/heads/fixture"],
                    check=True, text=True, capture_output=True, env=environment,
                ).stdout.strip(),
            )


class OwnershipTest(unittest.TestCase):
    def test_changed_shell_entrypoints_handle_failures_explicitly(self) -> None:
        paths = (
            BOOTSTRAP,
            HOME_SOURCE / ".chezmoiscripts/run_once_after_00install-backends.sh.tmpl",
            HOME_SOURCE / ".chezmoiscripts/run_once_after_01install-packages.sh.tmpl",
            HOME_SOURCE / ".chezmoiscripts/linux/run_once_after_02setup-desktop.sh.tmpl",
            HOME_SOURCE / ".chezmoiscripts/linux/run_once_after_05enable-firewall.sh.tmpl",
            HOME_SOURCE / ".chezmoiscripts/run_once_after_95ssh-access.sh.tmpl",
        )
        for path in paths:
            source = path.read_text(encoding="utf-8")
            self.assertNotRegex(source, r"(?m)^set -[eu]")
            self.assertNotIn("eval ", source)

    def test_generated_state_is_not_managed(self) -> None:
        unmanaged = {
            HOME_SOURCE / "dot_config/alacritty/alacritty.toml.tmpl",
            HOME_SOURCE / "dot_config/discord/settings.json",
            HOME_SOURCE / "dot_config/pavucontrol.ini",
        }
        self.assertEqual([], sorted(str(path.relative_to(ROOT)) for path in unmanaged if path.exists()))
        ignored = (HOME_SOURCE / ".chezmoiignore").read_text(encoding="utf-8")
        self.assertIn(".config/discord/settings.json", ignored)
        self.assertIn(".config/pavucontrol.ini", ignored)
        removed = (HOME_SOURCE / ".chezmoiremove").read_text(encoding="utf-8")
        self.assertIn(".config/alacritty", removed)


class ServiceStateTest(unittest.TestCase):
    def test_cachyos_setup_owns_finite_service_state(self) -> None:
        setup = (HOME_SOURCE / ".chezmoiscripts/linux/run_once_after_02setup-desktop.sh.tmpl").read_text(
            encoding="utf-8"
        )
        setup += (HOME_SOURCE / ".chezmoiscripts/linux/run_once_after_05enable-firewall.sh.tmpl").read_text(
            encoding="utf-8"
        )
        setup += (HOME_SOURCE / ".chezmoiscripts/run_once_after_95ssh-access.sh.tmpl").read_text(
            encoding="utf-8"
        )
        self.assertIn('eq .osid "linux-cachyos"', setup)
        self.assertNotIn("DOTFILES_ETC", setup)
        self.assertNotIn("dasel", setup)
        self.assertIn("dms-greeter enable --yes", setup)
        self.assertIn("dms-greeter sync --yes", setup)
        self.assertNotIn('tee "$GREETD_CONFIG"', setup)
        self.assertIn("pam_gnome_keyring", setup)
        self.assertNotIn("dankinstall", setup)
        for unit in (
            "bluetooth.service",
            "sshd.service",
            "cups.service",
            "cups.socket",
            "cups.path",
            "libvirtd.service",
            "dms.service",
            "hyprpolkitagent.service",
            "kanata.service",
            "kanata-switcher.service",
            "openrazer-daemon.service",
        ):
            self.assertIn(unit, setup)
        self.assertNotIn("NetworkManager.service", setup)
        self.assertNotIn("plugdev", setup)
        self.assertIn("ufw enable", setup)
        self.assertIn("ufw allow 4242/udp comment 'Lan Mouse'", setup)

        hyprland = (HOME_SOURCE / "dot_config/hypr/hyprland.lua").read_text(encoding="utf-8")
        self.assertIn("systemctl --user start hyprland-session.target", hyprland)

    def test_security_setup_fails_before_activation(self) -> None:
        chezmoi = os.environ.get("CHEZMOI_BIN")
        if not chezmoi:
            self.skipTest("CHEZMOI_BIN is required for rendered fixture validation")

        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            bin_dir = fixture / "bin"
            home = fixture / "home"
            (fixture / "etc/ssh").mkdir(parents=True)
            (fixture / "etc/ssh/sshd_config").write_text("PasswordAuthentication yes\n", encoding="utf-8")
            bin_dir.mkdir()
            home.mkdir()
            write_fixture_utils(home)
            log = fixture / "commands.log"
            (bin_dir / "sudo").write_text(
                "#!/usr/bin/env bash\n"
                f"printf '%s\\n' \"$*\" >>{log!s}\n"
                "[[ $* == *\"${FAIL_AT:?}\"* ]] && exit 42\n"
                "if [[ $* == 'mktemp /etc/ssh/sshd_config.XXXXXX' ]]; then\n"
                "    printf '/etc/ssh/sshd_config.fixture\\n'\n"
                "elif [[ $* == sshd\\ -T\\ -f* ]]; then\n"
                "    printf 'passwordauthentication no\\nkbdinteractiveauthentication no\\n'\n"
                "fi\n",
                encoding="utf-8",
            )
            (bin_dir / "sudo").chmod(0o755)
            config = fixture / "chezmoi.toml"
            config.write_text('[data]\nosid="linux-cachyos"\n', encoding="utf-8")
            cases = (
                (
                    HOME_SOURCE / ".chezmoiscripts/run_once_after_95ssh-access.sh.tmpl",
                    "sshd -t",
                    "systemctl",
                ),
                (
                    HOME_SOURCE / ".chezmoiscripts/linux/run_once_after_05enable-firewall.sh.tmpl",
                    "ufw allow 22",
                    "ufw enable",
                ),
            )
            for index, (source, fail_at, forbidden) in enumerate(cases):
                rendered = fixture / f"security-{index}.sh"
                render = subprocess.run(
                    [
                        chezmoi,
                        "--config",
                        str(config),
                        "--source",
                        str(HOME_SOURCE),
                        "execute-template",
                        "--file",
                        str(source),
                    ],
                    text=True,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(0, render.returncode, render.stderr)
                rendered.write_text(render.stdout, encoding="utf-8")
                log.unlink(missing_ok=True)
                result = subprocess.run(
                    sandbox_command(
                        fixture,
                        ["/usr/bin/bash", str(rendered)],
                        {
                            "FAIL_AT": fail_at,
                            "HOME": str(home),
                            "PATH": f"{bin_dir}:/usr/bin",
                        },
                    ),
                    text=True,
                    capture_output=True,
                    check=False,
                )
                self.assertNotEqual(0, result.returncode)
                trace = log.read_text(encoding="utf-8")
                self.assertNotIn(forbidden, trace)
                if fail_at == "sshd -t":
                    self.assertIn("sshd -t -f /etc/ssh/sshd_config.fixture", trace)
                    self.assertNotIn("mv /etc/ssh/sshd_config.fixture /etc/ssh/sshd_config", trace)

    def test_rendered_service_setup_uses_only_fixture_mutations(self) -> None:
        chezmoi = os.environ.get("CHEZMOI_BIN")
        if not chezmoi:
            self.skipTest("CHEZMOI_BIN is required for rendered fixture validation")

        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            home = fixture / "home"
            etc = fixture / "etc"
            bin_dir = fixture / "bin"
            (etc / "pam.d").mkdir(parents=True)
            home.mkdir()
            bin_dir.mkdir()
            write_fixture_utils(home)
            (etc / "pam.d/greetd").write_text(
                "auth include system-local-login\nsession include system-local-login\n",
                encoding="utf-8",
            )
            config = fixture / "chezmoi.toml"
            config.write_text(
                '[data]\nosid="linux-cachyos"\nname="Fixture"\nemail="fixture@example.invalid"\n'
                'workHost="work"\nvaultsDir="/tmp/fixture-vaults"\nmonitorProfile="none"\nmonitorModel=""\n',
                encoding="utf-8",
            )
            rendered = fixture / "setup.sh"
            source = HOME_SOURCE / ".chezmoiscripts/linux/run_once_after_02setup-desktop.sh.tmpl"
            render = subprocess.run(
                [
                    chezmoi,
                    "--config",
                    str(config),
                    "--source",
                    str(HOME_SOURCE),
                    "--destination",
                    str(home),
                    "execute-template",
                    "--file",
                    str(source),
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(0, render.returncode, render.stderr)
            rendered.write_text(render.stdout, encoding="utf-8")
            subprocess.run(["bash", "-n", str(rendered)], check=True)

            log = fixture / "commands.log"
            (bin_dir / "sudo").write_text(
                "#!/usr/bin/env bash\n"
                f"printf 'sudo %s\\n' \"$*\" >>{log!s}\n"
                "[[ ${1-} == -v ]] && exit 0\n"
                '"$@"\n',
                encoding="utf-8",
            )
            for command in ("dms-greeter", "systemctl", "groupadd", "usermod", "udevadm"):
                fail = (
                    '[[ -n ${FAIL_SYSTEMCTL-} && $* == *"$FAIL_SYSTEMCTL"* ]] && exit 42\nexit 0\n'
                    if command == "systemctl"
                    else ""
                )
                (bin_dir / command).write_text(
                    "#!/usr/bin/env bash\n"
                    f"printf '{command} %s\\n' \"$*\" >>{log!s}\n"
                    f"{fail}",
                    encoding="utf-8",
                )
            (bin_dir / "getent").write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
            for script in bin_dir.iterdir():
                script.chmod(0o755)

            with tempfile.NamedTemporaryFile(prefix="dotfiles-host-canary-", delete=False) as canary_file:
                canary_file.write(b"unchanged\n")
                canary = Path(canary_file.name)
            result = subprocess.run(
                sandbox_command(
                    fixture,
                    ["/usr/bin/bash", str(rendered)],
                    {
                    "HOME": str(home),
                    "HOST_CANARY": str(canary),
                    "PATH": f"{bin_dir}:/usr/bin",
                    "USER": "fixture",
                    },
                ),
                text=True,
                capture_output=True,
                check=False,
            )
            try:
                self.assertEqual(0, result.returncode, result.stderr)
                trace = log.read_text(encoding="utf-8")
                self.assertIn("dms-greeter enable --yes", trace)
                self.assertIn("dms-greeter sync --yes", trace)
                self.assertIn("systemctl --user enable dms.service", trace)
                self.assertIn("sudo systemctl enable cups.service libvirtd.service", trace)
                self.assertFalse((etc / "greetd/config.toml").exists())
                greetd_pam = (etc / "pam.d/greetd").read_text(encoding="utf-8")
                self.assertIn("auth       optional     pam_gnome_keyring.so", greetd_pam)
                self.assertIn("session    optional     pam_gnome_keyring.so", greetd_pam)
                self.assertTrue((etc / "udev/rules.d/99-input.rules").is_file())
                self.assertEqual("unchanged\n", canary.read_text(encoding="utf-8"))
                failed = subprocess.run(
                    sandbox_command(
                        fixture,
                        ["/usr/bin/bash", str(rendered)],
                        {
                            "FAIL_SYSTEMCTL": "cups.service",
                            "HOME": str(home),
                            "PATH": f"{bin_dir}:/usr/bin",
                            "USER": "fixture",
                        },
                    ),
                    text=True,
                    capture_output=True,
                    check=False,
                )
                self.assertNotEqual(0, failed.returncode)
            finally:
                canary.unlink(missing_ok=True)


class BootstrapTest(unittest.TestCase):
    add = 'op account add --shorthand my --address my.1password.com --email leomc145@gmail.com --signin'
    signin = 'op signin --account my.1password.com'
    discover = 'op account list --format=json'
    verify = 'op read --account my.1password.com op://Private/personal_id_ed25519/public key'

    @staticmethod
    def write_guest_op(path: Path) -> None:
        """Create a fail-closed PATH stub in a disposable guest's fixture bin, never replace op."""
        with path.open("x", encoding="utf-8") as script:
            script.write(r'''#!/bin/bash
[[ ! $FIXTURE_LOG ]] || printf 'op %s\n' "$*" >>"$FIXTURE_LOG"
[[ ! $FAIL_OP ]] || exit 1
active() {
    [[ ! ${OP_SESSION+x}${OP_SERVICE_ACCOUNT_TOKEN+x}${OP_CONNECT_TOKEN+x} ]] || return 1
    if [[ $APP_AUTH || -f $HOME/.fixture-app-unlocked ]]; then
        [[ ! ${!OP_SESSION_@} ]]
    else
        [[ -f $HOME/.fixture-manual && ${!OP_SESSION_@} == OP_SESSION_fixture && $OP_SESSION_fixture == fixture-session ]]
    fi
}
unlock() {
    [[ ! ${OP_SESSION+x}${!OP_SESSION_@}${OP_SERVICE_ACCOUNT_TOKEN+x}${OP_CONNECT_TOKEN+x} ]] || return 1
    if [[ $APP_SIGNIN ]]; then
        touch "$HOME/.fixture-app-unlocked"
    else
        touch "$HOME/.fixture-manual" && printf 'export OP_SESSION_fixture="fixture-session"\n# CLI usage hint\n'
        if [[ $EXTRA_STATEMENT ]]; then printf 'export UNRELATED=1\n'; fi
    fi
}
case $* in
    whoami) exit 0 ;; # The wrong account is already signed in.
    'account list --format=json')
        if [[ $FIRST_TIME && ! -f $HOME/.fixture-op-added ]]; then printf '[]'; else
            printf '[{"url":"%s","email":"leomc145@gmail.com","user_uuid":"bbbbbbbbbbbbbbbbbbbbbbbbbb","account_uuid":"aaaaaaaaaaaaaaaaaaaaaaaaaa","shorthand":"my"}]\n' "${FIXTURE_ACCOUNT_URL:-https://my.1password.com}"
        fi ;;
    'signin --account my.1password.com')
        [[ $# == 3 && -t 0 && ! $FAIL_SIGNIN && ( ! $FIRST_TIME || -f $HOME/.fixture-op-added ) ]] && unlock ;;
    'account add --shorthand my --address my.1password.com --email leomc145@gmail.com --signin')
        [[ $# == 9 && -t 0 && ! $FAIL_ADD && ! -f $HOME/.fixture-op-added ]] || exit 1
        if [[ $PARTIAL_ADD ]]; then touch "$HOME/.fixture-op-added"; exit 1; fi
        touch "$HOME/.fixture-op-added" && unlock ;;
    'signout --account my.1password.com')
        [[ -f $HOME/.fixture-manual ]] && active && rm "$HOME/.fixture-manual" ;;
    'whoami --account cisco') [[ $OP_SESSION == fixture-session ]] ;;
    'account add --shorthand cisco --signin --raw') [[ $# == 6 && -t 0 ]] && printf fixture-session ;;
    'read --account cisco op://Employee/workKey/add more/email') [[ $OP_SESSION == fixture-session ]] && printf 'work@example.invalid' ;;
    'read --account my.1password.com op://Private/personal_id_ed25519/public key')
        [[ $# == 4 && ! $FAIL_READ ]] && active && printf '%s\n' "${FIXTURE_PUBLIC_KEY:?}" ;;
    'read --no-newline op://Private/personal_id_ed25519/public key --account aaaaaaaaaaaaaaaaaaaaaaaaaa')
        [[ $# == 5 ]] && active && printf %s "${FIXTURE_PUBLIC_KEY:?}" ;;
    'read --no-newline op://Private/fixture/label --account aaaaaaaaaaaaaaaaaaaaaaaaaa'|'read --account my.1password.com op://Private/fixture/label')
        active && printf fixture-label ;;
    *) exit 99 ;;
esac
''')
        path.chmod(0o700)

    def run_bootstrap(
        self,
        os_id: str,
        failing_commands: tuple[str, ...] = (),
        first_time_account: bool = False,
        branch: str | None = None,
        real_identity: bool = False,
        app_signin: bool = False,
        hostname: str = 'fixture-personal',
        account_url: str = 'https://my.1password.com',
        checkout: tuple[str, str, bool] | None = None,
    ) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            bin_dir = fixture / "bin"
            bin_dir.mkdir()
            log = fixture / "commands.log"
            os_release = fixture / "os-release"
            (fixture / 'home').mkdir()
            os_release.write_text(f"ID={os_id}\n", encoding="utf-8")
            etc = fixture / "etc"
            etc.mkdir()
            os_release.rename(etc / "os-release")

            repo = fixture / 'home/.local/share/chezmoi'
            sparse = checkout is not None and checkout[0] != branch
            if checkout:
                ref, origin, dirty = checkout
                repo.mkdir(parents=True)
                setup = [['init', '--quiet', '--initial-branch', ref], ['remote', 'add', 'origin', origin]]
                if sparse:
                    setup.append(['sparse-checkout', 'set', '--no-cone', '/.chezmoiroot'])
                    shutil.copy(ROOT / '.chezmoiroot', repo)
                for args in setup:
                    subprocess.run(sandbox_command(fixture, ['git', '-C', str(repo), *args],
                                                   {'HOME': str(fixture / 'home'), 'PATH': '/usr/bin'}), check=True)
                if dirty:
                    (repo / 'untracked').touch()

            tree_query = '[[ $# == 2 && $1 == execute-template && $2 == "{{ .chezmoi.workingTree }}" ]]'
            for command in ("paru", "chezmoi"):
                script = bin_dir / command
                script.write_text(
                    "#!/usr/bin/env bash\n"
                    f"printf '%s\\n' \"{command} $*\" >>{log!s}\n"
                    f'if {tree_query}; then printf "%s\\n" "$HOME/.local/share/chezmoi"; exit 0; fi\n'
                    "[[ ${0##*/} != paru || ! ${OP_SESSION+x}${!OP_SESSION_@}${OP_SERVICE_ACCOUNT_TOKEN+x}${OP_CONNECT_TOKEN+x} ]] || exit 90\n"
                    f"exit {1 if command in failing_commands else 0}\n",
                    encoding="utf-8",
                )
                script.chmod(0o755)

            self.write_guest_op(bin_dir / "op")

            if real_identity:
                chezmoi = os.getenv("CHEZMOI_BIN") or shutil.which("chezmoi")
                if not chezmoi:
                    self.skipTest("chezmoi required for the authenticated init/apply fixture")
                source = fixture / "source"
                source.mkdir()
                shutil.copy(ROOT / '.chezmoiroot', source)
                source_home = source / 'home'
                # Apply real identity templates, but no production hooks or remote checkout.
                for name in (".chezmoi.toml.tmpl", "dot_config/git/config.tmpl", "dot_config/git/allowed_signers.tmpl",
                             "dot_ssh/private_authorized_keys.tmpl"):
                    dest = source_home / name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy(HOME_SOURCE / name, dest)
                shutil.copytree(HOME_SOURCE / ".chezmoitemplates", source_home / ".chezmoitemplates",
                                ignore=shutil.ignore_patterns('cachyos-public-identity.sh'))
                (source_home / 'fixture-label.tmpl').write_text('{{ onepasswordRead "op://Private/fixture/label" .personalVaultSelector }}')
                (source_home / 'run_after_check.sh').write_text(
                    '''#!/bin/bash
[[ ! ${OP_SESSION+x}${OP_SERVICE_ACCOUNT_TOKEN+x}${OP_CONNECT_TOKEN+x} ]] || exit 91
if [[ $APP_AUTH || $APP_SIGNIN ]]; then
    [[ ! ${!OP_SESSION_@} ]] || exit 91
    mode=app
else
    [[ ${!OP_SESSION_@} == OP_SESSION_fixture && $OP_SESSION_fixture == fixture-session ]] || exit 91
    mode=manual
fi
[[ $(op read --account my.1password.com op://Private/fixture/label) == fixture-label ]] || exit 92
printf 'after-hook %s\\n' "$mode" >>"$FIXTURE_LOG"
''')
                shutil.copy2(chezmoi, bin_dir / 'chezmoi-real')
                if sparse:
                    # A sparse checkout can retain .chezmoiroot while omitting the directory it names.
                    old_path = subprocess.check_output(sandbox_command(fixture, [str(bin_dir / 'chezmoi-real'), 'source-path'],
                                                                       {'HOME': str(fixture / 'home'), 'PATH': '/usr/bin'}), text=True)
                    self.assertEqual(repo / 'home', Path(old_path.strip()))
                    self.assertFalse((repo / 'home').exists())
                (bin_dir / 'chezmoi').write_text(
                    f'#!/bin/bash\nprintf "chezmoi %s\\n" "$*" >>{log}\n'
                    f'if {tree_query}; then exec chezmoi-real "$@"; fi\n'
                    '[[ $1 == init ]] || exit 93\n'
                    f'exec chezmoi-real --no-tty --source {source} --use-builtin-git=true init --apply '
                    "--promptChoice 'External monitor profile=none' </dev/null\n")

            installer = fixture / "declarch-installer.sh"
            installer.write_text(
                "#!/usr/bin/env bash\n"
                f"printf 'declarch-installer %s\\n' \"${{DECLARCH_VERSION-}}\" >>{log!s}\n"
                f"cat >{bin_dir / 'declarch'!s} <<'EOF'\n"
                "#!/usr/bin/env bash\n"
                f"printf 'declarch %s\\n' \"$*\" >>{log!s}\n"
                "EOF\n"
                f"chmod +x {bin_dir / 'declarch'!s}\n",
                encoding="utf-8",
            )
            installer.chmod(0o755)
            (bin_dir / "curl").write_text(
                "#!/usr/bin/env bash\n"
                f"printf 'curl %s\\n' \"$*\" >>{log!s}\n"
                f"[[ {'1' if 'curl' in failing_commands else '0'} == 1 ]] && exit 1\n"
                "output=\n"
                "while (($#)); do\n"
                "    if [[ $1 == -o ]]; then output=$2; shift 2; else shift; fi\n"
                "done\n"
                "cp \"${DECLARCH_FIXTURE_INSTALLER:?}\" \"$output\"\n",
                encoding="utf-8",
            )
            (bin_dir / "sha256sum").write_text(
                "#!/usr/bin/env bash\n"
                f"printf 'sha256sum %s\\n' \"$*\" >>{log!s}\n"
                "cat >/dev/null\n"
                f"exit {1 if 'sha256sum' in failing_commands else 0}\n",
                encoding="utf-8",
            )
            (bin_dir / "curl").chmod(0o755)
            (bin_dir / "sha256sum").chmod(0o755)

            sandbox = sandbox_command(
                fixture,
                ['--unshare-uts', '--hostname', hostname, '/usr/bin/bash', '-x', '/repo/.bootstrap/bootstrap.sh'],
                {
                    **({"BRANCH": branch} if branch else {}),
                    "OP_SESSION": "fixture-caller-session", "OP_SESSION_other": "fixture-other-session",
                    "OP_CONNECT_TOKEN": "fixture-connect-token", "OP_SERVICE_ACCOUNT_TOKEN": "fixture-service-token",
                    "FIRST_TIME": "1" if first_time_account else "",
                    "FIXTURE_ACCOUNT_URL": account_url,
                    "APP_SIGNIN": "1" if app_signin else "",
                    "FAIL_OP": "1" if "op" in failing_commands else "",
                    "FAIL_SIGNIN": "1" if "signin" in failing_commands else "",
                    "FAIL_ADD": "1" if "add" in failing_commands else "",
                    "PARTIAL_ADD": "1" if "partial-add" in failing_commands else "",
                    "FAIL_READ": "1" if "read" in failing_commands else "",
                    "EXTRA_STATEMENT": "1" if "unexpected-export" in failing_commands else "",
                    "FIXTURE_LOG": str(log),
                    "FIXTURE_PUBLIC_KEY": "ssh-ed25519 fixture-public",
                    "DECLARCH_FIXTURE_INSTALLER": str(installer),
                    "HOME": str(fixture / "home"),
                    "PATH": f"{bin_dir}:/usr/bin",
                    "USER": "fixture",
                },
            )
            with tempfile.NamedTemporaryFile(prefix="dotfiles-host-canary-", delete=False) as canary_file:
                canary_file.write(b"unchanged\n")
                canary = Path(canary_file.name)
            result = subprocess.run(
                [
                    "script",
                    "--quiet",
                    "--return",
                    "--command",
                    shlex.join(sandbox),
                    "/dev/null",
                ],
                text=True,
                capture_output=True,
                check=False,
                timeout=60,
            )
            try:
                self.assertEqual("unchanged\n", canary.read_text(encoding="utf-8"))
            finally:
                canary.unlink(missing_ok=True)
            commands = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
            signouts = [c for c in commands if c.startswith('op signout')]
            if signouts:
                self.assertEqual(['op signout --account my.1password.com'], signouts)
                self.assertFalse(app_signin or hostname == 'LMORACAS-M-D6L6')
                self.assertIn(self.verify, commands[:commands.index(signouts[0])])
            if real_identity:
                dest = fixture / 'home'
                config = dest / '.config/chezmoi/chezmoi.toml'
                config_text = config.read_text() if config.exists() else ''
                evidence = result.stdout + result.stderr + '\n'.join(commands) + config_text
                for token in ('fixture-session', 'fixture-caller-session', 'fixture-other-session',
                              'fixture-connect-token', 'fixture-service-token'):
                    self.assertFalse(token in evidence, 'credential appeared in output, trace, argv, or config')
                if set(failing_commands).intersection(('op', 'add', 'signin', 'read')):
                    self.assertFalse(config.exists(), 'authentication must fail before init')
                    self.assertFalse(any(c.startswith('chezmoi init ') for c in commands))
                self.assertEqual(result.returncode == 0, (dest / '.ssh/authorized_keys').exists())
                if result.returncode == 0:
                    settings = tomllib.loads(config_text)
                    self.assertIs(settings['onepassword']['prompt'], False)
                    self.assertEqual('leomc145@gmail.com', settings['data']['personalVaultSelector'])
                    self.assertEqual('fixture-label', (dest / 'fixture-label').read_text())
                    hook = 'after-hook app' if app_signin else 'after-hook manual'
                    self.assertEqual(1, commands.count(hook))
                    if signouts:
                        self.assertLess(commands.index(hook), commands.index(signouts[0]))
                    self.assertEqual('ssh-ed25519 fixture-public', (dest / '.ssh/authorized_keys').read_text().strip())
                    self.assertEqual('leomc145@gmail.com ssh-ed25519 fixture-public', (dest / '.config/git/allowed_signers').read_text().strip())
                    for field, expected in [('name', 'Leonardo Mora Castro'), ('email', 'leomc145@gmail.com'),
                                            ('signingkey', 'ssh-ed25519 fixture-public')]:
                        self.assertEqual(expected, subprocess.check_output([
                            'git', 'config', '--file', dest / '.config/git/config', '--get', f'user.{field}',
                        ], text=True).strip())
                    subprocess.run(sandbox_command(fixture, [str(bin_dir / 'chezmoi-real'), '--source', str(fixture / 'source'), 'apply'], {
                        'HOME': str(dest), 'PATH': f'{bin_dir}:/usr/bin', 'FIXTURE_PUBLIC_KEY': 'ssh-ed25519 rotated', 'APP_AUTH': '1',
                        'FIXTURE_LOG': str(log),
                    }), check=True, capture_output=True, timeout=60)
                    self.assertEqual('ssh-ed25519 rotated', (dest / '.ssh/authorized_keys').read_text().strip())
            return result, commands

    def test_non_cachyos_is_rejected_before_commands_run(self) -> None:
        result, commands = self.run_bootstrap("arch")
        self.assertNotEqual(0, result.returncode)
        self.assertEqual([], commands)
        self.assertIn("Unsupported OS", result.stdout + result.stderr)

    def test_cachyos_bootstrap_installs_declarch_and_applies_once(self) -> None:
        result, commands = self.run_bootstrap("cachyos")
        self.assertEqual(0, result.returncode, result.stderr)
        package_commands = [command for command in commands if command.startswith("paru ")]
        self.assertEqual(1, len(package_commands))
        self.assertNotIn("declarch", package_commands[0].split())
        self.assertNotIn("metapac", package_commands[0].split())
        self.assertTrue(
            any(
                command.startswith(
                    "curl -fsSL https://raw.githubusercontent.com/nixval/declarch/v0.8.2/install.sh -o "
                )
                for command in commands
            )
        )
        self.assertIn("declarch-installer 0.8.2", commands)
        apply_commands = [command for command in commands if command.startswith("chezmoi init ")]
        self.assertEqual(1, len(apply_commands))
        self.assertEqual("chezmoi init --apply --branch master LeonardoMor", apply_commands[0])

    def test_bootstrap_allows_explicit_candidate_branch(self) -> None:
        result, commands = self.run_bootstrap("cachyos", branch="validation/cachyos-reproducibility")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("chezmoi init --apply --branch validation/cachyos-reproducibility LeonardoMor", commands)

    def test_existing_checkout_is_verified_before_signin(self) -> None:
        branch = 'validation/cachyos-reproducibility'
        origin = 'https://github.com/LeonardoMor/dotfiles.git'
        for ref, remote, dirty, valid in (
            (branch, origin, False, True), ('master', origin, False, False),
            (branch, 'https://example.invalid/other.git', False, False), (branch, origin, True, False),
        ):
            with self.subTest(ref=ref, remote=remote, dirty=dirty):
                result, commands = self.run_bootstrap('cachyos', branch=branch, checkout=(ref, remote, dirty), real_identity=ref != branch)
                self.assertIn('chezmoi execute-template {{ .chezmoi.workingTree }}', commands)
                if ref != branch:
                    self.assertIn('not on the requested branch', result.stdout + result.stderr)
                self.assertEqual(valid, result.returncode == 0, result.stdout + result.stderr)
                self.assertEqual(valid, any(c.startswith('op ') for c in commands))
                self.assertEqual(valid, f'chezmoi init --apply --branch {branch} LeonardoMor' in commands)

    def test_declarch_installer_checksum_failure_is_propagated(self) -> None:
        result, commands = self.run_bootstrap("cachyos", ("sha256sum",))
        self.assertNotEqual(0, result.returncode)
        self.assertFalse(any(command.startswith("chezmoi ") for command in commands))
        self.assertNotIn("declarch-installer 0.8.2", commands)
        self.assertFalse(any(c.startswith('op ') for c in commands))

    def test_first_time_onepassword_account_is_added_and_verified(self) -> None:
        result, commands = self.run_bootstrap("cachyos", first_time_account=True, real_identity=True)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertEqual([self.add],
                         [c for c in commands if c.startswith(('op account add ', 'op signin '))])
        self.assertLess(commands.index('declarch-installer 0.8.2'), commands.index(self.discover))
        self.assertLess(commands.index(self.add), commands.index(self.verify))
        self.assertLess(commands.index(self.verify), commands.index('chezmoi init --apply --branch master LeonardoMor'))
        self.assertIn('op read --no-newline op://Private/personal_id_ed25519/public key --account aaaaaaaaaaaaaaaaaaaaaaaaaa', commands)
        self.assertIn('op read --no-newline op://Private/fixture/label --account aaaaaaaaaaaaaaaaaaaaaaaaaa', commands)
        self.assertIn('after-hook manual', commands)

    def test_work_bootstrap_skips_personal_auth(self) -> None:
        for hostname in ('LMORACAS-M-D6L6', 'LMORACAS-M-D6L6.example.invalid'):
            with self.subTest(hostname=hostname):
                result, commands = self.run_bootstrap('cachyos', hostname=hostname)
                self.assertEqual(0, result.returncode, result.stdout + result.stderr)
                self.assertIn('chezmoi init --apply --branch master LeonardoMor', commands)
                self.assertFalse(any(c.startswith('op ') for c in commands))

    def test_work_host_init_keeps_work_enrollment_and_identity(self) -> None:
        for hostname in ('LMORACAS-M-D6L6', 'LMORACAS-M-D6L6.example.invalid'):
            with self.subTest(hostname=hostname):
                self.check_work_init(hostname)

    def check_work_init(self, hostname: str) -> None:
        chezmoi = os.getenv('CHEZMOI_BIN') or shutil.which('chezmoi')
        if not chezmoi:
            self.skipTest('chezmoi required for the work init fixture')
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            (fixture / 'etc').mkdir()
            (fixture / 'etc/os-release').write_text('ID=cachyos\n')
            shutil.copy2(chezmoi, fixture / 'chezmoi')
            self.write_guest_op(fixture / 'op')
            log = fixture / 'calls'
            init = sandbox_command(fixture, ['--unshare-uts', '--hostname', hostname,
                'chezmoi', '--no-tty', '--source', '/repo', '--use-builtin-git=true', 'init',
                '--promptString', 'Full name=Work Fixture', '--promptChoice', 'External monitor profile=none'],
                {'HOME': directory, 'PATH': f'{fixture}:/usr/bin', 'FIRST_TIME': '1', 'FIXTURE_LOG': str(log)})
            result = subprocess.run(['script', '--quiet', '--return', '--command', shlex.join(init), '/dev/null'],
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            config = (fixture / '.config/chezmoi/chezmoi.toml').read_text()
            data = tomllib.loads(config)['data']
            self.assertEqual((data['name'], data['email'], data['identityAccount']),
                             ('Work Fixture', 'work@example.invalid', 'cisco'))
            self.assertEqual(log.read_text().splitlines(), ['op whoami --account cisco', 'op account list --format=json',
                'op account add --shorthand cisco --signin --raw', 'op whoami --account cisco',
                'op read --account cisco op://Employee/workKey/add more/email'])
            self.assertNotIn('fixture-session', config + result.stdout + result.stderr)

    def test_existing_account_signs_in_once_under_bash_x(self) -> None:
        result, commands = self.run_bootstrap('cachyos', real_identity=True, account_url='my.1password.com')
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertEqual([self.signin], [c for c in commands if c.startswith(('op account add ', 'op signin '))])
        self.assertIn('after-hook manual', commands)

    def test_partial_account_add_retries_signin_without_duplicate_enrollment(self) -> None:
        result, commands = self.run_bootstrap('cachyos', ('partial-add',), first_time_account=True, real_identity=True)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        before_apply = commands[:commands.index('chezmoi init --apply --branch master LeonardoMor')]
        self.assertEqual([self.add, self.signin], [c for c in commands if c.startswith(('op account add ', 'op signin '))])
        self.assertIn(self.discover, before_apply[before_apply.index(self.add) + 1:before_apply.index(self.signin)])
        self.assertLess(before_apply.index(self.signin), before_apply.index(self.verify))
        diagnostics = result.stdout + result.stderr
        self.assertLess(diagnostics.index('sign-in attempt 1 of 3'), diagnostics.index('sign-in attempt 2 of 3'))
        self.assertLess(diagnostics.index('sign-in attempt 2 of 3'), diagnostics.index('checking the personal public signing key'))

    def test_unavailable_onepassword_fails_closed(self) -> None:
        for failure in ("op", "add", "signin"):
            with self.subTest(failure=failure):
                result, commands = self.run_bootstrap("cachyos", (failure,), first_time_account=failure == 'add', real_identity=True)
                self.assertNotEqual(0, result.returncode)
                self.assertIn("1Password", result.stdout + result.stderr)
                attempts = [c for c in commands if c.startswith(('op account add ', 'op signin '))]
                self.assertEqual({'op': [], 'add': [self.add] * 3, 'signin': [self.signin] * 3}[failure], attempts)
                self.assertNotIn(self.verify, commands)

    def test_read_failure_after_success_never_reprompts(self) -> None:
        for first_time, expected in ((True, self.add), (False, self.signin)):
            with self.subTest(first_time=first_time):
                result, commands = self.run_bootstrap('cachyos', ('read',), first_time_account=first_time, real_identity=True)
                self.assertNotEqual(0, result.returncode)
                self.assertEqual([expected, self.verify], [c for c in commands if c.startswith(('op account add ', 'op signin ', 'op read '))])

    def test_unexpected_shell_output_stops_before_vault_read(self) -> None:
        result, commands = self.run_bootstrap('cachyos', ('unexpected-export',), real_identity=True)
        self.assertNotEqual(0, result.returncode)
        self.assertIn('cannot initialize the session', result.stdout + result.stderr)
        self.assertNotIn(self.verify, commands)
        self.assertEqual(1, commands.count(self.signin))

    def test_app_unlock_is_verified_without_a_manual_token(self) -> None:
        for first_time, expected in ((True, self.add), (False, self.signin)):
            with self.subTest(first_time=first_time):
                result, commands = self.run_bootstrap('cachyos', first_time_account=first_time, real_identity=True, app_signin=True)
                self.assertEqual(0, result.returncode, result.stdout + result.stderr)
                self.assertEqual([expected], [c for c in commands if c.startswith(('op account add ', 'op signin '))])
                self.assertIn('after-hook app', commands)

    def test_apply_failure_is_propagated(self) -> None:
        result, commands = self.run_bootstrap("cachyos", ("chezmoi",))
        self.assertNotEqual(0, result.returncode)
        self.assertEqual(1, sum(command.startswith("chezmoi init --apply") for command in commands))


class DocumentationTest(unittest.TestCase):
    def test_readme_describes_only_the_production_cachyos_workflow(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("minimal CachyOS", readme)
        self.assertIn("official release installer", readme)
        self.assertIn("installer SHA-256", readme)
        self.assertIn("declarch --dry-run sync", readme)
        self.assertIn("declarch info --list --scope unmanaged", readme)
        self.assertIn("dux-greeter-git", readme)
        self.assertIn("declarch sync --hooks", readme)
        self.assertEqual(2, readme.count("Missing Declarch module"))
        self.assertIn("does not remove arbitrary unmanaged packages", readme)
        self.assertNotIn("Run `chezmoi apply` right after", readme)
        self.assertNotIn("metapac", readme.lower())


if __name__ == "__main__":
    unittest.main()
