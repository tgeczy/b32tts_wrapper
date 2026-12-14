# Stands in for b32_helper.exe, speaking its stdin/stdout protocol, to model helpers
# that die or hang. Modes:
#   die_start      exit before the handshake
#   hang_start     never send the handshake
#   die_on_speak   handshake, then exit when the first utterance arrives (no audio)
#   hang_on_speak  handshake, then go silent forever on the first utterance
#   silent         handshake, answer every utterance with the end sentinel and no audio
#   tone           handshake, answer every utterance with one second of a tone
import sys, struct, time, math, array

mode = sys.argv[1]
inp, out = sys.stdin.buffer, sys.stdout.buffer
if mode == "die_start":
	sys.exit(1)
if mode == "hang_start":
	time.sleep(3600)
out.write(struct.pack("<II", 0xFFFFFFFE, 10800)); out.flush()
while True:
	hdr = inp.read(4)
	if len(hdr) < 4:
		break
	n = struct.unpack("<I", hdr)[0]
	if n == 0:
		continue  # cancel
	if n == 0xFFFFFFFF:
		break
	inp.read(8)  # rate multiplier, gain
	inp.read(n)
	if mode == "die_on_speak":
		sys.exit(3)
	if mode == "hang_on_speak":
		time.sleep(3600)
	if mode == "tone":
		pcm = array.array("h", (int(8000 * math.sin(i * 0.2)) for i in range(10800))).tobytes()
		out.write(struct.pack("<I", len(pcm)) + pcm)
	out.write(struct.pack("<I", 0)); out.flush()
