# Validation and provenance

## Version 0.1.7 service through the recovery pause

The last 0.1.6 test on **dgx1** stopped the performance service. The driver
recovered a hang at 18:15:27, the firmware hung again 10 seconds later, and the
service exited 69 at 18:15:50, seven seconds before the driver's next recovery
succeeded. Version 0.1.7 changes how long the service keeps trying: 100 seconds
instead of three attempts. The driver differs from 0.1.6 in its version only.

On **2026-12-27** the new service ran on dgx1 with the 0.1.6 module, kernel
`7.0.0-1027-nvidia-64k`, EC firmware **3.5.8**, no model being served, while two
loops read the cooling state to provoke hangs.

- **Limit of 100 seconds, released.** In four minutes and 62,000 reads at the pace
  of the 0.1.6 test, the driver recovered all **6** hangs. Two of them came 7 and
  15 seconds after a recovery and had to wait for the pause to end. The service
  failed four and three times in a row, recovered both times and was never restarted.
- **Limit of 40 seconds, tried first and rejected.** Here the loops read without a
  pause between reads, far faster, and a hang followed most recoveries within
  seconds. The service came through three such pauses and gave up in the fourth
  after 46 seconds: the driver had recovered in that time, but hung again before
  the service's next try. All 10 recoveries succeeded.
- **Host checks.** New tests cover a hang at several points inside the pause, up to
  three pauses in a row, a persistent failure, and two separate streaks of
  failures. The pause is read from the driver's own constant. The tests fail with
  the limit of 0.1.6 and with 40 seconds.

Not done: the released limit was not run under the faster loops, where a long
enough chain of hangs could still stop the service. The service alone cannot meet
that case the same way, because the read that recovers the driver is then its own.

## Version 0.1.6 recovery beside NVIDIA's built-in relay

From `7.0.0-1022-nvidia` the kernel's built-in `nvidia-ffa-ec` driver binds the
OEM service that recovery reads through. Version 0.1.5 refuses a bound service.
The kernel logs of four DGX Sparks from 2026-10-20 to 2026-12-27 show the
difference. Under `7.0.0-1019-nvidia-64k` all **315** recoveries ended in
`ret=0`. Under `7.0.0-1027-nvidia-64k` all **233** attempts ended in
`stage=oem-service ret=-16`, and the service exited 69 on every host within
about a day. Issue 7 reports the same on three units under `7.0.0-1025-nvidia-64k`.

On **2026-12-27** the module was tested on **dgx1**, a DGX Spark, board P4242,
kernel `7.0.0-1027-nvidia-64k`, BIOS `5.36_0ACUM018`, EC firmware **3.5.8**, SoC
firmware **2.155.11**, Secure Boot on. No model was being served.

- **An already stuck relay.** dgx1 had been stuck for 48 minutes under 0.1.5,
  with a floor of 6300 RPM left in the controller. A one-off build, identical
  except that it started out owning that floor, recovered it at load without a
  reboot: `incident=1 end ret=0 elapsed_us=103543`, floor `0x189c`, then the
  floor was removed and state 0 verified. The released source refuses such a
  floor, as intended.
- **New hangs.** Version 0.1.6 was then installed with DKMS. One or two
  loops read the cooling state about every 6 ms each, to meet the firmware defect
  sooner than the service's one read every two seconds does. The first build of
  this version met **7** hangs in about 82,000 reads and recovered all 7: three
  with the performance service running at state 0, which stayed up without a
  restart, and four with a floor of 4500 RPM in force. The final build met **4**
  in its first 37,700 reads, with the same floor, and recovered all 4. Each
  recovery took 0.10 to 0.11 seconds after the 1.1 seconds of polling that detect
  the hang.
- **Hangs inside the cooldown.** Some hangs came within 30 seconds of the last
  recovery. Reads then timed out until the cooldown ended, and the next recovery
  succeeded. The service gives up after three failed attempts, in about ten
  seconds, so it would have exited there. At its own read rate two hangs that close
  together are rare: the logs above average 17,000 reads per hang.
- **Busy partition.** While two loops ran, 11 reads of the first build failed with
  `EBUSY`. The final build repeats a busy poll and had none.
- **Host checks.** The transaction tests now include a busy partition, for polls,
  recovery and submissions. A new test compiles the driver's own peer selection:
  a free service and the built-in relay are accepted, while a loadable module of
  the same name and every other owner are refused.
