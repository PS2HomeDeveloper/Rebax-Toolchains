import os, re, shutil, subprocess, sys

REPO = "https://github.com/glampert/oxide-vcl.git"
COMMIT = "040cd542515c9c877b13c937c7afe3e0d1297421"
RUST = "1.97.0"
TOOLS = ("oxide-vcl", "oxide-vusl")
TARGETS = {
    "linux-x86_64": ("x86_64-unknown-linux-gnu", "linux"),
    "linux-arm64": ("aarch64-unknown-linux-gnu", "linux"),
    "linux-x86": ("i686-unknown-linux-gnu", "linux"),
    "linux-arm": ("armv7-unknown-linux-gnueabihf", "linux"),
    "macos-x86_64": ("x86_64-apple-darwin", "macos"),
    "macos-arm64": ("aarch64-apple-darwin", "macos"),
    "windows-x86_64": ("x86_64-pc-windows-gnullvm", "windows"),
    "windows-x86": ("i686-pc-windows-gnullvm", "windows"),
    "windows-arm64": ("aarch64-pc-windows-gnullvm", "windows"),
    "android-arm64-v8a": ("aarch64-linux-android", "android"),
    "android-armeabi-v7a": ("armv7-linux-androideabi", "android"),
    "android-x86": ("i686-linux-android", "android"),
    "android-x86_64": ("x86_64-linux-android", "android"),
}
RUNTIME_DLLS = re.compile(r"(?i)^(libunwind|libc\+\+|libgcc|libstdc\+\+|libwinpthread)")


def run(cmd, cwd=None, env=None):
    print("+ " + " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True, cwd=cwd, env=env)


def output(cmd, cwd=None):
    return subprocess.run(cmd, check=True, cwd=cwd, capture_output=True, text=True).stdout.strip()


def fetch(dest):
    if os.path.exists(dest):
        shutil.rmtree(dest)
    os.makedirs(dest)
    run(["git", "init", "-q"], cwd=dest)
    run(["git", "remote", "add", "origin", REPO], cwd=dest)
    run(["git", "fetch", "--depth", "1", "origin", COMMIT], cwd=dest)
    run(["git", "checkout", "-q", "FETCH_HEAD"], cwd=dest)
    return output(["git", "show", "-s", "--format=%ct"], dest)


def ensure_rust(triple, host_triple):
    cargo_bin = os.path.join(os.path.expanduser("~"), ".cargo", "bin")
    os.environ["PATH"] = os.pathsep.join([cargo_bin, os.environ.get("PATH", "")])
    if shutil.which("rustup") is None:
        script = "curl --proto '=https' --tlsv1.2 -fsSL https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain none"
        if host_triple:
            script += " --default-host " + host_triple
        run(["bash", "-c", script])
    run(["rustup", "toolchain", "install", RUST, "--profile", "minimal", "--target", triple])


def linker_variable(triple):
    return "CARGO_TARGET_%s_LINKER" % triple.upper().replace("-", "_")


def check_windows_imports(path, readobj):
    if not readobj:
        return
    text = output([readobj, "--coff-imports", path])
    bad = sorted({m for m in re.findall(r"(?m)^\s*Name:\s*(\S+\.dll)\s*$", text) if RUNTIME_DLLS.match(m)})
    if bad:
        sys.exit("%s needs runtime libraries that are not part of Windows: %s" % (path, ", ".join(bad)))


def build(host_id, ps2dev, work, linker=None, readobj=None):
    if host_id not in TARGETS:
        print("Oxide VCL: no Rust target exists for %s, the tools are not included" % host_id, flush=True)
        return "oxide-vcl not included for %s (no Rust target)" % host_id
    triple, kind = TARGETS[host_id]
    src = os.path.abspath(os.path.join(work, "oxide-vcl"))
    epoch = fetch(src)
    ensure_rust(triple, "i686-unknown-linux-gnu" if host_id == "linux-x86" else None)

    flags = []
    env = dict(os.environ)
    env["RUSTUP_TOOLCHAIN"] = RUST
    env["SOURCE_DATE_EPOCH"] = epoch
    env["CARGO_PROFILE_RELEASE_STRIP"] = "symbols"
    if kind == "linux":
        flags += ["-C", "target-feature=+crt-static"]
    elif kind == "android":
        flags += ["-C", "link-arg=-Wl,-z,max-page-size=16384"]
    elif kind == "windows":
        flags += ["-C", "target-feature=+crt-static", "-C", "link-arg=-static"]
    if linker:
        env[linker_variable(triple)] = linker
    env["CARGO_ENCODED_RUSTFLAGS"] = "\x1f".join(flags)

    run(["cargo", "build", "--release", "--locked", "--target", triple, "-p", TOOLS[0], "-p", TOOLS[1]],
        cwd=src, env=env)

    dest = os.path.join(ps2dev, "dvp", "bin")
    os.makedirs(dest, exist_ok=True)
    suffix = ".exe" if kind == "windows" else ""
    for name in TOOLS:
        built = os.path.join(src, "target", triple, "release", name + suffix)
        if not os.path.isfile(built):
            sys.exit("missing build result: " + built)
        target = os.path.join(dest, name + suffix)
        shutil.copyfile(built, target)
        os.chmod(target, 0o755)
        if kind == "windows":
            check_windows_imports(target, readobj)
    return "oxide-vcl %s %s (rust %s, %s)" % (REPO, COMMIT, RUST, triple)
