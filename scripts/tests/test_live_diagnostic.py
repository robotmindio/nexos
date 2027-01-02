"""Synthetic-only tests for the standalone Ubuntu Live diagnostic."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "nexos-live-diagnostic.sh"
SOURCE = SCRIPT.read_text().split("<<'PY'\n", 1)[1].rsplit("\nPY\n", 1)[0]
ns = {"__name__": "test_diagnostic"}
exec(compile(SOURCE, str(SCRIPT), "exec"), ns)


class DiagnosticTest(unittest.TestCase):
    def test_shell_and_python_syntax(self):
        subprocess.run(["bash", "-n", str(SCRIPT)], check=True)
        compile(SOURCE, str(SCRIPT), "exec")

    def test_installed_root_refuses(self):
        with patch.dict(ns, {"live_ok": lambda: False}):
            with self.assertRaises(SystemExit):
                ns["output_dir"](None)

    def test_live_detection(self):
        def read(path):
            return {" /proc/cmdline": "", "/proc/cmdline": "boot=casper quiet",
                    "/etc/os-release": 'ID=ubuntu\n'}[path]
        with patch.dict(ns, {"read": read, "mountfield": lambda *a: "overlay"}):
            self.assertTrue(ns["live_ok"]())
        with patch.dict(ns, {"read": read, "mountfield": lambda *a: "ext4"}):
            self.assertFalse(ns["live_ok"]())

    def test_ram_only_output(self):
        def mount(path, field, exact=False):
            return {("/tmp","FSTYPE"):"overlay",("/tmp","TARGET"):"/",
                    ("/","FS-OPTIONS"):"rw,upperdir=/cow/upper",
                    ("/cow/upper","FSTYPE"):"tmpfs"}.get((str(path),field),"")
        with patch.dict(ns, {"live_ok": lambda: True, "mountfield": mount}):
            self.assertEqual(ns["output_dir"](None), Path("/tmp"))
        def persistent(path, field, exact=False):
            return "ext4" if str(path)=="/cow/upper" else mount(path,field,exact)
        with patch.dict(ns, {"live_ok": lambda: True, "mountfield": persistent}):
            with self.assertRaises(SystemExit):
                ns["output_dir"](None)
        def fallback(path, field, exact=False):
            if str(path)=="/dev/shm" and field=="FSTYPE": return "tmpfs"
            return persistent(path,field,exact)
        with patch.dict(ns, {"live_ok":lambda:True,"mountfield":fallback}), patch.object(Path,"is_dir",return_value=True):
            self.assertEqual(ns["output_dir"](None),Path("/dev/shm"))
        with patch.dict(ns, {"live_ok":lambda:True,"mountfield":fallback}), patch.object(Path,"is_dir",return_value=False):
            with self.assertRaises(SystemExit):
                ns["output_dir"](None)

    def test_second_usb_distinct_and_already_mounted(self):
        with tempfile.TemporaryDirectory() as td:
            def mount(path, field, exact=False):
                self.assertTrue(exact)
                return "/dev/sda1" if str(path)=="/cdrom" else "/dev/sdb1"
            def value(*args):
                table = {("lsblk","-dn","-o","TYPE","/dev/sda1"):"part",
                         ("lsblk","-dn","-o","TYPE","/dev/sdb1"):"part",
                         ("lsblk","-dn","-o","PKNAME","/dev/sda1"):"sda",
                         ("lsblk","-dn","-o","PKNAME","/dev/sdb1"):"sdb",
                         ("lsblk","-dn","-o","TRAN","/dev/sdb"):"usb"}
                return table.get(args,"")
            with patch.dict(ns, {"live_ok": lambda:True,"mountfield":mount,"value":value}):
                self.assertEqual(ns["output_dir"](td), Path(td).resolve())
            with patch.dict(ns, {"live_ok":lambda:True,"mountfield":lambda *a,**k:"/dev/sda1","value":value}):
                with self.assertRaises(SystemExit):
                    ns["output_dir"](td)

    def test_smart_only_allowlisted_numeric_fields(self):
        commands = []
        def fixture(*args):
            commands.append(args)
            if args[1]=="smart-log":
                return {"temperature":"301","media_errors":7,"serial":"SECRET",
                        "vendor_data":"SECRET","critical_warning":"not numeric"}
            return {"errors":[{"error_count":1,"status_field":2,"lba":999,"raw":"SECRET"}]}
        with patch.dict(ns, {"json_command":fixture}):
            result=ns["smart"]("/dev/nvme0")
        self.assertEqual(result["temperature"],301)
        self.assertEqual(result["recent_error_status"],[{"error_count":1,"status_field":2}])
        self.assertNotIn("SECRET",json.dumps(result))
        self.assertNotIn("lba",json.dumps(result))
        self.assertEqual(commands,[("nvme","smart-log","-o","json","/dev/nvme0"),
                                   ("nvme","error-log","-e","8","-o","json","/dev/nvme0")])

    def test_missing_tools_and_count_privacy(self):
        with patch.dict(ns, {"json_command": lambda *a:None}):
            self.assertFalse(ns["smart"]("/dev/nvme0")["health_available"])
            self.assertFalse(ns["smart"]("/dev/nvme0")["error_log_available"])
        raw = "nvme timeout: serial SECRET 192.0.2.1\nNVRM Xid private\nnormal"
        counts=ns["log_counts"](raw)
        self.assertEqual(counts["storage_io"],1)
        self.assertEqual(counts["gpu_nvidia"],1)
        self.assertNotIn("SECRET",json.dumps(counts))

    def test_storage_inventory_distinguishes_absent_zero_and_present(self):
        with patch.dict(ns, {"list_sysfs": lambda _: None}):
            data,controllers=ns["storage_inventory"]()
            self.assertIsNone(data["nvme_controller_count"])
            self.assertFalse(data["nvme_inventory_available"])
            self.assertFalse(data["block_inventory_available"])
            self.assertEqual(controllers,[])
        with patch.dict(ns, {"list_sysfs": lambda _: []}):
            data,controllers=ns["storage_inventory"]()
            self.assertEqual(data["nvme_controller_count"],0)
            self.assertTrue(data["nvme_inventory_available"])
        def list_paths(path):
            return [Path("/fixture/nvme0")] if path.endswith("nvme") else [Path("/fixture/nvme0n1")]
        with patch.dict(ns, {"list_sysfs":list_paths,"read":lambda _:"400"}):
            data,controllers=ns["storage_inventory"]()
        self.assertEqual(data["nvme_controller_count"],1)
        self.assertEqual(controllers,["nvme0"])
        self.assertEqual(data["physical_disk_candidates"],[
            {"name":"nvme0n1","type":"disk","transport_hint":"nvme","size_bytes":204800}])
        self.assertNotIn("/fixture",json.dumps(data))

    def test_owner_transfer_is_fd_only_and_failure_reported(self):
        with patch.dict(os.environ,{"SUDO_UID":"1000","SUDO_GID":"1000"}), \
                patch.object(os,"fchown",side_effect=OSError("unsupported")) as chown:
            self.assertFalse(ns["transfer_report_owner"](7))
            chown.assert_called_once_with(7,1000,1000)
        with patch.dict(os.environ,{"SUDO_UID":"-1","SUDO_GID":"1000"}), patch.object(os,"fchown") as chown:
            self.assertFalse(ns["transfer_report_owner"](7))
            chown.assert_not_called()

    def test_full_synthetic_entrypoint_writes_only_report(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); target=root/"report"; target.mkdir()
            suspect=root/"suspect"; suspect.write_text("unchanged")
            calls=[]
            ownership=[]
            def chown(fd, uid, gid):
                ownership.append((os.fstat(fd).st_size,uid,gid))
            def command(*args, **kwargs):
                calls.append(args)
                if args[0]=="dmesg": return 0,"nvme timeout SECRET 192.0.2.1"
                if args[0]=="uname": return 0,"6.8.0-fixture"
                raise AssertionError(args)
            with patch.dict(ns, {"output_dir":lambda _:target, "run":command, "read":lambda _:"",
                                 "hardware":lambda:[], "list_sysfs":lambda _:[]}), patch.object(ns["os"],"geteuid",return_value=0), \
                    patch.object(ns["os"],"fchown",side_effect=chown), \
                    patch.object(Path,"glob",return_value=[]), patch.object(Path,"is_dir",return_value=False), \
                    patch("sys.argv",["fixture"]), patch.dict(os.environ,{"SUDO_UID":"1234","SUDO_GID":"1234"}), \
                    contextlib.redirect_stdout(io.StringIO()):
                ns["main"]()
            self.assertEqual(suspect.read_text(),"unchanged")
            report,=target.iterdir()
            rows=[json.loads(line) for line in report.read_text().splitlines()]
            self.assertEqual(rows[-1]["section"],"complete")
            self.assertEqual(ownership,[(0,1234,1234)])
            self.assertTrue(rows[0]["data"]["invoking_user_owns_report"])
            self.assertEqual(next(row["data"]["nvme_controller_count"] for row in rows if row["section"]=="storage_inventory"),0)
            self.assertNotIn("SECRET",report.read_text())
            self.assertNotIn("192.0.2.1",report.read_text())
            self.assertEqual(calls,[("uname","-r"),("dmesg","--color=never")])

if __name__ == "__main__":
    unittest.main()
