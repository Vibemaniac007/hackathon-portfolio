"""Build a small standalone demo APK using local official Android tools and JDK 11+."""
from pathlib import Path
import hashlib
import shutil
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'android-companion'
TOOLS = ROOT / 'tools/android-build/android-14'
PLATFORM = ROOT / 'tools/android-build/android-34/android.jar'
BUILD = APP / 'build'
OUT = ROOT / 'output/apk'


def run(*args):
    subprocess.run([str(a) for a in args], check=True, cwd=ROOT)


def main():
    for d in (BUILD/'classes', BUILD/'dex', BUILD/'generated'):
        if d.exists(): shutil.rmtree(d)
    for d in (BUILD/'classes', BUILD/'dex', OUT):
        d.mkdir(parents=True, exist_ok=True)
    generated = BUILD/'generated'
    generated.mkdir(parents=True, exist_ok=True)
    for source in sorted((APP/'aidl').rglob('*.aidl')):
        run(TOOLS/'aidl', '-I'+str(APP/'aidl'), '-p'+str(PLATFORM.parent/'framework.aidl'), '-o'+str(generated), source)
    run('javac', '-encoding', 'UTF-8', '--release', '8', '-classpath', PLATFORM,
        '-d', BUILD/'classes', *sorted((APP/'src').rglob('*.java')), *sorted(generated.rglob('*.java')))
    run('jar', 'cf', BUILD/'classes.jar', '-C', BUILD/'classes', '.')
    run(TOOLS/'d8', '--lib', PLATFORM, '--min-api', '23', '--output', BUILD/'dex', BUILD/'classes.jar')
    unsigned = BUILD/'unsigned.apk'
    run(TOOLS/'aapt', 'package', '-f', '-M', APP/'AndroidManifest.xml', '-I', PLATFORM, '-F', unsigned)
    with zipfile.ZipFile(unsigned, 'a', zipfile.ZIP_DEFLATED) as z:
        for dex in (BUILD/'dex').glob('*.dex'):
            z.write(dex, dex.name)
    aligned = BUILD/'aligned.apk'
    run(TOOLS/'zipalign', '-f', '4', unsigned, aligned)
    key = ROOT/'data/integration/android-demo.keystore'
    key.parent.mkdir(parents=True, exist_ok=True)
    if not key.exists():
        run('keytool', '-genkeypair', '-keystore', key, '-storepass', 'android', '-keypass', 'android',
            '-alias', 'patient-demo', '-keyalg', 'RSA', '-keysize', '2048', '-validity', '3650',
            '-dname', 'CN=Patient Companion Hackathon Demo', '-noprompt')
    key.chmod(0o600)
    apk = OUT/'Patient-Companion-Demo.apk'
    run(TOOLS/'apksigner', 'sign', '--ks', key, '--ks-key-alias', 'patient-demo',
        '--ks-pass', 'pass:android', '--key-pass', 'pass:android', '--out', apk, aligned)
    run(TOOLS/'apksigner', 'verify', '--verbose', apk)
    run(TOOLS/'zipalign', '-c', '4', apk)
    digest = hashlib.sha256(apk.read_bytes()).hexdigest()
    (OUT/'SHA256SUMS.txt').write_text(f'{digest}  {apk.name}\n')
    print(f'APK: {apk}\nSHA256: {digest}')

if __name__ == '__main__':
    main()
