# Tests for the NVDA driver and the wrapper

These run the real `nvda/synthDrivers/bestspeech.py`, the real wrapper dll, the real helper and the real engines, against a small model of the parts of NVDA the driver touches. Nothing here needs NVDA installed, and nothing is played aloud: the audio is collected and inspected.

## Running

Build the binaries first (`scons -s` in the repository root), then:

```
python tests/run_tests.py
```

It stages the add-on the way the build workflow packs it (into `tests/_work/stage`), runs every test and prints one line per run, with the failing checks under any that fail. `-v` prints every check, and naming tests runs only those: `python tests/run_tests.py f20_static test_latin.py`.

The driver reaches an engine in one of two ways, and both are worth running. Under a 64-bit Python the 32-bit wrapper dll cannot be loaded, so the driver talks to `b32_helper.exe`, as it does under 64-bit NVDA. Under a 32-bit Python it synthesizes in process, as under 32-bit NVDA. `run_tests.py` uses the Python it is started with and, if you name the other one, that too:

```
set BST_PY32=C:\Python313-32\python.exe
python tests/run_tests.py
```

The tests use only the standard library. A full run of both paths takes about fifteen minutes, most of it the tests that wait out a hung or dead helper.

## What is in here

- `driver_harness.py`: the model of NVDA: the wave player, settings loading and saving, the settings ring, the speech commands. It follows the NVDA 2026.2 source where the behaviour matters to the driver, and says where in its comments.
- `fake_helper.py`: stands in for `b32_helper.exe` when a test needs one that dies, hangs or stays silent.
- `texts.py`: a short sentence per language and a long paragraph for most.
- `build_stage.py`: stages the add-on from the repository; given a file name it also zips an `.nvda-addon`.
- `test_driver.py`: one test per defect that was fixed in the driver or helper, each written to fail before its fix.
- `test_latin.py`: Latin text on Russian and Greek: routing to another language's voice, and the fallbacks.
- `test_classic_edges.py`: the wrapper's smoothing of the classic engine's hard-edged silences.
- `test_languages.py`: every language present is selected and spoken; automatic language switching.
- `run_tests.py`: runs all of the above.

The cases in `test_driver.py`, by name:

- `ledger`: every index is reported once and in order, one done per utterance, and nothing after a cancel.
- `f01_ring_config`: a language change from the settings ring saves the settings it changed.
- `f02_nonansi_path`: the helper finds its engine in a folder whose name is outside the ANSI codepage.
- `f03_start_failure`, `f03_check`: a driver whose engine cannot start fails to load, so NVDA falls back.
- `f04_worker_fault`, `f11_no_audio`: a fault, a dead helper or a silent utterance never leaves NVDA waiting.
- `f05_old_feed`: NVDA releases with the old `WavePlayer.feed` signature.
- `f07_break`: NVDA's `BreakCommand` is a pause of its length.
- `f08_profile_write`, `f18_first_load`, `f23_cancel_leak`: the per-language profile file.
- `f09_numbers`: number processing keeps leading zeros and survives enormous numbers.
- `f10_stale_audio`, `f14_cancel_race`, `f14_helper_cancel`, `f19_own_cancel`: cancelling.
- `f12_hang`: a helper that stops answering is timed out.
- `f13_chars`: characters an engine's codepage lacks.
- `f15_zerodiv`, `f16_pitch_clamp`: capital pitch.
- `f17_cancel_raises`: cancel and terminate never raise.
- `f20_static`: low volume on the 2005 and 2006 engines is quiet, not static.
- `f21_volume_match`: those engines at volume 100 are as loud as the classic one at 85.
- `f24_ring`: the settings ring only lists settings the current engine has.
- `f25_dotted_numbers`: thousands groups and dates written with dots.

## What these tests cannot tell you

They prove the driver's logic against a model of NVDA, not against NVDA. How something sounds, how the settings dialog and ring behave on screen, and anything that depends on real audio timing still need a check in NVDA itself. When a change in NVDA's own behaviour matters to the driver, the model in `driver_harness.py` has to be taught it first, or the tests will pass for the wrong reason: that has happened, and each time the fix was to make the model follow NVDA's source more closely.
