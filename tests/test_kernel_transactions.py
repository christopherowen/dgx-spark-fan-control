# SPDX-License-Identifier: GPL-2.0-only
"""Execute the driver's actual C transaction functions against a fake FF-A peer.

The existing source assertions cannot exercise acknowledgement loss or delayed
completion. Only Linux wrappers and the firmware boundary are replaced here;
transaction and recovery functions are extracted verbatim from the driver.
"""
import os
import re
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "kernel/dgx_ec_fan_control.c").read_text()


def c_function(name):
    start = re.search(rf"static (?:int |void |struct ffa_device \*){name}\([^;{{]*\)\s*\{{", SOURCE).start()
    end = SOURCE.index("{", start) + 1
    depth = 1
    while depth:
        depth += (SOURCE[end] == "{") - (SOURCE[end] == "}")
        end += 1
    return SOURCE[start:end]


SHIM = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
#include <stdarg.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef unsigned long long u64;
#define U16_MAX UINT16_MAX
#define ARRAY_SIZE(x) (sizeof(x) / sizeof((x)[0]))
#define dev_info(...) ((void)0)
#define ERR_PTR(x) ((void *)(intptr_t)(x))
#define IS_ERR(x) ((uintptr_t)(x) >= (uintptr_t)-4095)
#define PTR_ERR(x) ((long)(intptr_t)(x))
#define time_before(a, b) ((long)((a) - (b)) < 0)
#define msecs_to_jiffies(x) ((unsigned long)(x))
#define jiffies_to_msecs(x) ((unsigned int)(x))
#define task_pid_nr(task) 1234
#define raw_smp_processor_id() 3
static unsigned long jiffies;
static u64 clock_ns = 1000000000;
static u64 ktime_get_ns(void) { return clock_ns + jiffies * 1000000ULL; }
static char incident_log[65536];
static size_t incident_log_length;
static void capture_log(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static void capture_log(const char *fmt, ...) {
 va_list args; va_start(args, fmt);
 int n = vsnprintf(incident_log + incident_log_length, sizeof(incident_log) - incident_log_length, fmt, args);
 va_end(args); assert(n >= 0 && (size_t)n < sizeof(incident_log) - incident_log_length);
 incident_log_length += n;
}
#define dev_warn(dev, ...) capture_log(__VA_ARGS__)
#define dev_emerg(dev, ...) ((void)snprintf(log_text, sizeof(log_text), __VA_ARGS__))
#define dev_warn_ratelimited(dev, ...) ((void)snprintf(log_text, sizeof(log_text), __VA_ARGS__))
static char log_text[256];
struct mutex { int unused; };
struct notifier_block { int unused; };
struct ffa_device;
struct ffa_send_direct_data2 { unsigned long data[14]; };
struct msg_ops { int (*sync_send_receive2)(struct ffa_device *, struct ffa_send_direct_data2 *); };
struct ffa_ops { struct msg_ops *msg_ops; };
struct ffa_device { int dev; struct ffa_ops *ops; int oem; };
struct thermal_cooling_device { struct dgx_ec_fan_control_data *devdata; };
static int mutex_lock_interruptible(struct mutex *m) { (void)m; return 0; }
static void mutex_lock(struct mutex *m) { (void)m; }
static void mutex_unlock(struct mutex *m) { (void)m; }
static void msleep(unsigned int ms) { jiffies += ms; }
static void usleep_range(unsigned long low, unsigned long high) { assert(low && low <= high); clock_ns += low * 1000; }
static u16 get_unaligned_le16(const void *ptr) {
 const u8 *p = ptr; return p[0] | ((u16)p[1] << 8);
}
static u32 get_unaligned_le32(const void *ptr) {
 const u8 *p = ptr; return p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24);
}
static void put_unaligned_le16(u16 value, void *ptr) {
 u8 *p = ptr; p[0] = value; p[1] = value >> 8;
}
static void put_unaligned_le32(u32 value, void *ptr) {
 u8 *p = ptr; for (int i = 0; i < 4; i++) p[i] = value >> (8 * i);
}
static int recovery_enabled, peer_gets, peer_puts, oem_calls, oem_busy, oem_busy_replies;
static int packet_busy, packet_busy_replies, submit_busy_once;
static struct ffa_device oem_peer;
static struct ffa_device *dgx_ec_recovery_peer_get(struct dgx_ec_fan_control_data *data) {
 (void)data; peer_gets++; return recovery_enabled ? &oem_peer : ERR_PTR(-ENODEV);
}
static void dgx_ec_recovery_peer_put(struct ffa_device *peer) {
 assert(peer == &oem_peer); peer_puts++;
}
static int mailbox = 8, changing_status, status_reads, invalid_rtc, invalid_header;
static int oem_zero, oem_fail_at, retry_stuck, wedge_operation, ignore_write, repeat_wedge;
static int stale_reply, overwrite_reply, reply_error, sender_busy, complete_on_oem;
static int last_operation = 4;
static u16 physical_floor, reply_floor;
static int pending_polls, stuck, submit_count, get_count, write_count;
static int write_timeout_once, readback_timeout_once, auto_timeout_once;
static int reject_auto_count, transport_error_once, foreign_after_write;
static int poll_state_override = -1;
static int exchange(struct ffa_device *dev, struct ffa_send_direct_data2 *message) {
 (void)dev;
 clock_ns += 400000;
 u8 *raw = (u8 *)message->data;
 if (dev->oem) {
  assert(raw[0] == 12);
  u32 address = get_unaligned_le32(raw + 1), length = get_unaligned_le32(raw + 5);
  if (oem_busy) { oem_busy--; oem_busy_replies++; return -EBUSY; }
  if (++oem_calls == oem_fail_at) return -EIO;
  memset(raw, 0, sizeof(*message));
  if (oem_zero) return 0;
  if (complete_on_oem) stuck = 0;
  if (address == 0x06000788) {
   assert(length == 6);
   u8 rtc[] = {0x01, 0x02, 0x12, 0x08, 0x09, 0x26};
   memcpy(raw, rtc, 6); if (invalid_rtc) raw[4] = 0x19;
  } else if (address == 0x06000504) {
   assert(length == 1);
   raw[0] = mailbox + (changing_status && status_reads++ > 0);
  } else {
   assert(address == 0x06000800 && length == 5);
   raw[0] = invalid_header ? 0x15 : overwrite_reply && get_count ? 0x10 : 7;
   raw[1] = last_operation; raw[2] = reply_error && get_count;
   put_unaligned_le16(physical_floor, raw + 3);
  }
  return 0;
 }
 if (transport_error_once) { int ret = transport_error_once; transport_error_once = 0; return ret; }
 if (raw[0] == 2) {
  if (packet_busy) { packet_busy--; packet_busy_replies++; return -EBUSY; }
  memset(raw, 0, sizeof(*message));
  if (poll_state_override >= 0) { raw[0] = poll_state_override; return 0; }
  if (stuck || pending_polls > 0) { if (pending_polls > 0) pending_polls--; raw[0] = 2; return 0; }
  if (last_operation == 7 || last_operation == 1)
   memset(raw + 1, last_operation == 7 ? 0xa5 : 0xc1, last_operation == 7 ? 64 : 10);
  else put_unaligned_le16(reply_floor, raw + 1);
  return 0;
 }
 assert(raw[0] == 1);
 submit_count++;
 if (submit_busy_once) { submit_busy_once = 0; return -EBUSY; }
 if (sender_busy && stuck) { memset(raw, 0, sizeof(*message)); raw[0] = 0x0a; return 0; }
 last_operation = raw[1];
 if (raw[1] == 4) {
  assert(raw[2] == 0 && raw[3] == 2);
  get_count++;
  reply_floor = stale_reply ? 2700 : physical_floor;
  if (recovery_enabled && !(mailbox & 3) && !retry_stuck) stuck = 0;
  if (readback_timeout_once && write_count) { readback_timeout_once = 0; pending_polls = 100; }
 } else if (raw[1] == 5) {
  assert(raw[2] == 2 && raw[3] == 0);
  u16 value = get_unaligned_le16(raw + 4);
  if (value == UINT16_MAX && reject_auto_count > 0) {
   reject_auto_count--; memset(raw, 0, sizeof(*message)); raw[0] = 0x0a; return 0;
  }
  if (!ignore_write) physical_floor = foreign_after_write ? 7777 : value;
  write_count++;
  if (value != UINT16_MAX && write_timeout_once) { write_timeout_once = 0; pending_polls = 100; }
  if (value == UINT16_MAX && auto_timeout_once) { auto_timeout_once = 0; pending_polls = 100; }
 } else if (raw[1] == 7 || raw[1] == 1) {
  assert(raw[2] == 0 && raw[3] == (raw[1] == 7 ? 64 : 10));
 } else { assert(!"unexpected operation"); }
 if (wedge_operation == raw[1]) { stuck = 1; if (!repeat_wedge) wedge_operation = 0; }
 memset(raw, 0, sizeof(*message));
 return 0;
}
'''

MAIN = r'''
int main(int argc, char **argv) {
 assert(argc == 2);
 struct msg_ops msg = {.sync_send_receive2 = exchange};
 struct ffa_ops ops = {.msg_ops = &msg};
 struct ffa_device ffa = {.ops = &ops};
 oem_peer.ops = &ops; oem_peer.oem = 1;
 struct dgx_ec_fan_control_data data = {.ffa_dev = &ffa, .current_state = 3};
 struct thermal_cooling_device cdev = {.devdata = &data};
 unsigned long state = 999;
 physical_floor = reply_floor = 4500;
 if (!strncmp(argv[1], "logging_", 8)) {
  if (!strcmp(argv[1], "logging_history")) {
   for (int i = 0; i < 20; i++) {
    assert(dgx_ec_get_cur_state(&cdev, &state) == 0);
    msleep(2000);
   }
   assert(incident_log_length == 0 && data.trace_seq == 40);
   recovery_enabled = 1; wedge_operation = 4;
   data.telemetry_valid = true; data.rpm[0] = 4500; data.rpm[1] = 4590;
   assert(dgx_ec_get_cur_state(&cdev, &state) == 0);
   assert(data.incident == 1 && submit_count == 22 && oem_calls == 6);
   assert(strstr(incident_log, "phase=completion") && strstr(incident_log, "telemetry_valid=1 cached_rpm=4500,4590"));
   assert(strstr(incident_log, "tx=27 ") && !strstr(incident_log, "tx=26 "));
   assert(strstr(incident_log, "tx=42 phase=submit op=0x4 in=0 out=2"));
   assert(strstr(incident_log, "submit_us=400"));
   assert(strstr(incident_log, "polls=100 pending=100 first=0x2 last=0x2 poll_transport=0 result=-110"));
   assert(strstr(incident_log, "stage=ownership ret=0 valid=0x1ff"));
   assert(strstr(incident_log, "mailbox=0x8,0x8,0x8"));
   assert(strstr(incident_log, "response_final=07:04:00:94:11 cached_floor=0x1194"));
   assert(strstr(incident_log, "incident=1 end ret=0"));
   fputs(incident_log, stdout);
  } else if (!strcmp(argv[1], "logging_write")) {
   recovery_enabled = 1; wedge_operation = 5;
   assert(dgx_ec_set_cur_state(&cdev, 5) == 0 && write_count == 1);
   assert(strstr(incident_log, "op=0x5 phase=completion"));
   assert(strstr(incident_log, "attempted_floor=0x189c uncertain=1"));
   assert(strstr(incident_log, "phase=submit op=0x5 in=2 out=0 floor=0x189c"));
   assert(strstr(incident_log, "floor_writes=1"));
  } else if (!strcmp(argv[1], "logging_partial")) {
   recovery_enabled = 1; stuck = 1; oem_fail_at = 3;
   assert(dgx_ec_get_cur_state(&cdev, &state) == -EIO);
   assert(strstr(incident_log, "op=0x4 phase=preflight"));
   assert(strstr(incident_log, "stage=response-before ret=-5 valid=0x7"));
   assert(strstr(incident_log, "poll=0x2,0xff mailbox=0x8,0xff,0xff"));
   size_t length = incident_log_length;
   assert(dgx_ec_get_cur_state(&cdev, &state) == -ETIMEDOUT);
   assert(incident_log_length == length && data.incident == 1 && oem_calls == 3);
   jiffies = data.next_recovery; oem_fail_at = 0;
   assert(dgx_ec_get_cur_state(&cdev, &state) == 0);
   assert(strstr(incident_log, "incident=2 begin") && strstr(incident_log, "phase=blocked"));
  } else assert(!"unknown logging case");
  return 0;
 }
 if (!strncmp(argv[1], "recovery_", 9)) {
  recovery_enabled = 1; stuck = 1; data.telemetry_valid = true;
  int expected = 0;
  if (!strcmp(argv[1], "recovery_address_guard")) {
   u8 output[6];
   assert(dgx_ec_read_fixed(&oem_peer, 0x06000500, 1, output) == -EPERM);
   assert(dgx_ec_read_fixed(&oem_peer, 0x06000504, 2, output) == -EPERM);
   assert(oem_calls == 0); return 0;
  }
  if (!strcmp(argv[1], "recovery_busy_reply")) { mailbox = 9; expected = -EAGAIN; }
  if (!strcmp(argv[1], "recovery_busy_input")) { mailbox = 10; expected = -EAGAIN; }
  if (!strcmp(argv[1], "recovery_changing_status")) { changing_status = 1; expected = -EAGAIN; }
  if (!strcmp(argv[1], "recovery_invalid_rtc")) { invalid_rtc = 1; expected = -EAGAIN; }
  if (!strcmp(argv[1], "recovery_invalid_header")) { invalid_header = 1; expected = -EAGAIN; }
  if (!strcmp(argv[1], "recovery_zero_oem")) { oem_zero = 1; expected = -EAGAIN; }
  if (!strcmp(argv[1], "recovery_stale_reply")) { stale_reply = 1; expected = -ESTALE; }
  if (!strcmp(argv[1], "recovery_overwritten_reply")) { overwrite_reply = 1; expected = -ESTALE; }
  if (!strcmp(argv[1], "recovery_response_error")) { reply_error = 1; expected = -ESTALE; }
  if (!strcmp(argv[1], "recovery_sender_busy")) { sender_busy = 1; expected = -EBUSY; }
  if (!strcmp(argv[1], "recovery_retry_stuck")) { retry_stuck = 1; expected = -ETIMEDOUT; }
  if (!strcmp(argv[1], "recovery_foreign_floor")) { physical_floor = 7777; expected = -ESTALE; }
  if (!strcmp(argv[1], "recovery_late_completion")) complete_on_oem = 1;
  if (!strcmp(argv[1], "recovery_partition_busy")) oem_busy = packet_busy = DGX_EC_BUSY_RETRIES;
  if (!strcmp(argv[1], "recovery_partition_stays_busy")) { oem_busy = 1000; expected = -EBUSY; }
  if (!strcmp(argv[1], "recovery_uncertain_floor")) {
   physical_floor = 6300; data.floor_uncertain = true; data.attempted_floor = 6300;
  }
  if (!strcmp(argv[1], "recovery_unset")) physical_floor = UINT16_MAX;
  if (!strcmp(argv[1], "recovery_read_timeout")) { stuck = 0; wedge_operation = 4; }
  if (!strcmp(argv[1], "recovery_write_timeout") || !strcmp(argv[1], "recovery_write_unapplied") ||
      !strcmp(argv[1], "recovery_unset_timeout")) {
   stuck = 0; wedge_operation = 5;
   ignore_write = !strcmp(argv[1], "recovery_write_unapplied");
   u16 target = !strcmp(argv[1], "recovery_unset_timeout") ? UINT16_MAX : 6300;
   assert(dgx_ec_write_lower_floor(&data, target) == (ignore_write ? -EIO : 0));
   assert(write_count == 1 && submit_count == 2 && data.recovery_count == 1);
   assert(physical_floor == (ignore_write ? 4500 : target));
   assert(!data.floor_uncertain);
   return 0;
  }
  if (!strcmp(argv[1], "recovery_telemetry_timeout") || !strcmp(argv[1], "recovery_capabilities_timeout") ||
      !strcmp(argv[1], "recovery_telemetry_retry_wedges")) {
   u8 output[64]; memset(output, 0xff, sizeof(output));
   int op = !strcmp(argv[1], "recovery_capabilities_timeout") ? 1 : 7;
   repeat_wedge = !strcmp(argv[1], "recovery_telemetry_retry_wedges");
   stuck = 0; wedge_operation = op;
   assert(dgx_ec_read_operation(&data, op, output) == (repeat_wedge ? -ETIMEDOUT : 0));
   assert(last_operation == op && submit_count == 3 && get_count == 1);
   assert(data.recovery_count == 1 && write_count == 0 && peer_gets == 1);
   if (!repeat_wedge)
    for (int i = 0; i < (op == 7 ? 64 : 10); i++) assert(output[i] == (op == 7 ? 0xa5 : 0xc1));
   return 0;
  }
  if (!strncmp(argv[1], "recovery_oem_fail_", 18)) {
   oem_fail_at = argv[1][18] - '0'; expected = -EIO;
  }
  assert(dgx_ec_get_cur_state(&cdev, &state) == expected);
  assert(write_count == 0 && !data.telemetry_valid && peer_gets == 1 && peer_puts == 1);
  if (oem_busy_replies)
   assert(oem_busy_replies == (int)DGX_EC_BUSY_RETRIES + (expected ? 1 : 0));
  if (expected) {
   assert(state == 999 && data.current_state == 3 && data.recovery_count == 0);
   assert(submit_count <= 1);
   assert(data.recovery_unverified);
   int submitted = submit_count, reads = oem_calls;
   // Even if firmware now reports complete, no caller may accept a rejected
   // cached reply or write through it before a verified recovery succeeds.
   stuck = 0;
   assert(dgx_ec_set_cur_state(&cdev, 5) == -ETIMEDOUT);
   assert(submit_count == submitted && oem_calls == reads && write_count == 0);
  } else {
   assert(data.recovery_count == 1 && !data.floor_uncertain && !data.recovery_unverified);
   assert(state == (physical_floor == 4500 ? 3 : physical_floor == 6300 ? 5 : 0));
  }
  if (!strcmp(argv[1], "recovery_retry_stuck")) {
   int submitted = submit_count, reads = oem_calls;
   assert(dgx_ec_get_cur_state(&cdev, &state) == -ETIMEDOUT);
   assert(submit_count == submitted && oem_calls == reads && peer_gets == 1);
   jiffies = data.next_recovery; retry_stuck = 0;
   assert(dgx_ec_get_cur_state(&cdev, &state) == 0 && state == 3);
   assert(peer_gets == 2 && data.recovery_count == 1);
  }
  return 0;
 }
 if (!strcmp(argv[1], "write_timeout") || !strcmp(argv[1], "readback_timeout")) {
  write_timeout_once = !strcmp(argv[1], "write_timeout");
  readback_timeout_once = !strcmp(argv[1], "readback_timeout");
  assert(dgx_ec_set_cur_state(&cdev, 5) == -ETIMEDOUT);
  assert(physical_floor == UINT16_MAX && data.current_state == 0);
  assert(!data.floor_uncertain && write_count == 2);
  assert(dgx_ec_get_cur_state(&cdev, &state) == 0 && state == 0);
  assert(dgx_ec_set_cur_state(&cdev, 5) == 0 && physical_floor == 6300);
 } else if (!strcmp(argv[1], "uncertain_recovery")) {
  write_timeout_once = 1;
  assert(dgx_ec_write_lower_floor(&data, 6300) == -ETIMEDOUT);
  stuck = 1;
  int submitted = submit_count;
  assert(dgx_ec_get_cur_state(&cdev, &state) == -ETIMEDOUT);
  assert(data.floor_uncertain && data.attempted_floor == 6300 && data.current_state == 3);
  assert(submit_count == submitted);
  stuck = 0;
  assert(dgx_ec_get_cur_state(&cdev, &state) == 0 && state == 5);
  assert(!data.floor_uncertain);
  assert(dgx_ec_set_cur_state(&cdev, 0) == 0 && physical_floor == UINT16_MAX);
 } else if (!strcmp(argv[1], "foreign_floor")) {
  physical_floor = 7777;
  data.floor_uncertain = true; data.attempted_floor = 6300;
  assert(dgx_ec_get_cur_state(&cdev, &state) == -ESTALE);
  assert(dgx_ec_set_cur_state(&cdev, 0) == -ESTALE);
  assert(dgx_ec_restore_automatic(&data, "test") == -ESTALE);
  assert(write_count == 0 && physical_floor == 7777);
 } else if (!strcmp(argv[1], "zero_clamp")) {
  physical_floor = 0;
  assert(dgx_ec_get_cur_state(&cdev, &state) == -ESTALE && state == 999);
  assert(dgx_ec_restore_automatic(&data, "module load") == 0);
  assert(physical_floor == UINT16_MAX && data.current_state == 0 && write_count == 1);
  assert(dgx_ec_set_cur_state(&cdev, 0) == 0 && write_count == 1);
  physical_floor = 0;
  assert(dgx_ec_set_cur_state(&cdev, 5) == 0 && physical_floor == 6300 && write_count == 2);
  assert(dgx_ec_set_cur_state(&cdev, 0) == 0 && physical_floor == UINT16_MAX && write_count == 3);
 } else if (!strcmp(argv[1], "foreign_during_write")) {
  foreign_after_write = 1;
  assert(dgx_ec_set_cur_state(&cdev, 5) == -EIO);
  assert(write_count == 1 && physical_floor == 7777);
 } else if (!strcmp(argv[1], "automatic_recovery")) {
  auto_timeout_once = 1;
  assert(dgx_ec_set_cur_state(&cdev, 0) == -ETIMEDOUT);
  assert(data.floor_uncertain && physical_floor == UINT16_MAX);
  assert(dgx_ec_get_cur_state(&cdev, &state) == 0 && state == 0);
  assert(dgx_ec_set_cur_state(&cdev, 0) == 0);
 } else if (!strcmp(argv[1], "late_completion")) {
  pending_polls = 3;
  assert(dgx_ec_get_cur_state(&cdev, &state) == 0 && state == 3);
  assert(submit_count == 1);
 } else if (!strcmp(argv[1], "busy_poll")) {
  packet_busy = DGX_EC_BUSY_RETRIES;
  assert(dgx_ec_set_cur_state(&cdev, 5) == 0 && physical_floor == 6300);
  assert(packet_busy_replies == (int)DGX_EC_BUSY_RETRIES && write_count == 1);
  int submitted = submit_count;
  packet_busy = 1000; packet_busy_replies = 0;
  assert(dgx_ec_get_cur_state(&cdev, &state) == -EBUSY);
  assert(packet_busy_replies == (int)DGX_EC_BUSY_RETRIES + 1 && submit_count == submitted);
 } else if (!strcmp(argv[1], "busy_submit_is_not_repeated")) {
  submit_busy_once = 1;
  assert(dgx_ec_write_lower_floor(&data, 6300) == -EBUSY);
  assert(submit_count == 1 && write_count == 0 && physical_floor == 4500);
 } else if (!strcmp(argv[1], "preflight_stuck")) {
  stuck = 1;
  assert(dgx_ec_write_lower_floor(&data, 6300) == -ETIMEDOUT);
  assert(submit_count == 0 && !data.floor_uncertain && write_count == 0);
 } else if (!strcmp(argv[1], "bounded_restore")) {
  reject_auto_count = 2;
  assert(dgx_ec_restore_automatic(&data, "test") == 0);
  assert(reject_auto_count == 0 && write_count == 1 && physical_floor == UINT16_MAX);
 } else if (!strcmp(argv[1], "unexpected_responses")) {
  for (int value = 1; value <= 3; value += 2) {
   poll_state_override = value;
   assert(dgx_ec_set_cur_state(&cdev, 5) == (value == 1 ? -EREMOTEIO : -EBADMSG));
  }
  poll_state_override = -1; transport_error_once = -EAGAIN;
  assert(dgx_ec_set_cur_state(&cdev, 5) == -EAGAIN);
  assert(submit_count == 0 && write_count == 0);
 } else { assert(!"unknown case"); }
 return 0;
}
'''


class KernelTransactionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="dgx-fan-c-tests-")
        cls.addClassCleanup(cls.temp.cleanup)
        root = Path(cls.temp.name)
        defines = "\n".join(re.findall(r"^#define DGX_EC_.*$", SOURCE, re.M))
        table = re.search(r"static const u16 dgx_ec_floor_states\[\] = \{.*?\n\};", SOURCE, re.S)[0]
        data = re.search(r"struct dgx_ec_fan_control_data \{.*?\n\};", SOURCE, re.S)[0]
        trace = re.search(r"struct dgx_ec_trace \{.*?\n\};", SOURCE, re.S)[0]
        names = (
            "dgx_ec_trace_begin", "dgx_ec_log_trace", "dgx_ec_log_incident",
            "dgx_ec_send_read", "dgx_ec_packet_poll", "dgx_ec_submit_status", "dgx_ec_wait_for_completion",
            "dgx_ec_reconcile_floor", "dgx_ec_read_fixed", "dgx_ec_valid_rtc",
            "dgx_ec_submit_read", "dgx_ec_recover_idle", "dgx_ec_recover_pending",
            "dgx_ec_preflight", "dgx_ec_read_operation", "dgx_ec_write_lower_floor",
            "dgx_ec_read_lower_floor",
            "dgx_ec_restore_automatic_locked", "dgx_ec_restore_automatic",
            "dgx_ec_get_cur_state", "dgx_ec_set_cur_state",
        )
        source = root / "transactions.c"
        source.write_text(SHIM + defines + "\n" + table + "\n" + trace + "\n" + data + "\n" +
                          "\n".join(c_function(name) for name in names) + MAIN)
        cls.binary = root / "transactions"
        subprocess.run(shlex.split(os.environ.get("CC", "cc")) + [
            "-std=c11", "-Wall", "-Wextra", "-Werror", str(source), "-o", str(cls.binary),
        ], check=True, capture_output=True, text=True)

    def test_transaction_failure_and_recovery_scenarios(self):
        for case in (
            "write_timeout", "readback_timeout", "uncertain_recovery", "foreign_floor",
            "zero_clamp",
            "foreign_during_write", "automatic_recovery", "late_completion",
            "preflight_stuck", "bounded_restore", "unexpected_responses",
            "busy_poll", "busy_submit_is_not_repeated",
        ) + tuple(sorted(set(re.findall(r'!strcmp\(argv\[1\], "(recovery_[a-z_]+)"\)', MAIN)))) + (
            "recovery_idle", *(f"recovery_oem_fail_{i}" for i in range(1, 7)),
        ):
            with self.subTest(case=case):
                result = subprocess.run([str(self.binary), case], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_incident_evidence_and_quiet_healthy_path(self):
        for case in ("logging_history", "logging_write", "logging_partial"):
            with self.subTest(case=case):
                result = subprocess.run([str(self.binary), case], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)


PEER_SHIM = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef struct { uint8_t b[16]; } uuid_t;
#define ERR_PTR(x) ((void *)(intptr_t)(x))
#define IS_ERR(x) ((uintptr_t)(x) >= (uintptr_t)-4095)
#define PTR_ERR(x) ((long)(intptr_t)(x))
#define container_of(ptr, type, member) ((type *)((char *)(ptr) - offsetof(type, member)))
#define to_ffa_dev(d) container_of(d, struct ffa_device, dev)
static char log_text[256];
#define dev_warn(dev, ...) ((void)snprintf(log_text, sizeof(log_text), __VA_ARGS__))
struct module { int unused; };
struct device_driver { const char *name; struct module *owner; };
struct bus_type { struct device *devices[4]; };
struct device { struct bus_type *bus; struct device_driver *driver; int registered, locked, refs; };
struct ffa_device { uuid_t uuid; int transport; struct device dev; };
struct dgx_ec_fan_control_data { struct ffa_device *ffa_dev; unsigned long long incident; };
static const uuid_t dgx_ec_oem_uuid = {{ 0x88 }};
static bool uuid_equal(const uuid_t *a, const uuid_t *b) { return !memcmp(a, b, sizeof(*a)); }
static bool device_is_registered(struct device *d) { return d->registered; }
static int device_trylock(struct device *d) { return d->locked ? 0 : (d->locked = 1); }
static void device_unlock(struct device *d) { assert(d->locked); d->locked = 0; }
static void put_device(struct device *d) { assert(d->refs > 0); d->refs--; }
static struct device *bus_find_device(struct bus_type *bus, void *start, const void *arg,
                                      int (*match)(struct device *, const void *)) {
 assert(!start);
 for (int i = 0; i < 4 && bus->devices[i]; i++)
  if (match(bus->devices[i], arg)) { bus->devices[i]->refs++; return bus->devices[i]; }
 return NULL;
}
static int dgx_ec_validate_transport(struct ffa_device *d, const uuid_t *uuid) {
 assert(uuid == &dgx_ec_oem_uuid); return d->transport;
}
'''