- **Builds.** `W=1` against the headers of `6.17.0-1014-nvidia`,
  `6.17.0-1022-nvidia`, `7.0.0-1027-nvidia` and `7.0.0-1027-nvidia-64k` gives no
  warnings from the driver.

Not done: no hang has yet been observed under a long serving load, and 0.1.6 has
been loaded on dgx1 only. The upgrade path through a warm reboot rests on the boots
of dgx3 and dgx4 on this kernel, where 0.1.5 loaded normally again after the relay
had stuck.

## Version 0.1.5 board-only platform match

Version 0.1.5 changes what the module accepts, not what it does once bound: the
DMI match is the board name `P4242` alone, and the source includes
`asm/unaligned.h` on kernels before 6.12. An owner of four GIGABYTE AI TOP ATOM
units reported that 0.1.4 built and installed there and refused to load with
`ENODEV`: the firmware reports `GIGABYTE` / `AI TOP ATOM` with the same board
name.

On **2026-12-01** the 0.1.5 source was compiled on **dgx4** (`W=1`, no compiler
warnings) against the headers of `6.11.0-1016-nvidia`, `6.17.0-1032-nvidia`,
`7.0.0-1019-nvidia` and `7.0.0-1019-nvidia-64k`, and the repository checks
passed there. Version 0.1.4 does not compile against 6.11: that kernel has
neither `linux/unaligned.h` nor the static `visible` member of `hwmon_ops`, so
0.1.5 uses the `is_visible` callback on every kernel.

Not done: 0.1.5 was not loaded on any unit, was not booted under 6.11, and has
not run on a unit other than a DGX Spark. Whether another vendor's P4242 unit
passes the probe's transport, capability and fan-range checks is for a report
from such a unit to settle.

## Version 0.1.4 zero-clamp restore

On **2026-10-29** the signed module was built on **dgx4** with DKMS against
the running kernel **`7.0.0-1019-nvidia-64k`**. EC firmware was **3.5.8**
(`0x03000508`) and SoC firmware **2.155.11** (`0x02009b0b`). A vLLM worker was
serving. Hottest zone about **68°C**, fans **9000 / 11205 RPM** at state 10
under 0.1.3.

Stopping the service left **state 0** and the same RPM (firmware hysteresis,
not a stop). Unloading 0.1.3 and loading 0.1.4 with the service still stopped
logged `automatic fan policy active for module load`, read **state 0/12** with
lower floor `0xffff`, and both fans stayed at **9000 / 11205 RPM**. No zero
clamp was present, so the clear-zero path did not run on this host. Starting
the service resumed the curve (state 4, **8460 / 10530 RPM**). The host
transaction test covers a clamp of 0 being replaced by the unset value, and a
non-zero foreign floor still being refused.

## Version 0.1.3 incident evidence

On **2026-09-08**, all **23 project tests** passed, including **43 actual-C
transaction/logging scenarios**. The existing 40 failure/recovery cases retain
their request-count and ownership assertions. Three new logging scenarios
verify quiet healthy polling, bounded chronological history after wraparound,
trigger operation/phase, submit timing, pending-poll counts, physical bytes,
uncertain setter evidence, partial-read validity masks and failure stage,
cooldown suppression, and a new incident ID on the next admitted attempt.
Their FF-A counts show that recording evidence adds no hardware requests.

Both Sparks built and signed 0.1.3 against `6.17.0-1029-nvidia` with `W=1`.
The usual compiler command-name and unavailable-`vmlinux` notices remained;
there were no driver compilation errors. Logging adds fixed per-device memory
and host timing/printing work; it cannot expose internal secure-world ordering.
The [logging guide](incident-logging.md) explains fields and their limits.

The signed build was installed and loaded on Spark 1 at **08:46 UTC** and
Spark 2 at **08:47 UTC**, after each old controller verified automatic/unset.
Loaded and installed `srcversion` matched **`A1ED4009D06119FE4AC778A`** on both
hosts, and deployed C source hashes matched the checkout. Both services
returned to state 5 with zero automatic restarts; boot IDs were unchanged.
The existing passive recorders stayed active. No live fault was induced;
incident contents were checked against simulated failures, and a natural
0.1.3 incident had not yet occurred at closeout.

