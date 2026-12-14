# Lays the add-on out the way the build workflow packs it, under tests/_work/stage, so
# the tests load exactly what ships: the manifest, the driver's Python files, every dll
# in bin and the helper. Build the binaries first (scons -s in the repository root).
#
#   python tests/build_stage.py                 stage only
#   python tests/build_stage.py out.nvda-addon  also zip it into an add-on package
import glob, os, shutil, sys, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.environ.get("BST_REPO") or os.path.dirname(HERE)
STAGE = os.environ.get("BST_STAGE") or os.path.join(HERE, "_work", "stage")
OUT = sys.argv[1] if len(sys.argv) > 1 else None

for needed in ("b32_helper.exe", "b32_wrapper.dll"):
	if not os.path.isfile(os.path.join(REPO, "bin", needed)):
		sys.exit("bin/%s is missing: build the wrapper first (scons -s)" % needed)

if os.path.isdir(STAGE):
	shutil.rmtree(STAGE)
drv = os.path.join(STAGE, "synthDrivers")
os.makedirs(drv)
shutil.copy2(os.path.join(REPO, "nvda", "manifest.ini"), STAGE)
for path in sorted(glob.glob(os.path.join(REPO, "nvda", "synthDrivers", "*.py"))):
	shutil.copy2(path, drv)
for path in sorted(glob.glob(os.path.join(REPO, "bin", "*.dll"))):
	shutil.copy2(path, drv)
shutil.copy2(os.path.join(REPO, "bin", "b32_helper.exe"), drv)

if OUT:
	if os.path.exists(OUT):
		os.remove(OUT)
	with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
		z.write(os.path.join(STAGE, "manifest.ini"), "manifest.ini")
		for name in sorted(os.listdir(drv)):
			z.write(os.path.join(drv, name), "synthDrivers/" + name)
	print("wrote", OUT)
else:
	print("staged", len(os.listdir(drv)), "files in", drv)
