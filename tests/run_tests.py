# Runs every test and prints one line per run.
#
#   python tests/run_tests.py            everything, with the Python that runs this
#   python tests/run_tests.py -v         also print every check
#   python tests/run_tests.py f20_static test_latin.py     only these
#
# The driver has two ways of reaching an engine and the tests should cover both. Under
# a 64-bit Python the 32-bit wrapper dll can't be loaded, so the driver goes through
# b32_helper.exe, as it does under 64-bit NVDA; under a 32-bit Python it synthesizes in
# process, as under 32-bit NVDA. Name a second interpreter to run both in one go:
#
#   set BST_PY32=C:\Python313-32\python.exe      (or BST_PY64 when running a 32-bit one)
import os, shutil, struct, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "_work")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

mine = str(struct.calcsize("P") * 8)
PY = {"64": os.environ.get("BST_PY64"), "32": os.environ.get("BST_PY32")}
PY[mine] = PY[mine] or sys.executable

# test_driver.py cases, and whole test files, each with the paths it is worth running on
CASES = [
	("ledger", "64 32"), ("f01_ring_config", "64"), ("f02_nonansi_path", "64"), ("f03_start_failure", "64"), ("f03_check", "64"),
	("f04_worker_fault", "64 32"), ("f05_old_feed", "64 32"), ("f07_break", "64 32"), ("f08_profile_write", "64"),
	("f09_numbers", "64"), ("f10_stale_audio", "64 32"), ("f11_no_audio", "64"), ("f12_hang", "64"), ("f13_chars", "64 32"),
	("f14_cancel_race", "64 32"), ("f14_helper_cancel", "64"), ("f15_zerodiv", "64"), ("f16_pitch_clamp", "64"),
	("f17_cancel_raises", "64 32"), ("f18_first_load", "64"), ("f19_own_cancel", "64 32"), ("f20_static", "64 32"),
	("f21_volume_match", "64 32"), ("f23_cancel_leak", "64"), ("f24_ring", "64"), ("f25_dotted_numbers", "64"),
	("test_latin.py", "64 32"), ("test_classic_edges.py", "64 32"), ("test_languages.py", "64 32"), ("test_pauses.py", "64 32"), ("test_text_safety.py", "64 32"),
]
verbose = "-v" in sys.argv
want = [a for a in sys.argv[1:] if not a.startswith("-")]

BASE = os.environ.get("BST_STAGE")
if not BASE:
	BASE = os.path.join(WORK, "stage")
	subprocess.run([sys.executable, os.path.join(HERE, "build_stage.py")], check=True, stdout=subprocess.DEVNULL)

def environment(case):
	env = dict(os.environ, PYTHONIOENCODING="utf-8", BST_STAGE=BASE)
	if case == "f02_nonansi_path":
		# A folder name outside any single ANSI codepage: Hungarian double acute and kanji.
		odd = os.path.join(WORK, "Gy\u0151z\u0151 \u65e5\u672c", "stage")
		shutil.rmtree(os.path.dirname(odd), ignore_errors=True)
		shutil.copytree(BASE, odd)
		env["BST_STAGE"] = odd
	if case == "f03_check":
		# The driver with no engine files beside it.
		empty = os.path.join(WORK, "stage_empty")
		shutil.rmtree(empty, ignore_errors=True)
		os.makedirs(os.path.join(empty, "synthDrivers"))
		for n in os.listdir(os.path.join(BASE, "synthDrivers")):
			if n.endswith(".py"):
				shutil.copy2(os.path.join(BASE, "synthDrivers", n), os.path.join(empty, "synthDrivers"))
		env["BST_STAGE"] = empty
	return env

fails = runs = 0
skipped = set()
for case, bits in CASES:
	if want and case not in want:
		continue
	for b in bits.split():
		if not PY[b]:
			skipped.add(b)
			continue
		args = [PY[b], os.path.join(HERE, case)] if case.endswith(".py") else [PY[b], os.path.join(HERE, "test_driver.py"), case]
		try:
			p = subprocess.run(args, capture_output=True, timeout=600, env=environment(case))
			out = p.stdout.decode("utf-8", "replace")
			err = p.stderr.decode("utf-8", "replace")
			ok = p.returncode == 0 and "RESULT: ok" in out
		except subprocess.TimeoutExpired as e:
			out = (e.stdout or b"").decode("utf-8", "replace"); err = "TIMEOUT (the test process hung)"; ok = False
		runs += 1
		fails += not ok
		print(("PASS " if ok else "FAIL ") + "%s [%s-bit]" % (case, b), flush=True)
		if verbose or not ok:
			for line in out.splitlines():
				if verbose or "FAIL" in line or line.startswith("=="):
					print("     " + line)
			tail = [l for l in err.splitlines() if l.strip() and "Exception ignored" not in l][-4:]
			if not ok and tail:
				print("     stderr: " + " | ".join(tail)[:500])
for b in sorted(skipped):
	print("NOTE: no %s-bit Python named (BST_PY%s), so the %s path was not run" % (b, b, "in-process" if b == "32" else "helper"))
print("%d runs, %d failing" % (runs, fails))
sys.exit(1 if fails else 0)