## Version 0.1.2 guarded recovery

On **2026-09-08**, all **22 project tests** passed. The actual C transaction
test now executes **40 scenarios**, including 30 new recovery cases: stale
pending before submission, isolated read timeout, an applied or unapplied
setter, automatic/unset recovery, late completion during observation, distinct
capabilities/telemetry payloads, a retry that wedges again, busy or changing
status, zero/invalid OEM data, stale/overwritten/error replies, foreign floors,
sender rejection, each of six OEM-read transport failures, fixed-address
refusals, and cooldown expiry.
Tests assert bounded request counts, no recovery writes, retained ownership on
failure, telemetry invalidation, and no repeated diagnosis during cooldown.
Every rejected-recovery case also attempts a setter after cached pending clears
and verifies that the unverified recovery still blocks all new submissions.

Both Sparks compiled 0.1.2 with `W=1` against `6.17.0-1029-nvidia` and signed
it with their existing enrolled certificates. There were no driver compilation
errors; Kbuild reported the known GCC command-name difference and missing
`vmlinux` for BTF. The C tests substitute Linux lifetime/locking and FF-A
boundaries, so they do not prove kernel concurrency or secure-firmware timing.

Both hosts passed automatic → state 12 → automatic during rollout, reaching
9,000/13,500 RPM after eight seconds at maximum. The final signed build was
installed for the running kernel and loaded at **08:30 UTC**; loaded and
installed `srcversion` matched **`591D047A4087B5F270FB2B6`** on both hosts.
Both final-build services started successfully, progressed 0 → 2 → 4 → 5,
and reported zero automatic restarts. At 08:31:45 UTC, both read state 5 and
6,300/6,210 RPM; the hottest sensors were 54.8°C and 52.8°C respectively.
Boot IDs were unchanged. Previous signed 0.1.1 modules were retained locally
for rollback after verified automatic restoration.

Spark 1's pre-existing wedge was diagnosed and cleared using the pinned
one-shot helper while its 0.1.1 owner remained loaded, followed by that owner's
verified automatic restoration. This was required for a safe ownership
handoff; it is **not** a live demonstration of the new driver's automatic
recovery. No live fault was induced. The new recovery integration is verified
against simulated failures; unattended recurrence recovery and long-term
stability remain to be established. Fresh bounded 24-hour passive captures
started on both hosts at 08:31 UTC under transient unit
`dgx-ec-ffa-capture-20260908.service`; kernel recovery logs supply the verified
outcome if the request recorder stops at timeout onset.

## Prevention investigation, 2026-09-07