PEER_MAIN = r'''
int main(void) {
 struct module loadable = {0};
 struct device_driver relay = {"nvidia-ffa-ec", NULL}, impostor = {"nvidia-ffa-ec", &loadable};
 struct device_driver control = {"nvidia-ffa-control", NULL}, foreign = {"other-ec", &loadable};
 struct bus_type bus = {{0}};
 struct ffa_device packet = {.uuid = {{0x78}}, .dev = {.bus = &bus, .registered = 1}};
 struct ffa_device oem = {.uuid = {{0x88}}, .dev = {.bus = &bus, .registered = 1}};
 struct dgx_ec_fan_control_data data = {.ffa_dev = &packet, .incident = 7};
 struct { struct device_driver *driver; int registered, locked, transport; long ret; const char *log; } cases[] = {
  {NULL, 1, 0, 0, 0, ""},
  {&relay, 1, 0, 0, 0, ""},
  {&impostor, 1, 0, 0, -EBUSY, "incident=7 OEM service is owned by driver nvidia-ffa-ec\n"},
  {&control, 1, 0, 0, -EBUSY, "incident=7 OEM service is owned by driver nvidia-ffa-control\n"},
  {&foreign, 1, 0, 0, -EBUSY, "incident=7 OEM service is owned by driver other-ec\n"},
  {&relay, 0, 0, 0, -EBUSY, ""},
  {&relay, 1, 1, 0, -EBUSY, ""},
  {&relay, 1, 0, -EPROTONOSUPPORT, -EPROTONOSUPPORT, ""},
 };
 bus.devices[0] = &packet.dev;
 assert(PTR_ERR(dgx_ec_recovery_peer_get(&data)) == -ENODEV);
 bus.devices[1] = &oem.dev;
 for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
  oem.dev.driver = cases[i].driver; oem.dev.registered = cases[i].registered;
  oem.dev.locked = cases[i].locked; oem.transport = cases[i].transport; log_text[0] = 0;
  struct ffa_device *peer = dgx_ec_recovery_peer_get(&data);
  if (cases[i].ret) {
   assert(IS_ERR(peer) && PTR_ERR(peer) == cases[i].ret);
  } else {
   assert(peer == &oem && oem.dev.locked && oem.dev.refs == 1);
   dgx_ec_recovery_peer_put(peer);
  }
  assert(oem.dev.refs == 0 && oem.dev.locked == cases[i].locked);
  assert(oem.dev.driver == cases[i].driver && !strcmp(log_text, cases[i].log));
 }
 return 0;
}
'''


class RecoveryPeerTests(unittest.TestCase):
    def test_only_a_free_service_or_the_builtin_relay_is_borrowed(self):
        defines = "\n".join(re.findall(r"^#define DGX_EC_OEM_.*$", SOURCE, re.M))
        names = ("dgx_ec_match_oem", "dgx_ec_oem_shareable", "dgx_ec_recovery_peer_get",
                 "dgx_ec_recovery_peer_put")
        with tempfile.TemporaryDirectory(prefix="dgx-fan-c-tests-") as temp:
            source, binary = Path(temp) / "peer.c", Path(temp) / "peer"
            source.write_text(PEER_SHIM + defines + "\n" +
                              "\n".join(c_function(name) for name in names) + PEER_MAIN)
            built = subprocess.run(shlex.split(os.environ.get("CC", "cc")) + [
                "-std=c11", "-Wall", "-Wextra", "-Wno-unused-parameter", "-Werror",
                str(source), "-o", str(binary)], capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stderr)
            result = subprocess.run([str(binary)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
