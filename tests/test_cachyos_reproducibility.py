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
BOOTSTRAP = ROOT / ".bootstrap/bootstrap.sh"
HOME_SOURCE = ROOT / "home"
GENV = HOME_SOURCE / ".externally_modified/genv"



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

    def test_genv_source_layout(self) -> None:
        self.assertEqual({"genv.json", "modules/all.json", "modules/cachyos.json"},
                         {str(path.relative_to(GENV)) for path in GENV.rglob("*") if path.is_file()})
        root = json.loads((GENV / "genv.json").read_text())
        self.assertEqual("10", root["schemaVersion"])
        self.assertEqual({g: f"modules/{g}.json" for g in ("all", "cachyos")}, root["modules"])
        self.assertCountEqual(["all", "cachyos"], root["targets"]["arch"]["useModules"])
        self.assertFalse(root["targets"]["arch"].get("packages") or root.get("defaults", {}).get("packages"))
        for retired in ("dot_config/declarch", ".externally_modified/declarch", "exact_bin/executable_declarch-commit"):
            self.assertFalse((HOME_SOURCE / retired).exists(), retired)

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
        names = []
        logical_ids = []
        for group in ("all", "cachyos"):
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
                expected["paru"].append("obsidian")
                expected["paru"].sort()
            else:
                for retired, successor in (("dsearch-bin", "dux-search-bin"), ("greetd-dms-greeter-git", "dux-greeter-git")):
                    expected["paru"].remove(retired)
                    expected["paru"].append(successor)
                expected["paru"].sort()
            module = json.loads((GENV / f"modules/{group}.json").read_text())
            self.assertEqual("10", module["schemaVersion"])
            arch = module.get("targets", {}).get("arch", {})
            actual = {}
            for package in arch.get("packages", module.get("defaults", {}).get("packages", [])):
                manager, logical = package["prefer"], package["id"]
                native = package.get("managers", {}).get(manager, logical)
                self.assertFalse(set(package.get("managers", {})) - {manager}, package)
                self.assertIsInstance(logical, str)
                self.assertTrue(logical)
                actual.setdefault(manager, []).append(native)
                logical_ids.append(logical)
                names.append(native)
            self.assertEqual(expected, {m: sorted(v) for m, v in actual.items()}, group)
            counts = {manager: len(packages) for manager, packages in actual.items()}
            self.assertEqual({"paru": 251, "npm": 6, "pipx": 1, "uv": 1} if group == "all" else {"paru": 255}, counts)
        self.assertEqual(len(names), len(set(names)), "duplicate native name across groups/providers")
        self.assertEqual(len(logical_ids), len({p.casefold() for p in logical_ids}), "duplicate GENV ID")

    def test_rendered_backend_phase_sets_up_node_and_propagates_failure(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            home = fixture / "home"
            shutil.copy2(os.environ["CHEZMOI_BIN"], fixture / "chezmoi")
            write_fixture_utils(home)
            settings = fixture / "chezmoi.toml"
            env = {"HOME": str(home), "PATH": "/usr/bin"}

            def run(*args):
                return subprocess.run(sandbox_command(fixture, list(args), env), capture_output=True, text=True)

            phase = fixture / "backends.sh"
            for osid in ("linux-arch", "linux-cachyos"):
                settings.write_text(f'[data]\nosid="{osid}"\n')
                for name in ("00install-backends", "01install-packages"):
                    render = run(str(fixture / "chezmoi"), "--source", "/repo/home", "--config", str(settings),
                                 "execute-template", "--file", f"/repo/home/.chezmoiscripts/run_once_after_{name}.sh.tmpl")
                    self.assertEqual(0, render.returncode, render.stderr)
                    if osid != "linux-cachyos":
                        self.assertFalse(render.stdout.strip())
                    elif name.startswith("00"):
                        phase.write_text(render.stdout)
            (home / ".profile").touch()
            self.assertNotEqual(0, run("bash", str(phase)).returncode)
            (home / ".profile").write_text('nvm() { echo "$*" >>"$HOME/nvm-calls"; return "${NVM_STATUS:-0}"; }\n')
            env["NVM_STATUS"] = "77"
            self.assertNotEqual(0, run("bash", str(phase)).returncode)
            env["NVM_STATUS"] = "0"
            (home / "nvm-calls").unlink()
            result = run("bash", str(phase))
            self.assertEqual(0, result.returncode, result.stderr)
            calls = (home / "nvm-calls").read_text().splitlines()
            self.assertEqual(["install --lts=krypton", "use --lts=krypton", "alias default lts/krypton"], calls)

    def test_fresh_native_uv_install_and_login_path(self) -> None:
        import zipfile

        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            home = fixture / "home"
            config = home / ".config/genv"
            config.mkdir(parents=True)
            source = fixture / "source with spaces"
            shutil.copytree(GENV, source)
            (config / "genv.json").symlink_to(source / "genv.json")
            bin_dir = fixture / "bin"
            bin_dir.mkdir()
            for name in ("sh", "bash", "env", "cat", "cut", "grep", "mkdir", "mv", "realpath", "python", "sha256sum", "uname"):
                (bin_dir / name).symlink_to(f"/usr/bin/{name}")
            shutil.copy2(os.environ["GENV_BIN"], fixture / "real-genv")
            genv_calls = home / "genv-calls"
            (bin_dir / "genv").write_text('#!/usr/bin/python\nimport json,os,sys\n'
                                          f'with open({str(genv_calls)!r}, "a") as f: print(json.dumps(sys.argv[1:]), file=f)\n'
                                          f'os.execv({str(fixture / "real-genv")!r}, sys.argv)\n')
            (bin_dir / "genv").chmod(0o755)
            shutil.copy2(os.environ["CHEZMOI_BIN"], bin_dir / "chezmoi")
            uv = shutil.which("uv")
            if uv is None:
                self.fail("uv required for the offline native login-PATH fixture")
            shutil.copy2(uv, fixture / "offline-uv")
            write_fixture_utils(home)
            packages = {}
            for group in ("all", "cachyos"):
                module = json.loads((source / f"modules/{group}.json").read_text())
                for p in module["defaults"]["packages"]:
                    m = p["prefer"]
                    packages.setdefault(m, []).append(p.get("managers", {}).get(m, p["id"]))
            (home / "arch").write_text("".join(f"{p} 1\n" for p in [*packages["paru"], "outside-tool"]))
            (home / "npm.json").write_text(json.dumps({"dependencies": {p: {"version": "1"} for p in packages["npm"]}}))
            prefix = home / ".nvm/versions/node/v24.24.0"
            (prefix / "bin").mkdir(parents=True)
            for name, body in {
                "paru": '[[ $1 == -Q ]] && grep -Fx -- "$2 1" "$HOME/arch"',
                "pacman": '''case "$*" in -Qq|-Qqe) cut -d' ' -f1 "$HOME/arch";; -Q) cat "$HOME/arch";;
                    '-Q genv') echo 'genv 4.7.6-1';; "-Qqo ${0%/*}/genv") echo genv;; *) exit 2;; esac''',
                "node": "echo v24.24.0",
                "npm": '''case "$*" in 'prefix -g'|'prefix --global') echo "${NVM_BIN%/bin}";;
                    list*) cat "$HOME/npm.json";; 'install --global npm') :;; *) exit 2;; esac''',
                "pipx": '''case "$*" in
                    'install vdf2json') [[ ! $FAIL_PIPX ]] && : >"$HOME/pipx-installed";;
                    'list --short') [[ ! -f $HOME/pipx-installed || $FAIL_PIPX ]] || echo 'vdf2json 1';;
                    'list --json') if [[ -f $HOME/pipx-installed && ! $FAIL_PIPX ]]; then
                        echo '{"venvs":{"vdf2json":{"metadata":{"main_package":{"package":"vdf2json","package_version":"1"}}}}}'
                    else echo '{"venvs":{}}'; fi;; *) exit 2;; esac''',
                "git": "exit 98", "genv-commit": "exit 98",
                "uv": '''case "$*" in 'tool dir') cat "$HOME/uv-dir";; 'tool list'*)
                    [[ ! -e $HOME/.local/bin/libtmux-mcp ]] || cat "$HOME/uv-list";; 'tool install libtmux-mcp')
                    mv "$HOME/saved-entry" "$HOME/.local/bin/libtmux-mcp";; *) exit 2;; esac''',
            }.items():
                path = (prefix / "bin" if name in {"node", "npm"} else bin_dir) / name
                path.write_text(f'#!/bin/bash\nprintf "%s\\n" "{name} $*" >>"$HOME/manager-calls"\n' + body + "\n")
                path.chmod(0o755)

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

            # Prepare the actual uv-owned entry point offline; GENV only sees the synthetic uv above.
            installed = run(str(fixture / "offline-uv"), "tool", "install", "libtmux-mcp")
            self.assertEqual(0, installed.returncode, installed.stderr)
            for args, output in [(["tool", "dir"], "uv-dir"), (["tool", "list", "--color", "never"], "uv-list")]:
                result = run(str(fixture / "offline-uv"), *args)
                self.assertEqual(0, result.returncode, result.stderr)
                (home / output).write_text(result.stdout)
            self.assertIn("libtmux-mcp v1.0", (home / "uv-list").read_text().splitlines())
            (home / ".local/bin/libtmux-mcp").rename(home / "saved-entry")
            (fixture / "etc").mkdir()
            (fixture / "etc/os-release").write_text("ID=cachyos\nID_LIKE=arch\n")
            settings = fixture / "chezmoi.toml"
            settings.write_text('[data]\nosid="linux-cachyos"\nworkHost="not-this-fixture"\n' +
                                "".join(f'xdg{k}="{home}/{v}"\n' for k, v in [("ConfigHome", ".config"),
                                        ("DataHome", ".local/share"), ("CacheHome", ".cache"), ("StateHome", ".local/state"),
                                        ("DataDirs", ".local/share"), ("ConfigDirs", ".config")]))
            phase = ".chezmoiscripts/run_once_after_01install-packages.sh.tmpl"
            for template, target in [(phase, "packages.sh"), ("dot_profile.tmpl", ".profile"), ("dot_bash_profile.tmpl", ".bash_profile")]:
                render = run("chezmoi", "--config", str(settings), "--source", "/repo/home", "--destination", str(home),
                             "execute-template", "--file", f"/repo/home/{template}")
                self.assertEqual(0, render.returncode, render.stderr)
                (home / target).write_text(render.stdout)
            with (home / ".profile").open("a") as profile:
                profile.write(f'\nexport NVM_BIN="{prefix}/bin"\nexport PATH="$NVM_BIN:$PATH"\n')
            rc = {home / name: (home / name).read_bytes() for name in (".profile", ".bash_profile")}
            for name in (".bashrc", ".zshrc"):
                path = home / name
                rc[path] = b"# user-owned\n"
                path.write_bytes(rc[path])
            phase = str(home / "packages.sh")
            calls = home / "manager-calls"
            # A manager cannot silently fall back to Pacman. Do not rely on a host PATH lacking npm or uv.
            for manager in (prefix / "bin/npm", bin_dir / "pipx", bin_dir / "uv", bin_dir / "paru"):
                with self.subTest(absent=manager.name):
                    disabled = manager.with_suffix(".disabled")
                    manager.rename(disabled)
                    failure = run("bash", phase)
                    disabled.rename(manager)
                    self.assertNotEqual(0, failure.returncode)
                    self.assertIn(manager.name, failure.stderr)
                    self.assertFalse(genv_calls.exists(), "missing preferred manager must stop before GENV")
                    self.assertFalse((home / ".local/state/genv/genv.lock.json").exists())
                    self.assertNotRegex(calls.read_text() if calls.exists() else "", r"(?m)^(?:paru|pacman) -S")
            module = source / "modules/cachyos.json"
            hidden = module.with_suffix(".absent")
            module.rename(hidden)
            failure = run("bash", phase)
            self.assertNotEqual(0, failure.returncode)
            self.assertFalse((home / ".local/state/genv/genv.lock.json").exists())
            hidden.rename(module)
            genv_calls.unlink(missing_ok=True)
            result = run("bash", phase)
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            wet = [argv for line in genv_calls.read_text().splitlines() if (argv := json.loads(line))[0] == "apply" and "--dry-run" not in argv]
            self.assertEqual(1, len(wet))
            args = wet[0]
            for option, value in (("--file", source / "genv.json"), ("--target", "arch"),
                                  ("--state-dir", home / ".local/state/genv"), ("--timeout", "30m")):
                self.assertIn(option, args)
                self.assertEqual(str(value), args[args.index(option) + 1])
            self.assertTrue({"--no-hooks", "--yes", "--strict"}.issubset(args), args)
            self.assertIn("uv tool install libtmux-mcp", calls.read_text().splitlines())
            self.assertIn("pipx install vdf2json", calls.read_text().splitlines())
            self.assertNotRegex(calls.read_text(), r"(?m)^(?:git|genv-commit) ")
            self.assertTrue((home / ".local/state/genv/genv.lock.json").is_file())
            self.assertFalse((source / "genv.lock.json").exists())
            self.assertEqual(rc, {p: p.read_bytes() for p in rc})
            login = run("bash", "-lc", "command -v libtmux-mcp && libtmux-mcp")
            self.assertEqual(0, login.returncode, login.stderr)
            self.assertEqual([str(home / ".local/bin/libtmux-mcp"), "offline fixture"], login.stdout.splitlines())

            env.update(FAIL_PIPX="1", XDG_STATE_HOME=str(fixture / "failed state"))
            calls.unlink()
            failed = run("bash", phase)
            self.assertNotEqual(0, failed.returncode)
            self.assertIn("pipx install vdf2json", calls.read_text().splitlines())
            del env["FAIL_PIPX"], env["XDG_STATE_HOME"]

            # A clean state plan must not hide a wrong native inventory or shadowed executable.
            for manager, query, body, missing in [
                ("pacman", "-Qq", 'cut -d" " -f1 "$HOME/arch" | grep -vx sunshine', "paru:sunshine"),
                ("npm", "list -g --json --depth=0", "echo '{\"dependencies\":{}}'", "npm:bash-language-server"),
                ("pipx", "list --short", 'echo "libtmux-mcp 1"', "pipx:vdf2json"),
                ("uv", "tool list --color never", 'echo "other-tool v1"; echo "- libtmux-mcp"', "uv:libtmux-mcp"),
            ]:
                with self.subTest(manager=manager):
                    path = (prefix / "bin" if manager == "npm" else bin_dir) / manager
                    original = path.with_suffix(".original")
                    path.rename(original)
                    path.write_text(f'#!/bin/bash\nif [[ $* == {shlex.quote(query)} ]]; then {body}; exit; fi\n'
                                    f'exec "{original}" "$@"\n')
                    path.chmod(0o755)
                    try:
                        result = run("bash", str(home / "packages.sh"))
                    finally:
                        original.replace(path)
                    self.assertNotEqual(0, result.returncode, result.stdout + result.stderr)
                    self.assertIn(missing, result.stdout + result.stderr)
            shadow = home / "bin/libtmux-mcp"
            shadow.symlink_to("/usr/bin/true")
            result = run("bash", str(home / "packages.sh"))
            self.assertNotEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertIn("login PATH", result.stderr)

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

    def test_explicit_checkpoint_only_commits_owned_declarations(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            home = fixture / "home"
            repository = home / ".local/share/chezmoi"
            source = repository / "home"
            bin_dir = fixture / "bin"
            bin_dir.mkdir()
            shutil.copy2(os.environ["CHEZMOI_BIN"], bin_dir / "chezmoi")
            for name in (".chezmoiignore", ".chezmoiremove", ".chezmoitemplates/utils", "exact_bin/utils.sh.tmpl",
                         "exact_bin/executable_genv-commit", "dot_config/genv/symlink_genv.json.tmpl"):
                dest = source / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(HOME_SOURCE / name, dest)
            shutil.copy2(ROOT / ".chezmoiroot", repository / ".chezmoiroot")
            tracked = source / ".externally_modified/genv"
            shutil.copytree(GENV, tracked)
            config = home / ".config/chezmoi/chezmoi.toml"
            config.parent.mkdir(parents=True)
            settings = '[data]\nworkHost="fixture-work"\nosid="linux-cachyos"\n'
            config.write_text(settings)
            env = {"HOME": str(home), "PATH": f"{home}/bin:{bin_dir}:/usr/bin", "GIT_CONFIG_NOSYSTEM": "1",
                   "GIT_CONFIG_GLOBAL": "/dev/null", "XDG_CONFIG_HOME": str(home / ".config")}

            def run(*args, check=True):
                return subprocess.run(sandbox_command(fixture, list(args), env), text=True, capture_output=True,
                                      timeout=30, check=check)

            def git(*args):
                return run("git", "-C", str(repository), *args).stdout.rstrip("\n")

            remote = fixture / "remote.git"
            run("git", "init", "--bare", "-q", str(remote))
            git("init", "-q", "-b", "fixture")
            git("config", "user.name", "Fixture")
            git("config", "user.email", "fixture@example.invalid")
            git("add", ".")
            git("commit", "-qm", "baseline")
            git("remote", "add", "origin", str(remote))
            git("push", "-qu", "origin", "fixture")
            baseline = git("rev-parse", "HEAD")
            run("chezmoi", "apply")
            link = home / ".config/genv/genv.json"
            self.assertTrue(link.is_symlink())
            self.assertEqual(tracked / "genv.json", link.resolve())
            self.assertFalse((home / ".externally_modified").exists())
            self.assertEqual(baseline, git("rev-parse", "HEAD"))
            self.assertEqual(baseline, run("git", "--git-dir", str(remote), "rev-parse", "refs/heads/fixture").stdout.strip())
            (repository / "unrelated").touch()
            (repository / "untracked").touch()
            git("add", "unrelated")
            (tracked / "genv.lock.json").write_text("{}\n")
            files = [tracked / name for name in ("genv.json", "modules/all.json", "modules/cachyos.json")]
            for path in files:
                with path.open("a") as stream:
                    stream.write("\n")
            run("chezmoi", "apply")
            self.assertEqual(baseline, git("rev-parse", "HEAD"))
            self.assertEqual(baseline, run("git", "--git-dir", str(remote), "rev-parse", "refs/heads/fixture").stdout.strip())
            settings += '[git]\nautoAdd=true\nautoCommit=true\nautoPush=true\n'
            config.write_text(settings)
            real_chezmoi = bin_dir / "chezmoi-real"
            (bin_dir / "chezmoi").rename(real_chezmoi)
            for response in ("exit 23", "printf /outside"):
                (bin_dir / "chezmoi").write_text(f'#!/bin/bash\nif [[ $1 == source-path ]]; then {response}; exit; fi\n'
                                                 'exec "${0%/*}/chezmoi-real" "$@"\n')
                (bin_dir / "chezmoi").chmod(0o755)
                self.assertNotEqual(0, run("genv-commit", check=False).returncode)
                self.assertEqual(baseline, git("rev-parse", "HEAD"))
            real_chezmoi.replace(bin_dir / "chezmoi")
            marker = repository / ".git/MERGE_HEAD"
            marker.write_text(baseline + "\n")
            self.assertNotEqual(0, run("genv-commit", check=False).returncode)
            marker.unlink()
            git("config", "commit.gpgsign", "true")
            git("config", "gpg.program", "/usr/bin/false")
            self.assertNotEqual(0, run("genv-commit", check=False).returncode)
            self.assertEqual(baseline, git("rev-parse", "HEAD"))
            git("config", "--unset", "commit.gpgsign")
            # Verify the helper signs even without a user-wide signing default.
            etc = fixture / "etc"
            etc.mkdir()
            (etc / "passwd").write_text(f"fixture:x:{os.getuid()}:{os.getgid()}::{home}:/bin/bash\n")
            key = fixture / "fixture-signing-key"
            run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "fixture", "-f", str(key))
            signers = fixture / "allowed-signers"
            signers.write_text("fixture@example.invalid " + key.with_suffix(".pub").read_text())
            git("config", "gpg.format", "ssh")
            git("config", "user.signingkey", str(key))
            git("config", "gpg.ssh.allowedSignersFile", str(signers))
            virt = bin_dir / "systemd-detect-virt"
            for body in ("echo kvm", "exit 127", "echo none; exit 0"):
                virt.write_text(f"#!/bin/bash\n{body}\n")
                virt.chmod(0o755)
                self.assertNotEqual(0, run("genv-commit", "--push", check=False).returncode)
                self.assertEqual(baseline, git("rev-parse", "HEAD"))
            run("genv-commit")
            self.assertEqual(baseline, run("git", "--git-dir", str(remote), "rev-parse", "refs/heads/fixture").stdout.strip())
            head = git("rev-parse", "HEAD")
            self.assertNotEqual(baseline, head)
            self.assertEqual(0, run("git", "-C", str(repository), "verify-commit", head, check=False).returncode)
            self.assertCountEqual([str(p.relative_to(repository)) for p in files],
                                  git("show", "--pretty=", "--name-only", "HEAD").splitlines())
            self.assertEqual("unrelated", git("diff", "--cached", "--name-only"))
            self.assertEqual("?? untracked", git("status", "--porcelain", "--", "untracked"))
            self.assertEqual("", git("ls-files", "--", str(tracked / "genv.lock.json")))
            virt.write_text("#!/bin/bash\necho none; exit 1\n")
            git("remote", "set-url", "origin", str(fixture / "missing.git"))
            self.assertNotEqual(0, run("genv-commit", "--push", check=False).returncode)
            git("remote", "set-url", "origin", str(remote))
            run("genv-commit", "--push")
            self.assertEqual(head, git("rev-parse", "HEAD"))
            self.assertEqual(head, run("git", "--git-dir", str(remote), "rev-parse", "refs/heads/fixture").stdout.strip())
            self.assertEqual(settings, config.read_text())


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
        self.assertNotIn(".config/alacritty", removed)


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
        existing_genv: str | None = None,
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
                    + ('if [[ " $* " == *" aur/genv-bin "* ]]; then\n'
                       '  [[ ! $FAIL_GENV_INSTALL ]] || exit 67\n'
                       '  cp "$FIXTURE_GENV" "${0%/*}/genv" || exit 68\nfi\n' if command == 'paru' else '')
                    + f"exit {1 if command in failing_commands else 0}\n",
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

            payload = fixture / "fixture-genv"
            payload.write_text('#!/bin/bash\nprintf "genv %s\\n" "$*" >>"$FIXTURE_LOG"\n'
                               '[[ $1 == --version || $1 == version ]] || exit 97\n'
                               'printf "%s\\n" "${FIXTURE_GENV_VERSION}" "commit: c209878469e7df1d81907b29d3bec2adcec8eca0"\n')
            payload.chmod(0o755)
            if existing_genv is not None:
                shutil.copy2(payload, bin_dir / "genv")
            (bin_dir / 'cachyos-rate-mirrors').symlink_to('/usr/bin/true')
            (bin_dir / 'sudo').write_text(
                '#!/bin/bash\nprintf "sudo %s\\n" "$*" >>"$FIXTURE_LOG"\n'
                '[[ $# == 1 && $1 == cachyos-rate-mirrors ]] || exit 95\n'
                'exec "${0%/*}/cachyos-rate-mirrors"\n')
            (bin_dir / "pacman").write_text(
                '#!/bin/bash\nprintf "pacman %s\\n" "$*" >>"$FIXTURE_LOG"\n'
                'case $1 in\n  -Qqo|-Qoq) [[ $2 == "${0%/*}/genv" && -x $2 && $FIXTURE_OWNER ]] && '
                'printf "%s\\n" "$FIXTURE_OWNER" ;;\n'
                '  -Qo) [[ $2 == "${0%/*}/genv" && -x $2 && $FIXTURE_OWNER ]] && '
                'printf "%s is owned by %s 4.7.6-1\\n" "$2" "$FIXTURE_OWNER" ;;\n'
                '  -Q) [[ $2 == "$FIXTURE_OWNER" ]] && printf "%s %s\\n" "$2" "$FIXTURE_PKG_VERSION" ;;\n'
                '  -Qkk) [[ $2 == "$FIXTURE_OWNER" && ! $FAIL_INTEGRITY ]] && printf "%s: 3 total files, 0 altered files\\n" "$2" ;;\n'
                '  *) exit 95 ;;\nesac\n')
            for name in ("curl", "wget"):
                (bin_dir / name).write_text(f'#!/bin/bash\nprintf "{name} %s\\n" "$*" >>"$FIXTURE_LOG"\nexit 96\n')
            for name in ("curl", "wget", "pacman", "sudo"):
                (bin_dir / name).chmod(0o755)
            rc = {fixture / "home" / name: b"# user-owned startup file\n" for name in (".profile", ".bashrc", ".zshrc")}
            for path, data in rc.items():
                path.write_bytes(data)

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
                    "FIXTURE_GENV": str(payload), "FIXTURE_OWNER": "genv-bin" if existing_genv is None else existing_genv,
                    "FIXTURE_GENV_VERSION": "genv 4.7.60" if "version" in failing_commands else "genv 4.7.6",
                    "FIXTURE_PKG_VERSION": "4.7.60-1" if "package-version" in failing_commands else "4.7.6-1",
                    "FAIL_INTEGRITY": "1" if "integrity" in failing_commands else "",
                    "FAIL_GENV_INSTALL": "1" if "genv-install" in failing_commands else "",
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
            self.assertEqual(rc, {path: path.read_bytes() for path in rc})
            commands = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
            self.assertFalse(any(c.startswith(("curl ", "wget ")) for c in commands), commands)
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
        for os_id in ('arch', 'cachyos-test'):
            with self.subTest(os_id=os_id):
                result, commands = self.run_bootstrap(os_id)
                self.assertNotEqual(0, result.returncode)
                self.assertEqual([], commands)
                self.assertIn("Unsupported OS", result.stdout + result.stderr)

    def test_cachyos_bootstrap_installs_pinned_genv_and_applies_once(self) -> None:
        result, commands = self.run_bootstrap("cachyos")
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertEqual('sudo cachyos-rate-mirrors', commands[0])
        package_commands = [c for c in commands if c.startswith("paru ")]
        installs = [c for c in package_commands if "aur/genv-bin" in c.split()]
        self.assertEqual(1, len(installs))
        self.assertFalse(any({"genv", "declarch", "metapac"} & set(c.split()) for c in package_commands))
        owner = next(i for i, c in enumerate(commands) if c.startswith("pacman -Qqo "))
        self.assertLess(commands.index(installs[0]), owner)
        check = commands.index("pacman -Qkk genv-bin")
        self.assertLess(owner, check)
        self.assertLess(check, commands.index("genv version"))
        self.assertLess(commands.index("genv version"), commands.index(self.discover))
        self.assertEqual(["chezmoi init --apply --branch master LeonardoMor"],
                         [c for c in commands if c.startswith("chezmoi init ")])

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

    def test_genv_install_or_identity_failure_stops_before_auth_and_apply(self) -> None:
        for failure, owner in (("genv-install", None), ("integrity", None), ("integrity", "genv"), ("version", None),
                               ("package-version", "genv"), ("", ""), ("", "other-genv")):
            with self.subTest(failure=failure, owner=owner):
                result, commands = self.run_bootstrap("cachyos", (failure,), existing_genv=owner)
                self.assertNotEqual(0, result.returncode)
                self.assertFalse(any(c.startswith(("op ", "chezmoi ")) for c in commands))
                self.assertEqual(failure == "version", "genv version" in commands)
                if failure == "genv-install":
                    self.assertTrue(any(c.startswith("paru ") and "aur/genv-bin" in c.split() for c in commands))

    def test_existing_compatible_source_package_is_accepted(self) -> None:
        result, commands = self.run_bootstrap("cachyos", existing_genv="genv")
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertFalse(any(c.startswith("paru ") and "aur/genv-bin" in c.split() for c in commands))
        self.assertLess(commands.index("pacman -Qkk genv"), commands.index("genv version"))
        self.assertIn("chezmoi init --apply --branch master LeonardoMor", commands)

    def test_first_time_onepassword_account_is_added_and_verified(self) -> None:
        result, commands = self.run_bootstrap("cachyos", first_time_account=True, real_identity=True)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertEqual([self.add],
                         [c for c in commands if c.startswith(('op account add ', 'op signin '))])
        self.assertLess(next(i for i, c in enumerate(commands) if c.startswith("pacman -Qqo ")), commands.index(self.discover))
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
        self.assertIn("4.7.6", readme)
        self.assertIn("genv-bin", readme)
        self.assertRegex(readme, r"(?m)^genv apply .*--dry-run")
        for term in ("--target arch", "--file", "--state-dir", "--no-hooks", "--strict", "dux-greeter-git"):
            self.assertIn(term, readme)
        self.assertNotIn("Run `chezmoi apply` right after", readme)
        self.assertNotRegex(readme, r"(?im)^\s*(?:metapac|declarch) ")


if __name__ == "__main__":
    unittest.main()