The firmware replay passed **24 scenarios**, including sixteen paired cases
that isolate metadata ordering for a single read or write. All four
original-order early-completion cases remain pending with an idle mailbox;
the four matching metadata-first cases complete. Normal timing passes with
both orders. This is an offline causal experiment, not a hardware firmware fix.
See the [analysis](firmware-pending-analysis.md#isolating-the-trigger).

The passive FF-A recorder compiled and ran for approximately 60 seconds on
each Spark with both direct-message probes enabled. Each observed 30 floor
reads and 60 cached polls, all successful, and no other calls to partition
`0x8003` in those windows. Its failure-trigger branch has not been exercised
against a live wedge; no fault was induced to test it. No runtime controller,
kernel module, or firmware was changed for this investigation.

At **18:21:13 UTC**, both hosts attached the same seven probes for a bounded
24-hour capture under transient unit `dgx-ec-ffa-capture-20260907.service`.
Both recorders were verified running. They exit on persistent pending or
duration expiry and perform no recovery. The normal **22 project tests**,
shell syntax checks, and changed documentation link checks also passed.

## Original hardware work

The release extraction comes from the original `kernel-mod` project at commit
`87b88039a5786f6669c3deef81cda723720cea8c` (2026-08-15). The kernel control
driver, Python controller, systemd files, and eight original tests were copied
without behavior changes. The public build/signing scripts and documentation
were adapted for standalone use. Exploratory modules, private operational
notes, signing material, and firmware binaries were not part of the extraction.
Subsequent bounded research tooling is published under `research/`.

The original notes record these results on two NVIDIA DGX Sparks, board P4242,
DGX OS 7.5.0, kernel `6.17.0-1029-nvidia`, EC 3.5.8, SoC firmware 2.155.11,
with Secure Boot enabled:

| Exercise | Recorded observation |
| --- | --- |
| Read-only RPM observer | 120 samples over two minutes on one system; stable 2700/4050 RPM |
| Bounded 4500 RPM floor | Approximately 4500/4455 RPM; independent unset-clamp readback after rollback |
| Bounded 13500 RPM floor | Channel maxima 9000/13500 RPM reached within 6.3 seconds |
| Control driver state sequence | 0 → 3 → 8 → 12 → 0, with readback and automatic restoration |
| Python curve on hot sensors | 0 → 2 → 4 → 6 → 8 → 10 → 12 at two-second intervals |
| Python termination | SIGTERM restored state 0 |
| Persistent installation | Both systems built/signed locally and started the systemd service |
| Service lifecycle | Stop/start on one installed system restored automatic control, then resumed the curve |

Earlier firmware versions were examined offline only. The recorded thermal
experiments are observations, not a controlled performance benchmark. Long-term
reliability and compatibility with later kernels/firmware remain unqualified.

## Checks for the public extraction

`./scripts/check` exercises userspace behavior using temporary files and mock
boundaries, checks the narrow kernel source contract, and parses the shell
scripts. It does not issue FF-A messages or require root. The source assertions
are regression guardrails, not proof of kernel or firmware correctness.

Target compilation must use a Spark's exact NVIDIA kernel headers with `W=1`.
Building is separate from signing, installation, module loading, and live
thermal testing. GitHub Actions runs the hardware-free checks only.

On **2026-09-06**, the public extraction passed all **13 tests** and shell
syntax checks. Signing-key generation, file permissions, and refusal to
overwrite an existing key pair passed an isolated temporary-directory check.
The Python runtime source matched the original byte for byte; the kernel source differed only in author metadata.

The extracted module also compiled on a Spark against
`6.17.0-1029-nvidia` with `W=1` and the expected aarch64 vermagic. Kbuild noted
the compiler command-name difference (`gcc-13` versus
`aarch64-linux-gnu-gcc-13`, both Ubuntu GCC 13.3.0) and skipped BTF generation
because `vmlinux` was unavailable. There were no driver compilation errors.
This check used a temporary build directory and did not sign, install, or load
the module, or modify the running controller. The original extraction check did
not exercise the signing wrapper; the 0.1.1 check below does.

## Installation-guide and DKMS checks

On **2026-09-06**, the added `dkms.conf` passed an isolated **DKMS 3.0.11
add/build** on a Spark with `6.17.0-1029-nvidia`. DKMS reported the module as
`built`; `modinfo` confirmed version 0.1.0, the target aarch64 vermagic, and
the test certificate's signing identity. This used an upstream DKMS script,
temporary source/state directories, and a disposable signing key. The test
did not register with the host's system DKMS tree, enroll a key, install or
load a module, or change the running controller. Temporary files were removed.

All 13 existing tests and shell syntax checks passed. Documentation links and
anchors were checked, and all 38 documented shell blocks passed `bash -n`.
The Bash job example was exercised with mock commands for job success, job
failure, and restoration failure; it attempted automatic restoration and
returned the expected exit status in each case. This does not verify real
signal delivery, sudo renewal, or EC recovery on hardware.

System-wide DKMS installation, distribution kernel-update hooks, and preboot
enrollment remain operator steps described in the guide, not actions performed
by these checks.

## Version 0.1.1 recovery checks

On **2026-09-06**, all **21 tests** and shell syntax checks passed. The suite now
compiles the driver's actual C transaction functions against a simulated FF-A
peer and exercises ten scenarios: lost write completion, lost readback,
reconciliation after transport recovery, an unrelated floor, a foreign change
during a write, lost automatic-restoration completion, delayed preflight
completion, permanent pending, bounded restoration retries, and unexpected
protocol/transport responses. This exercises the C behavior, not Linux locking,
real timing, or secure firmware execution.

Python checks cover transient and persistent failures, preserving the original
error through failed cleanup, ownership rejection, resume resynchronization,
signal interruption of retry waits, and the service's exit-69 contract. The
signing wrapper accepts only mokutil's exact affirmative enrollment message,
including the exit-status-1 convention observed on DGX OS; rejection cases are
also tested with isolated mock commands.

The 0.1.1 module built with `W=1` and was signed using an already-enrolled local
certificate on **both Sparks** against `6.17.0-1029-nvidia`. Version, aarch64
vermagic, and signature identity were verified. The only build notices were the
same GCC command-name difference and missing `vmlinux` described above. These
signed modules were initially staged without installation. The live recovery
below subsequently made it possible to install and load them safely.

The updated Python command and systemd unit were installed on both systems,
with backups of the previous files. Against the existing stuck relay and loaded
0.1.0 driver, each service made three attempts, reported failed automatic
restoration, exited 69, and remained failed with zero restarts. This validates
failure containment on hardware; it does **not** establish recovered fan control.
The current floor could not be verified. No reboot or cold power cycle was
performed during that failure-containment check.

## Rebootless recovery and 0.1.1 live checks

On **2026-09-07**, both Sparks were recovered through the version-pinned
[mailbox diagnostic](../research/mailbox/README.md). Both physical mailboxes
were idle despite cached packet state 2. One read-only retry per machine
recovered communication. Explicit removal of each observed floor passed two
physical/cached comparisons before UNSET and two afterward. Old modules
confirmed automatic policy on orderly removal; both 0.1.1 modules then loaded
in state 0. See the [firmware analysis](firmware-pending-analysis.md#live-recovery-on-both-sparks)
for timestamps, floors, the initially refused restoration, and limits of inference.

Both systems passed manual **0 → 12 → 0**, measured **9000/13500 RPM** after
eight seconds at state 12, and restarted the performance service successfully.
Both retained their original boot IDs and had zero service restarts. No firmware
was flashed and unrelated workloads were not restarted. The subsequent soak
**failed on Spark 1 at 12:58 UTC**, about 3½ hours after startup: the relay wedged
again, the daemon exited 69, and automatic restoration failed. At 17:59 UTC one
guarded read retry recovered it; the normal 0.1.1 driver then restored state 0
and the service restarted without a reboot. Spark 2 remained running. See the
[recurrence evidence](firmware-pending-analysis.md#recurrence-on-version-011).
Version 0.1.1 therefore has demonstrated failure containment, not unattended
reliability.

All **22 tests** and shell syntax checks passed. The additional compiled-C test
executes the actual diagnostic functions against a strict fake FF-A peer,
including busy/unreadable mailboxes, invalid clocks and headers, bounded retry,
conflicting modes, physical/cache disagreement, ownership mismatch, and failed
UNSET readback. It checks that diagnostic recovery issues no setters and that
explicit restoration can only send one UNSET. The helper also built with `W=1`
against the exact target headers on both Sparks.

## Known limitations

The subsequent [firmware investigation](firmware-pending-analysis.md) reproduced
eight scenarios by executing original SoC 2.155.11 instructions against a
simulated EC boundary. It demonstrates an early-completion ordering defect and
a conditional idle-mailbox recovery path. The subsequent hardware observations
validate that path on both Sparks, but do not establish the historical trigger.

- This is an out-of-tree kernel module tied to the observed platform and APIs.
  DKMS can rebuild it for new kernels, but there is no promise of compatibility
  with a changed kernel or firmware contract.
- Manual floors do not expire. SIGKILL, a kernel crash, or a broken transport
  can prevent restoration. A retained lower floor can leave the fans running
  faster; it does not suppress firmware cooling demand.
- Restoration accepts only the last confirmed floor, the driver's own uncertain
  attempted floor, or an unset clamp. An unrelated value requires operator
  investigation. Use only one policy writer.
- Version 0.1.1's ownership fixes do not themselves clear permanently pending
  firmware state. The operator helper recovered the observed idle-mailbox case;
  busy/unreadable mailboxes and notification failures remain outside that
  demonstrated recovery. The firmware race is still present. Version 0.1.1
  contains recurring failures with bounded retries and an explicit failed service.
- The daemon ignores individual unreadable or implausible thermal sensors.
  Maximum cooling is requested only when no valid sensor readings remain.
- Fan RPM is not an exact setpoint. Firmware demand, fan saturation, and ramp
  time affect observed values. State 0 removes this driver's floor; it does not
  force an immediate return to idle RPM.
- Some investigated boots had an unavailable secure eSPI transport. See the
  [troubleshooting guide](troubleshooting.md) before attempting recovery.
